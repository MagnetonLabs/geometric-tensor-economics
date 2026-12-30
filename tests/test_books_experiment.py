"""Entirely synthetic snapshots and trade messages for the ten-second check."""

import hashlib
import json
import math
from decimal import Decimal
from types import SimpleNamespace

import pandas as pd
import pytest

from experiments import books as study
from experiments import capture
from gte_ade.arbitrage import Account, screen

CA, ST, FX = study.VENUES
START = pd.Timestamp("2026-01-01T00:00:00Z")


def stamp(seconds):
    return (START + pd.Timedelta(seconds=seconds)).isoformat()


def missed(i):
    return {"index": i, "missed": stamp(i * 10)}


def sample(i, mids=(100000, 100100, 100500), *, shift=0, failed=None, varied=False):
    t = 10 * i + shift
    books = {}
    for venue, p in zip(study.VENUES, mids, strict=True):
        if failed == venue:
            books[venue] = {"venue": venue, "error": "isolated private error"}
            continue
        bids = "0.05" if varied and venue == ST else "0.1"
        asks = "0.05" if varied and venue == FX else "0.1"
        books[venue] = {
            "venue": venue,
            "pair": "BTC/USD",
            "requested_at": stamp(t - 1),
            "exchange_time": stamp(t - 0.4),
            "received_at": stamp(t - 0.1),
            "bids": [[str(p - k), bids] for k in range(1, 6)],
            "asks": [[str(p + k), asks] for k in range(1, 6)],
            "sha256": "0" * 64,
        }
    return {
        "index": i,
        "books": books,
        "decision": screen(books, stamp(t)),
        "recorded": stamp(t + 0.001),
    }


def write(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


def recording(tmp_path, *observations):
    rows = [missed(i) for i in range(360)]
    for s in observations:
        rows[s["index"]] = s
    return write(tmp_path / "books.jsonl", rows)


def test_capture_keeps_overrun_and_refuses_replacement(monkeypatch, tmp_path):
    clock = [0]

    def snapshot():
        books = sample(0)["books"]
        clock[0] += 15
        return books

    def advance(dt):
        clock[0] += dt

    monkeypatch.setattr(capture, "snapshot", snapshot)
    monkeypatch.setattr(capture, "_now", lambda: pd.Timestamp(stamp(clock[0])))
    monkeypatch.setattr(
        capture, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=advance)
    )
    path = tmp_path / "trial"
    capture.capture(path, 3)
    rows = [json.loads(r) for r in path.read_text().splitlines()]
    assert rows[1] == {"index": 1, "missed": stamp(15)}
    assert all(not rows[i]["decision"]["forecasts"] for i in [0, 2])
    assert clock[0] == 35
    with pytest.raises(FileExistsError):
        capture.capture(path, 3)


@pytest.mark.parametrize(
    "problem",
    [
        "missing",
        "extra",
        "reordered",
        "duplicate",
        "omitted",
        "changed",
        "clock",
        "late_decision",
        "forged",
    ],
)
def test_study_fails_closed(tmp_path, problem):
    rows = [sample(0), sample(1)] + [missed(i) for i in range(2, 360)]
    if problem == "missing":
        rows.pop()
    elif problem == "extra":
        rows.append(missed(360))
    elif problem == "reordered":
        rows[5], rows[6] = rows[6], rows[5]
    elif problem == "duplicate":
        rows[12] = rows[11]
    elif problem == "omitted":
        rows[0]["books"].pop(FX)
    elif problem == "changed":
        rows[0]["decision"]["forecasts"][CA]["changes"]["gte"] += 1e-7
    elif problem == "clock":
        rows[2]["missed"] = stamp(8)
    elif problem == "late_decision":
        rows[1]["recorded"] = stamp(9)
    else:
        rows[1]["decision"]["routes"][0]["gross"] = "9999"
    with pytest.raises(ValueError):
        study.evaluate(write(tmp_path / "record", rows))


def test_complete_tape_scores_the_recorded_decisions_and_writes_aggregates(
    tmp_path, monkeypatch
):
    a = sample(0, varied=True)
    b = sample(1, (100050, 100090, 100450), varied=True)
    path = recording(tmp_path, a, b, sample(2, failed=ST))
    out = tmp_path / "aggregate" / "report.json"
    monkeypatch.setattr(study, "OUTPUT", out)
    study.main(["--books", str(path)])
    report = json.loads(out.read_text())
    assert report["book_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert report["scheduled"] == 360 and report["missed"] == 357
    assert report["rejected_books"] == {CA: 0, ST: 1, FX: 0}
    assert all(
        word not in out.read_text()
        for word in ("isolated private error", "bids", "asks", "trade_id", "log_mid")
    )
    f = report["forecast"]
    assert f["scored_transitions"] == 1 and f["pooled"]["n"] == 3
    assert f["valid_triples"] == 2 and f["excluded"] == {
        "no_forecast": 357,
        "unavailable_next": 1,
    }
    expected = math.log(100050 / 100000) * 10000
    for name, v in a["decision"]["forecasts"][CA]["changes"].items():
        assert f[CA]["mse_bp2"][name] == pytest.approx((10000 * v - expected) ** 2)
        assert f["pooled"]["mse_bp2"][name] == pytest.approx(
            sum(f[t]["mse_bp2"][name] for t in study.VENUES) / 3
        )
    assert f[CA]["mse_bp2"]["gte"] != f[CA]["mse_bp2"]["pair"]
    move = report["exploratory"]["one_step"][CA]
    outside = -5000 * math.log((100090 / 100100) * (100450 / 100500))
    assert move["target_contribution_bp"]["mean"] == pytest.approx(expected)
    assert move["outside_reversal_bp"]["mean"] == pytest.approx(outside)
    assert move["signed_closure_bp"]["mean"] == pytest.approx(expected + outside)
    assert move["narrowed"] == 1
    assert report["exploratory"]["flow"] is None


def test_recheck_requires_only_its_two_venues_and_preserves_gaps(tmp_path):
    a = sample(0)
    b = sample(1, (100000, 100100, 100110), failed=ST)
    c = sample(3)
    d = sample(4, shift=4)
    e = sample(359)
    report = study.evaluate(recording(tmp_path, a, b, c, d, e))
    routes = report["routes"]
    assert sum(routes["all"]["status"].values()) == 360 * 6
    r = routes[f"{CA}->{FX}"]
    assert r["gross"] == dict(
        positive=5,
        checked=1,
        retained=1,
        lost=0,
        retained_fraction_of_checked=1,
        censored={"end": 1, "timing": 1, "unavailable_next": 2},
    )
    assert r["net"] == dict(
        positive=4,
        checked=1,
        retained=0,
        lost=1,
        retained_fraction_of_checked=0,
        censored={"end": 1, "timing": 1, "unavailable_next": 1},
    )
    assert r["gross_usd"]["max"] == pytest.approx(4.98)
    assert r["break_even_fee_bp"]["max"] == pytest.approx(
        (4.98 - 0.200002 - 0.2005) * 10000 / 2005
    )
    assert r["net_usd"]["max"] == pytest.approx(4.98 - 0.200002 - 0.2005 - 2.005)
    assert report["forecast"]["scored_transitions"] == 0
    assert report["forecast"]["pooled"]["mse_bp2"] == dict.fromkeys(study.MODELS)
    assert routes[f"{FX}->{CA}"]["gross"]["retained_fraction_of_checked"] is None


def test_recheck_time_bounds_and_source_progress():
    left = study.Slot(0, {CA: 42, FX: 7}, {}, {}, {})
    for dt in (7 * study.SEC, 13 * study.SEC):
        right = study.Slot(dt, {CA: 43, FX: 8}, {}, {}, {})
        assert study._delay(left, right, (CA, FX)) is None
        right.source[FX] = 7
        assert study._delay(left, right, (CA, FX)) == "source_not_new"
    for dt in (7 * study.SEC - 1, 13 * study.SEC + 1):
        right = study.Slot(dt, {CA: 43, FX: 8}, {}, {}, {})
        assert study._delay(left, right, (CA, FX)) == "timing"


def test_half_close_stops_at_gap_end_and_actual_sixty_seconds(tmp_path):
    # One uninterrupted crossing, one nonhit at 60 s, then a halt and an end.
    crossing = sample(1, (100600, 100100, 100500))
    rows = [sample(0), crossing] + [sample(i) for i in range(3, 10)] + [sample(359)]
    res = study.evaluate(recording(tmp_path, *rows))["exploratory"]["half_close"][CA]
    assert res["starts"] == 10
    assert res["hits"] == res["crossed_at_hit"] == 1
    assert res["observed_hit_seconds"]["median"] == 10
    assert res["censored"] == {"end": 1, "gap": 7, "window": 1}


def test_zero_gap_is_scored_but_has_no_closure_clock(tmp_path):
    flat = (100000,) * 3
    report = study.evaluate(recording(tmp_path, sample(0, flat), sample(1, flat)))
    assert report["forecast"]["pooled"]["mse_bp2"] == dict.fromkeys(study.MODELS, 0)
    assert report["exploratory"]["one_step"][CA]["zero_start"] == 1
    assert report["exploratory"]["half_close"][CA]["starts"] == 0


def test_whole_synthetic_session_has_common_masks_and_counts(tmp_path):
    path = write(tmp_path / "quotes", (sample(i, varied=True) for i in range(360)))
    result = study.evaluate(path)
    forecast = result["forecast"]
    assert forecast["pooled"]["n"] == 359 * 3
    assert forecast["pooled"]["mse_bp2"]["zero"] == 0
    assert forecast["excluded"] == {}
    assert result["routes"]["all"]["status"] == {"eligible": 360 * 6}
    net = result["routes"][f"{CA}->{FX}"]["net"]
    assert net["positive"] == 360
    assert net["checked"] == net["retained"] == 359
    assert net["censored"] == {"end": 1}
    for v in study.VENUES:
        assert forecast[v]["n"] == 359
        assert result["exploratory"]["half_close"][v]["censored"] == {
            "window": 354,
            "end": 6,
        }


def test_refuse_ambiguous_json_and_report_replacing_input(tmp_path, monkeypatch):
    tape = tmp_path / "recording"
    tape.write_text('{"index": 0, "index": 1}\n')
    with pytest.raises(ValueError, match="duplicate JSON field"):
        study.evaluate(tape)
    monkeypatch.setattr(study, "OUTPUT", tape)
    with pytest.raises(SystemExit):
        study.main(["--books", str(tape)])


def event(kind, venue, t, **fields):
    return dict(kind=kind, venue=venue, received_at=stamp(t), pair="BTC/USD", **fields)


def trade(v, t, number, side, qty="0.2", age=0.4):
    return event(
        "trade",
        v,
        t,
        trade_id=str(number),
        side=side,
        quantity=qty,
        price="99999",
        exchange_time=stamp(t - age),
    )


def test_flow_uses_receipts_before_decision_only(tmp_path):
    left = sample(2)
    right = sample(3, (100010, 100090, 100500))
    tape = recording(tmp_path, left, right)
    rows = [
        event("connected", CA, 5),
        event("connected", ST, 5),
        trade(CA, 9, 40, "sell"),
        trade(CA, 10, 41, "buy", "0.1"),
        trade(ST, 10, 42, "sell"),
        event("connected", FX, 11),
        event("error", ST, 11, reason="heartbeat_ahead"),
        trade(CA, 20, 42, "sell"),
        trade(CA, 20.1, 43, "sell"),
        *[event("end", v, 25) for v in study.VENUES],
    ]
    report = study.evaluate(tape, write(tmp_path / "flow", rows))
    sources = report["exploratory"]["flow"]["sources"]
    assert sources[CA]["windows"] == {"buy": 1}
    assert sources[CA]["signed_next_move_bp"][CA]["mean"] == pytest.approx(
        10000 * math.log(100010 / 100000)
    )
    assert sources[CA]["signed_next_move_bp"][ST]["mean"] < 0
    assert sources[ST]["windows"] == {"feed_warning": 1}
    assert sources[ST]["signed_next_move_bp"][CA] is None
    assert sources[FX]["windows"] == {"outside_overlap": 1}


@pytest.mark.parametrize(
    "middle,expected",
    [
        ([], "no_trades"),
        ([trade(CA, 6, 1, "buy", age=5.1)], "feed_warning"),
        ([trade(CA, 6, 1, "buy", age=-1.1)], "feed_warning"),
        ([trade(CA, 6, 1, "buy"), trade(CA, 7, 2, "sell")], "balanced"),
        ([trade(CA, 6, 1, "sell")], "sell"),
    ],
)
def test_flow_guards(middle, expected):
    tape = study._flow_tape([event("connected", CA, 0), *middle, event("end", CA, 11)])
    assert tape.value(START.value + 10 * study.SEC)[0] == expected
    assert tape.value(START.value + 11 * study.SEC + 1)[0] == "outside_overlap"


@pytest.mark.parametrize(
    "defect", ["duplicate", "late", "truncated", "side", "no_start"]
)
def test_flow_invalid(defect):
    a, b = trade(CA, 6, 1, "sell"), trade(CA, 7, 2, "buy")
    rows = [event("connected", CA, 0), a, b, event("end", CA, 11)]
    if defect == "duplicate":
        b["trade_id"] = "1"
    elif defect == "late":
        b["received_at"] = stamp(5)
    elif defect == "truncated":
        rows.pop()
    elif defect == "side":
        b["side"] = "unconfirmed"
    else:
        rows.pop(0)
    with pytest.raises(ValueError):
        study._flow_tape(rows)


def test_book_walk_cash_inventory_and_skew():
    books = sample(0)["books"]
    books[CA]["asks"][0][1] = "0.005"
    books[FX]["bids"][0][1] = "0.005"

    def route(**options):
        d = screen(books, stamp(0), **options)
        return next(r for r in d["routes"] if r["buy"] == CA and r["sell"] == FX)

    x = route()
    assert Decimal(x["buy_vwap"]) == Decimal("100001.5")
    assert Decimal(x["sell_vwap"]) == Decimal("100498.5")
    assert Decimal(x["gross"]) == Decimal("4.97")
    assert Decimal(x["net"]) == Decimal("4.97") - Decimal("2.005") - Decimal(
        "0.2005"
    ) - Decimal("0.200003")
    assert (
        route(accounts={CA: Account(cash=Decimal("1000")), FX: Account()})["status"]
        == "cash"
    )
    assert (
        route(accounts={CA: Account(), FX: Account(units=Decimal("0.009"))})["status"]
        == "inventory"
    )
    books[FX]["exchange_time"] = stamp(-2.5)
    assert route()["status"] == "skew"
    assert screen(books, stamp(0), accounts={})["forecasts"] == {}
    assert screen(books, stamp(0))["forecasts"] == {}
    books[FX]["exchange_time"] = stamp(-5.1)
    assert route()["status"] == "book_unavailable"
    books[FX]["exchange_time"] = stamp(0)
    books[CA]["asks"] = books[CA]["asks"][:1]
    assert route()["status"] == "book_unavailable"


def test_drift_alone_cannot_raise_centered_flow():
    from experiments.books_quality import paired_flow

    result = paired_flow([1, 1, -1], [3, 3, 3])
    assert result["raw_bp"]["mean"] == 1
    assert result["centered_bp"] == 0
    assert paired_flow([], []) == {"n": 0}


def test_trade_after_earliest_book_is_not_prior_information(tmp_path):
    from experiments import books_quality

    current, later = (
        sample(2, varied=True),
        sample(3, (100010, 100090, 100500), varied=True),
    )
    path = recording(tmp_path, current, later)
    signed = [
        *[event("connected", v, 3) for v in study.VENUES],
        trade(CA, 17, 3, "sell", "0.1"),
        trade(ST, 18.8, 7, "buy", age=-0.4),
        trade(CA, 19, 4, "buy", "0.2"),
        trade(CA, 19.95, 5, "buy", "0.2"),
        *[event("end", v, 25) for v in study.VENUES],
    ]
    flow = write(tmp_path / "flow.jsonl", signed)
    primary = study.evaluate(path, flow)
    result = books_quality.diagnostics(path, flow, primary)
    assert result["flow"]["shift_ms"]["mean"] == 1000
    measured = result["scored_inputs"][CA]
    assert measured["request_to_receipt_ms"]["mean"] == 900
    assert measured["source_to_receipt_ms"]["mean"] == 300
    assert measured["receipt_to_decision_ms"]["mean"] == 100
    assert measured["source_to_decision_ms"]["mean"] == 400
    sources = result["flow"]["sources"]
    assert sources[CA]["shifted_windows"] == {"sell": 1}
    assert sources[CA]["original_windows_with_later_receipt"] == 1
    assert sources[ST]["shifted_windows"] == {"uncertain_timestamp": 1}
    assert sources[CA]["original_matched"][CA]["raw_bp"]["mean"] > 0
    assert sources[CA]["shifted_matched"][CA]["raw_bp"]["mean"] < 0
    stats = result["placement"]["venues"][CA]
    assert stats["gte_weight"]["mean"] >= stats["pair_weight"]["mean"]
    assert stats["gte_cost"]["mean"] == pytest.approx(
        current["decision"]["forecasts"][CA]["cost"]
    )
    assert "lower" not in stats["gte_minus_pair_bp2"]
    primary["book_sha256"] = "test"
    with pytest.raises(ValueError, match="Different raw"):
        books_quality.diagnostics(path, flow, primary)
    with pytest.raises(ValueError, match="requires a recorded flow"):
        books_quality.diagnostics(path, flow, study.evaluate(path))


def test_clock_intervals_are_deterministic_and_have_no_spurious_zeros():
    from experiments.books_quality import block_summary

    ix = list(range(0, 359, 4))
    values = [2.5] * len(ix)
    a = block_summary(359, ix, values)
    assert a == block_summary(359, ix, values)
    assert a["lower"] == a["upper"] == 2.5 and a["sd"] == 0
