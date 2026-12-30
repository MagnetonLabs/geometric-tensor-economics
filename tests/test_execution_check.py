"""Synthetic paper ledgers. No market tapes or benchmark artifacts are read."""

import csv
import gzip
import hashlib
import json
import subprocess
import sys
import zlib
from collections import Counter
from pathlib import Path

import pytest

from experiments import execution_check as check

S = 10**9
DT = S // 4
WALL = 1_710_000_000 * S
START = 100 * S
CB, KR, BS = MARKETS = ("coinbase", "kraken", "bitstamp")


def _event(venue, kind, t, **fields):
    return dict(
        venue=venue,
        kind=kind,
        mono_ns=START + t,
        utc_ns=WALL + t,
        exchange_ns=WALL + t if kind in {"book", "clock"} else None,
        seq=None,
        **fields,
    )


def _startup(v, t, session=1, probe=True):
    yield _event(v, "connected", t, pair="BTC/USD", session=session)
    if v != BS and probe:
        yield _event(
            v,
            "clock",
            t,
            source="rest_time" if v == CB else "ws_pong",
            resolution_ns=10**6 if v == CB else 1000,
            rtt_ns=10**6,
        )


def _book(v, t, snapshot, bid=9999, ask=10001, *, buy="1", sell="1", rest="1"):
    asks = [[str(ask + 10 * k), buy if not k else rest] for k in range(10)]
    bids = [[str(bid - 10 * k), sell if not k else rest] for k in range(10)]
    e = _event(v, "book", t, snapshot=snapshot, bids=bids, asks=asks)
    if v == KR:
        blob = "".join(x.replace(".", "").lstrip("0") for p in asks + bids for x in p)
        e["crc32"] = zlib.crc32(blob.encode())
    return e


def _tape(tmp, end=26 * S, *, prices=None, no_clocks=(), reset=None, omit=None):
    prices = prices or {}
    rows = []
    for v in MARKETS:
        rows.extend(_startup(v, 0, probe=v not in no_clocks))
    for t in range(0, end + 1, DT):
        for v in MARKETS:
            key = (v, t)
            if omit and omit(v, t):
                continue
            if key == reset:
                rows.append(_event(v, "gap", t, reason="timeout"))
                rows.extend(_startup(v, t, session=2))
            entry = _book(
                v, t, t == 0 or v == BS or key == reset, **prices.get(key, {})
            )
            rows.append(entry)
    for v in MARKETS:
        counts = Counter(r["kind"] for r in rows if r["venue"] == v)
        rows.append(_event(v, "end", end, reason="duration", counts=counts))
    tape = tmp / "fixture.jsonl.gz"
    contents = "".join(
        json.dumps(row | {"ordinal": i}) + "\n" for i, row in enumerate(rows, 1)
    )
    tape.write_bytes(gzip.compress(contents.encode(), mtime=0))
    return tape


def _csv(tmp, n, *, signals=None, mask=None):
    signals = (
        signals
        if signals is not None
        else {
            10: {"A": 25, "C": -25, "D": 24, "B": -24, "gte": 25},
            20: {"gte": -25},
        }
    )
    fields = (
        *check.MODELS,
        "y",
        "previous",
        "variation",
        "passage",
        "second",
        "horizon",
        "target",
    )
    path = tmp / "predictions.csv"
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for target in ("coinbase", "consensus"):
            for horizon in (5, 30, 1):
                for t in range(n):
                    # All outcomes missing, even on rows with a valid prediction.
                    row = dict(target=target, horizon=horizon, second=t)
                    if mask[t] if mask is not None else t >= 6:
                        row.update(dict.fromkeys(check.MODELS, 0.0))
                        if (target, horizon) == ("coinbase", 5):
                            row.update(signals.get(t, {}))
                        else:
                            row["gte"] = -500.0  # must have no influence
                    writer.writerow(row)
    return path


def _sample(tmp):
    prices = {(KR, t): dict(bid=10101, ask=10103) for t in (0, DT)}
    prices[CB, 10 * S + DT] = dict(bid=10009, ask=10011)
    prices[CB, 15 * S + DT] = dict(bid=10061, ask=10063)
    return _tape(tmp, prices=prices), _csv(tmp, 21)


def test_direct_cash_and_delayed_prices(tmp_path):
    result, quality = check.recompute(*_sample(tmp_path), seconds=21)
    assert quality["observations"] == 15
    d = result["direction"]
    assert {m: d[m]["attempts"] for m in ("A", "B", "C", "D", "zero")} == {
        "A": 1,
        "B": 0,
        "C": 1,
        "D": 0,
        "zero": 0,
    }
    # 0.01 BTC bought at 10011 and sold at 10061. The decision and the
    # undelayed closing marks would both give different answers.
    assert d["A"]["usd"] == dict(
        gross=0.5,
        turnover=200.72,
        fees=0.20072,
        adverse=0.020072,
        **{"0": 0.479928, "5": 0.379568, "10": 0.279208, "25": -0.021872},
    )
    assert d["C"]["sales"] == 1
    assert d["C"]["usd"]["10"] == -0.760792
    assert result["cash_difference_before_acquisition_usd"][
        "simple_information"
    ] == pytest.approx(-1.04)
    g = d["gte"]
    assert g["slots"] == 3 and g["attempts"] == g["filled"] == 2
    assert g["unavailable"] == 1 and g["usd"]["10"] == 0.039208
    assert g["by_fee_bp"]["10"]["net"] == pytest.approx(0.039208 / 5000)
    assert g["by_fee_bp"]["10"]["drawdown"] == pytest.approx(0.24 / 5000)
    assert g["by_fee_bp"]["10"]["mean"] == pytest.approx(0.039208 / 15000)
    assert d["zero"]["by_fee_bp"]["10"]["sharpe"] is None
    assert d["zero"]["by_fee_bp"]["10"]["sortino"] is None


def test_direction_walks_depth_and_repricing_can_be_unfunded(tmp_path):
    prices = {(CB, 10 * S + DT): dict(buy="0.004")}
    # The ask sweep consumes .004 at 10001 and .006 at 10011.
    result, _ = check.recompute(
        _tape(tmp_path, prices=prices), _csv(tmp_path, 11), seconds=11
    )
    assert result["direction"]["A"]["usd"]["gross"] == -0.08
    prices[CB, 10 * S + DT] = dict(bid=498998, ask=499000)
    result, _ = check.recompute(
        _tape(tmp_path, prices=prices), _csv(tmp_path, 11), seconds=11
    )
    a = result["direction"]["A"]
    assert a["filled"] == 1
    assert a["usd"]["10"] is not None and a["usd"]["25"] is None
    assert a["by_fee_bp"]["25"]["missing"] == 1
    assert a["by_fee_bp"]["25"]["turnover"] is not None


def test_matching_and_per_side_charges(tmp_path):
    result, _ = check.recompute(*_sample(tmp_path), seconds=21)
    r = result["arbitrage"]["10"]
    assert r["routes"] == 21 * 6 and r["eligible"] == 42
    assert r["rejections"] == {"clock_unknown": 84}
    assert r["committed"] == r["full"] == 1 and r["filled_legs"] == 2
    assert r["turnover_usd"] == 201.02
    assert r["fees_usd"] == 0.20102
    assert r["adverse_usd"] == 0.020102
    assert r["reserve_usd"] == 0.020002
    assert r["net_usd"] == r["cash_change_usd"] == 0.758876
    assert r["inventory"][CB] == dict(cash_usd=4899.859987, btc=0.06)
    assert r["inventory"][KR] == dict(cash_usd=5100.898889, btc=0.04)
    assert r["delta_btc_bounds"] == [0, 0]


@pytest.mark.parametrize(
    ("kwargs", "status", "reason"),
    [
        ({"end": 10 * S}, "unfilled", "entry_missing_book"),
        ({"end": 15 * S}, "unresolved", "exit_missing_book"),
        ({"no_clocks": (CB,)}, "unfilled", "entry_clock_unknown"),
        ({"reset": (CB, 10 * S + DT)}, "unfilled", "entry_discontinuity"),
        ({"reset": (CB, 15 * S + DT)}, "unresolved", "exit_discontinuity"),
        (
            {"prices": {(CB, 10 * S + DT): dict(buy="0.0001", rest="0.0001")}},
            "unfilled",
            "entry_depth",
        ),
        (
            {"prices": {(CB, 15 * S + DT): dict(sell="0.0001", rest="0.0001")}},
            "unresolved",
            "exit_depth",
        ),
        (
            {"prices": {(CB, 10 * S + DT): dict(bid=500000, ask=500001)}},
            "unfilled",
            "cash",
        ),
    ],
)
def test_direction_failure_semantics(tmp_path, kwargs, status, reason):
    result, _ = check.recompute(
        _tape(tmp_path, **kwargs), _csv(tmp_path, 11), seconds=11
    )
    a = result["direction"]["A"]
    assert a[status] == 1 and a["reasons"] == {reason: 1}
    if status == "unresolved":
        assert set(a["usd"].values()) == {None}
        assert a["by_fee_bp"]["10"]["turnover"] is None
        assert a["by_fee_bp"]["10"]["drawdown"] is None
        assert (
            result["cash_difference_before_acquisition_usd"]["simple_information"]
            is None
        )
    else:
        assert set(a["usd"].values()) == {0.0}
        assert a["by_fee_bp"]["10"]["missing"] == 0


def test_closing_sale_needs_funds(tmp_path):
    prices = {(CB, 15 * S + DT): dict(bid=600000, ask=600001)}
    result, _ = check.recompute(
        _tape(tmp_path, prices=prices), _csv(tmp_path, 11), seconds=11
    )
    c = result["direction"]["C"]
    assert c["reasons"] == {"exit_cash": 1} and c["usd"]["10"] is None


def _pair(tmp, prices, *, n=2, **kwargs):
    tape = _tape(tmp, prices=prices, **kwargs)
    return check.recompute(tape, _csv(tmp, n), seconds=n)[0]["arbitrage"]


def test_route_locked_even_when_loss_and_changed_by_fee(tmp_path):
    prices = {
        (KR, 0): dict(bid=10026, ask=10028),
        (CB, DT): dict(ask=10002),
        (KR, DT): dict(bid=10025, ask=10028),
    }
    result = _pair(tmp_path, prices)
    r = result["10"]
    assert r["committed"] == 1 and r["profitable"] == 0
    assert r["net_usd"] == -0.010301
    assert r["closed_drawdown_usd"] == 0.010301
    assert r["shortfall_usd"] == 0.020002
    assert result["25"]["committed"] == 0 and result["25"]["gross_crosses"] == 1


def test_both_legs_partial_or_zero(tmp_path):
    prices = {
        (KR, 0): dict(bid=10101, ask=10103),
        (KR, DT): dict(bid=10101, ask=10103, sell="0.004"),
        (CB, DT): dict(buy="0.004"),
    }
    r = _pair(tmp_path, prices)["10"]
    assert r["partial"] == 1 and r["partial_legs"] == 2
    assert r["net_usd"] == 0.3035504
    assert r["known_delta_btc"] == 0
    prices[KR, DT] = dict(bid=10099, ask=10103)
    prices[CB, DT] = dict(ask=10003)
    r = _pair(tmp_path, prices)["10"]
    assert r["unfilled"] == 1 and r["turnover_usd"] == 0
    assert r["shortfall_usd"] == 0.758876


def test_unbalanced_pair_marks_but_never_closes(tmp_path):
    prices = {(KR, t): dict(bid=10101, ask=10103) for t in (0, DT)}
    prices[CB, DT] = dict(buy="0.004")
    r = _pair(tmp_path, prices)["10"]
    assert r["blocked_reason"] == "unequal_fills"
    assert r["blocked_checks"] == 1 and r["mismatched"] == 1
    assert r["closed_pnl_usd"] == 0 and r["net_usd"] is None
    assert r["delta_btc_bounds"] == [-0.006, -0.006]
    assert r["cash_change_usd"] == 60.8428838
    assert r["marked_trade_usd"] == 0.1460804
    prices[KR, DT].update(buy="0.0001", rest="0.0001")
    assert _pair(tmp_path, prices)["10"]["marked_trade_usd"] is None


def test_no_observable_settlement_or_pending(tmp_path):
    prices = {(KR, t): dict(bid=10101, ask=10103) for t in (0, DT)}
    r = _pair(tmp_path, prices, reset=(KR, DT))["10"]
    assert r["unobservable"] == 1 and r["blocked_reason"] == "discontinuity"
    assert r["net_usd"] is None and r["delta_btc_bounds"] == [-0.01, 0.01]
    r = _pair(tmp_path, prices, n=1, end=0)["10"]
    assert r["pending"] and not r["complete"] and r["priced"] == 0
    assert r["net_usd"] is None and r["delta_btc_bounds"] == [-0.01, 0.01]


def test_depleted_price_inventory_and_cash_rejections(tmp_path):
    prices = {(KR, t): dict(bid=10101, ask=10103) for t in range(0, 7 * S, DT)}
    r = _pair(tmp_path, prices, n=7)["10"]
    assert r["full"] == 5 and r["inventory"][KR]["btc"] == 0
    assert r["rejections"]["inventory"] == 2
    for t in range(0, 2 * S, DT):
        prices[CB, t] = dict(buy="0.01", rest="0.00001")
    r = _pair(tmp_path, prices)["10"]
    assert r["full"] == 1 and r["rejections"]["depth"] == 1
    prices[CB, 0] = dict(bid=500000, ask=500001)
    r = _pair(tmp_path, prices, n=1)["10"]
    assert r["rejections"]["cash"] == 1


def test_skew_and_reused_receipt(tmp_path):
    prices = {(KR, t): dict(bid=10101, ask=10103) for t in (0, DT)}
    r = _pair(tmp_path, prices, omit=lambda v, t: v == CB and DT < t <= S)["10"]
    assert r["rejections"]["already_used_book"] == 3
    r = _pair(tmp_path, {}, omit=lambda v, t: v == CB and DT < t <= S)["10"]
    assert r["rejections"]["skew"] == 2


def _production(tape, csv_file, n):
    # This is the only test oracle that exercises the production ledger.
    # The hand calculations above do not use it.
    import pandas as pd

    from gte_ade.v2 import assessment, panel

    p = panel.replay(tape, limit=n)
    df = pd.read_csv(csv_file)
    frame = df[(df.target == CB) & (df.horizon == 5)].sort_values("second")
    return assessment.execution(p, frame), p.quality


@pytest.mark.parametrize(
    "scenario",
    [
        "normal",
        "missing",
        "gap",
        "unbalanced",
        "depth",
        "fees",
        "clock",
        "pending",
        "stress",
    ],
)
def test_all_execution_fields_against_production(tmp_path, scenario):
    prices = {(KR, t): dict(bid=10101, ask=10103) for t in (0, DT)}
    kwargs = {}
    n = 11
    if scenario == "normal":
        tape, export = _sample(tmp_path)
        n = 21
    else:
        if scenario == "missing":
            kwargs["end"] = 15 * S
        if scenario == "gap":
            kwargs["reset"] = (CB, 15 * S + DT)
        if scenario == "unbalanced":
            prices[KR, DT].update(sell="0.004")
        if scenario == "depth":
            prices[CB, DT] = dict(buy="0.004")
            prices[KR, DT].update(sell="0.004")
            prices[CB, 10 * S + DT] = dict(buy="0.004", sell="0.003")
        if scenario == "clock":
            kwargs["no_clocks"] = (CB,)
        if scenario == "fees":
            prices[KR, 0] = dict(bid=10026, ask=10028)
            prices[CB, DT] = dict(ask=10002)
            prices[KR, DT] = dict(bid=10025, ask=10028)
            prices[CB, 10 * S + DT] = dict(bid=498998, ask=499000)
        if scenario == "pending":
            kwargs["end"] = 10 * S
            prices[KR, 10 * S] = dict(bid=10101, ask=10103)
        if scenario == "stress":
            kwargs["end"] = 66 * S
            n = 61
            for t in range(0, 67 * S, DT):
                delta = (t // DT) % 11
                prices[CB, t] = dict(
                    bid=9999 + delta, ask=10001 + delta, buy="0.00321", sell="0.00432"
                )
                prices[KR, t] = dict(bid=10101 + delta, ask=10103 + delta)
        tape = _tape(tmp_path, prices=prices, **kwargs)
        export = _csv(
            tmp_path, n, signals={j: {"A": 30, "C": -30} for j in range(10, n, 10)}
        )
    observed, quality = check.recompute(tape, export, seconds=n)
    expected, reference = _production(tape, export, n)
    assert quality == {k: reference[k] for k in quality}
    # No tolerance for monetary balances and counters in paired execution.
    assert expected["arbitrage"] == observed["arbitrage"]
    check._compare(observed, expected, "execution", Counter())


def _save(path, obj):
    path.write_text(json.dumps(obj, allow_nan=False))


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical(obj):
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


@pytest.fixture(scope="module")
def archive(tmp_path_factory):
    root = tmp_path_factory.mktemp("fake_execution")
    tape, export = _sample(root)
    reference, quality = _production(tape, export, 21)
    # Minimal synthetic metadata. The real public checker separately verifies
    # the campaign, software lock, predictions, source quality and statistics.
    seal = dict(
        schema=1,
        seconds=21,
        development_tape_sha256="0" * 64,
        code={"src/gte_ade/v2/replay.py": _sha(Path(check.replay.__file__))},
    )
    receipt = dict(seal_sha256=_canonical(seal), final_tape_sha256=_sha(tape))
    report = dict(
        schema=1,
        forecast_sha256=_sha(export),
        export_sha256={"predictions.csv": _sha(export)},
        quality=quality,
        seal_sha256=_canonical(seal),
        receipt_sha256=_canonical(receipt),
        execution=reference,
    )
    _save(root / "report.json", report)
    _save(root / "seal.json", seal)
    _save(root / "recorded.json", receipt)
    return root


@pytest.fixture
def bundle(tmp_path, archive):
    for path in archive.iterdir():
        (tmp_path / path.name).write_bytes(path.read_bytes())
    return (
        tmp_path / "fixture.jsonl.gz",
        tmp_path / "predictions.csv",
        tmp_path / "report.json",
    )


def test_cli_success_pinned_digest_and_failed_change(bundle):
    def leaves(x):
        if isinstance(x, dict):
            return sum(map(leaves, x.values()))
        if isinstance(x, list):
            return sum(map(leaves, x))
        return 1

    report = bundle[-1]
    digest = _canonical(json.loads(report.read_text()))
    args = [
        sys.executable,
        "-m",
        "experiments.execution_check",
        *map(str, bundle),
        "--seconds",
        "21",
        "--expect-report-sha256",
        digest,
    ]
    result = subprocess.run(args, text=True, capture_output=True, check=True)
    receipt = json.loads(result.stdout)
    assert receipt["status"] == "matched" and receipt["report_sha256"] == digest
    assert receipt["execution_leaves"] == leaves(
        json.loads(report.read_text())["execution"]
    )
    assert receipt["models"] == 26 and receipt["slots_per_model"] == 3
    assert receipt["arbitrage_scenarios"] == 4
    args[-1] = "0" * 64
    result = subprocess.run(args, text=True, capture_output=True)
    assert (
        result.returncode and not result.stdout and "digest mismatch" in result.stderr
    )


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("direction.A.usd.fees", 0.10036),  # one leg charged
        ("direction.A.usd.adverse", 0.0),
        ("direction.A.usd.gross", 1.0),
        ("direction.A.usd.10", None),
        ("direction.A.by_fee_bp.10.sharpe", 0.1),
        ("direction.A.by_fee_bp.25.turnover", 0.10036),
        ("direction.C.by_fee_bp.5.sortino", None),
        ("direction.gte.by_fee_bp.10.drawdown", 0.0),
        ("direction.gte.by_fee_bp.10.n", 3.0),
        ("direction.gte.unavailable", True),
        ("direction.zero.reasons", {"cash": 1}),
        ("direction.zero.attempts", 1),
        ("direction.C.sales", 0),
        ("cash_difference_before_acquisition_usd.simple_information", 0.0),
        ("arbitrage.10.rejections.clock_unknown", 83),
        ("arbitrage.10.fees_usd", 0.10001),
        ("arbitrage.10.adverse_usd", 0.0),
        ("arbitrage.10.reserve_usd", 0.0),
        ("arbitrage.10.shortfall_usd", 0.01),
        ("arbitrage.10.cash_change_usd", 0.75),
        ("arbitrage.10.inventory.coinbase.cash_usd", 5000.0),
        ("arbitrage.10.inventory.kraken.btc", 0.05),
        ("arbitrage.10.delta_btc_bounds", [0.0, 0.001]),
        ("arbitrage.25.eligible", 0),
        ("arbitrage.0.complete", 1),
        ("arbitrage.5.unknown_key", 0),
        ("direction.B", {}),
    ],
)
def test_report_mutations_rejected(bundle, key, value):
    report = bundle[-1]
    doc = json.loads(report.read_text())
    node = doc["execution"]
    *parents, leaf = key.split(".")
    for k in parents:
        node = node[k]
    node[leaf] = value
    _save(report, doc)
    with pytest.raises(ValueError, match="mismatch at execution"):
        check.verify(*bundle, seconds=21)


@pytest.mark.parametrize(
    "failure",
    [
        "duplicate",
        "missing",
        "extra",
        "wrong-horizon",
        "wrong-target",
        "partial",
        "nonfinite",
        "zero",
        "nonzero_mask",
        "bad_header",
        "absent_forecasts",
        "bad-numeric",
        "noninteger",
        "ambiguous",
        "fake-zero",
        "bad-passages",
    ],
)
def test_invalid_grid(bundle, failure):
    tape, export, _ = bundle
    with export.open() as f:
        records = list(csv.reader(f))
    header = records[0]
    unusual = records[11]
    bad_fields = {
        "wrong-horizon": ("horizon", "60"),
        "wrong-target": ("target", KR),
        "partial": ("A", ""),
        "nonfinite": ("gte", "nan"),
        "zero": ("zero", "1"),
        "bad-numeric": ("C", "a"),
        "noninteger": ("second", "10.0"),
        "ambiguous": ("A", "3_0"),
        "fake-zero": ("gte", "-inf"),
        "bad-passages": ("passage", "inf"),
    }
    if failure in bad_fields:
        name, value = bad_fields[failure]
        unusual[header.index(name)] = value
    elif failure == "duplicate":
        records.append(unusual)
    elif failure == "missing":
        records.pop()
    elif failure == "extra":
        unusual.append("x")
    elif failure == "nonzero_mask":
        records[1][: len(check.MODELS)] = ["0"] * len(check.MODELS)
    elif failure == "bad_header":
        header[0] = header[1]
    elif failure == "absent_forecasts":
        for row in records[1:]:
            row[: len(check.MODELS)] = [""] * len(check.MODELS)
    with export.open("w", newline="") as f:
        csv.writer(f).writerows(records)
    with pytest.raises(ValueError):
        check.recompute(tape, export, seconds=21)


def test_complete_mask_rejected_after_gap_and_no_future_backfill(tmp_path):
    tape = _tape(tmp_path, reset=(CB, 12 * S))
    with pytest.raises(ValueError, match="mask"):
        check.recompute(tape, _csv(tmp_path, 21), seconds=21)
    eligibility = [6 <= t < 12 or t >= 18 for t in range(21)]
    result, quality = check.recompute(
        tape, _csv(tmp_path, 21, mask=eligibility), seconds=21
    )
    assert quality["observations"] == 9
    assert quality["status"]["integrity_gap"] == 1
    assert result["direction"]["A"]["reasons"] == {"exit_discontinuity": 1}
    assert result["direction"]["gte"]["attempts"] == 2


def test_no_time_travel_on_one_ns_late_receipt(tmp_path):
    prices = {(CB, 10 * S + DT): dict(bid=10090, ask=10100)}
    tape = _tape(tmp_path, prices=prices)
    data = [json.loads(row) for row in gzip.decompress(tape.read_bytes()).splitlines()]
    for row in data:
        if row["mono_ns"] == START + 10 * S + DT:
            row["mono_ns"] += 1
            row["utc_ns"] += 1
    tape.write_bytes(
        gzip.compress("".join(json.dumps(r) + "\n" for r in data).encode())
    )
    result, _ = check.recompute(tape, _csv(tmp_path, 11), seconds=11)
    # All three updates arrive late. Use the earlier Coinbase ask at 10.25.
    assert result["direction"]["A"]["usd"]["gross"] == -0.02


@pytest.mark.parametrize(
    "error,reason",
    [
        ("short", "depth ten"),
        ("empty", "depth ten"),
        ("crossed", "crossed book"),
        ("NaN", "invalid decimal"),
        ("Infinity", "invalid decimal"),
        ("0", "invalid price or quantity"),
        ("-1", "invalid decimal"),
        ("unordered", "unordered levels"),
    ],
)
def test_replay_rejects_malformed_books_before_accounting(tmp_path, error, reason):
    tape = _tape(tmp_path)
    records = [json.loads(x) for x in gzip.decompress(tape.read_bytes()).splitlines()]
    row = next(x for x in records if x["venue"] == CB and x["kind"] == "book")
    if error == "short":
        row["bids"].pop()
    elif error == "empty":
        row["asks"].clear()
    elif error == "crossed":
        row["bids"][0][0] = row["asks"][0][0]
    elif error == "unordered":
        row["bids"][2] = row["bids"][1]
    else:
        row["asks"][0][1] = error
    tape.write_bytes(
        gzip.compress("".join(json.dumps(r) + "\n" for r in records).encode())
    )
    with pytest.raises(ValueError, match=reason):
        check.recompute(tape, _csv(tmp_path, 11), seconds=11)


@pytest.mark.parametrize(
    "part",
    [
        "tape",
        "csv",
        "seal",
        "receipt",
        "quality",
        "missing",
        "schedule",
        "checksum",
        "duplicate",
        "nonfinite",
    ],
)
def test_artifact_binding(bundle, part):
    tape, export, report = bundle
    doc = json.loads(report.read_text())
    if part == "tape":
        tape.write_bytes(tape.read_bytes() + b"\0")
    if part == "csv":
        export.write_text(export.read_text().replace("-500.0", "-499.0"))
    if part in ("seal", "receipt"):
        file = report.with_name("seal.json" if part == "seal" else "recorded.json")
        _save(file, json.loads(file.read_text()) | {"tampered": 1})
    if part == "quality":
        doc["quality"]["start_utc_ns"] += 1
    if part == "missing":
        del doc["execution"]["arbitrage"]["0"]
    if part == "checksum":
        doc["export_sha256"]["predictions.csv"] = "0" * 64
    _save(report, doc)
    if part == "duplicate":
        report.write_text('{"schema":1,' + report.read_text()[1:])
    if part == "nonfinite":
        report.write_text('{"bad":Infinity,' + report.read_text()[1:])
    with pytest.raises(ValueError):
        check.verify(*bundle, seconds=20 if part == "schedule" else 21)


def test_rehashed_prediction_with_new_direction_still_fails(bundle):
    _, export, report = bundle
    with export.open() as f:
        records = list(csv.reader(f))
    records[11][records[0].index("A")] = "-25.0"
    with export.open("w", newline="") as f:
        csv.writer(f).writerows(records)
    doc = json.loads(report.read_text())
    doc["forecast_sha256"] = doc["export_sha256"]["predictions.csv"] = _sha(export)
    _save(report, doc)
    with pytest.raises(ValueError, match="execution.direction.A"):
        check.verify(*bundle, seconds=21)


def test_late_tape_corruption_rejected_after_cap(bundle):
    tape, export, _ = bundle
    data = gzip.decompress(tape.read_bytes()).splitlines()
    tape.write_bytes(gzip.compress(b"\n".join(data[:-1]) + b"\n"))
    with pytest.raises(ValueError, match="missing end markers"):
        check.recompute(tape, export, seconds=21)
