"""Entirely synthetic normalized tapes. No engine imports or network access."""

import copy
import gzip
import hashlib
import json
import subprocess
import sys
import zlib
from collections import Counter
from pathlib import Path

import pytest

from experiments.receipt_check import recount, verify

S = 1_000_000_000
MS = 1_000_000
BASE = 12 * S
UTC = 1_700_000_000 * S
CB, KR, BS = SOURCES = ("coinbase", "kraken", "bitstamp")


def event(venue, kind, t, **fields):
    return {
        "venue": venue,
        "kind": kind,
        "mono_ns": BASE + t,
        "utc_ns": UTC + t,
        "exchange_ns": UTC + t if kind in ("book", "trade", "clock") else None,
        "seq": None,
    } | fields


def connect(venue, t=0, session=1):
    return event(venue, "connected", t, session=session, pair="BTC/USD")


def quote(v, t, **fields):
    bids = [[str(99 - i), "1.0"] for i in range(10)]
    asks = [[str(101 + i), "1.0"] for i in range(10)]
    row = event(v, "book", t, asks=asks, bids=bids, snapshot=v == BS or t == 0) | fields
    if v == KR:
        digits = "".join(
            s.replace(".", "").lstrip("0") for p in row["asks"] + row["bids"] for s in p
        )
        row["crc32"] = zlib.crc32(digits.encode())
    return row


def trade(v, t, tid, **fields):
    return (
        event(
            v,
            "trade",
            t,
            price="100.0",
            qty="0.05",
            side="sell",
            trade_id=str(tid),
            seq=None if v == BS else tid,
        )
        | fields
    )


def clock(v=CB, t=0, rtt=MS):
    source, grain = ("rest_time", MS) if v == CB else ("ws_pong", 1000)
    return event(v, "clock", t, source=source, resolution_ns=grain, rtt_ns=rtt)


def rows(last=9):
    return [connect(v) for v in SOURCES] + [
        quote(v, i * S) for i in range(last + 1) for v in SOURCES
    ]


def complete(records, end=None):
    body = sorted(records, key=lambda e: e["mono_ns"])
    if end is None:
        end = body[-1]["mono_ns"] - BASE
    totals = {v: Counter(e["kind"] for e in body if e["venue"] == v) for v in SOURCES}
    body += [event(v, "end", end, reason="duration", counts=totals[v]) for v in SOURCES]
    return [row | {"ordinal": i} for i, row in enumerate(body, 1)]


def save(directory, records):
    path = directory / "synthetic.jsonl.gz"
    lines = "".join(json.dumps(e) + "\n" for e in records)
    path.write_bytes(gzip.compress(lines.encode(), mtime=0))
    return path


def test_tied_ticks_coverage_and_first_partial(tmp_path):
    tape = save(tmp_path, complete(rows()))
    result = recount(tape)
    assert result["records"] == 36
    assert result["elapsed_seconds"] == 9.0
    assert result["sha256"] == hashlib.sha256(tape.read_bytes()).hexdigest()
    for who in [result, *result["venues"].values()]:
        c = who["coverage"]
        assert c["scheduled_seconds"] == 10
        assert c["causes"] == {"partial_initial_interval": 1}
        assert c["full_seconds"] == c["update_seconds"] == c["valid_seconds"] == 9
        assert c["six_mark_seconds"] == 4
        assert c["receipt_age_at_use_ms"]["max"] == 0
        assert c["oldest_age_at_use_ms"]["n"] == 0
    assert result["venues"][KR]["book"]["crc_verified"] == 10
    assert result["venues"][BS]["book"]["repeated_snapshot_view"] == 9
    assert result["venues"][CB]["scores"]["first_seen_trade"]["fraction"] is None


def test_no_future_fill_one_second_age_and_recovery(tmp_path):
    # First quote is valid at second 1, then goes stale. The quote arriving
    # 1 ns after second 2 cannot retroactively qualify that tick.
    data = rows(0) + [quote(v, 2 * S + 1) for v in SOURCES]
    c = recount(save(tmp_path, complete(data, 3 * S)))["coverage"]
    assert c["scheduled_seconds"] == 4
    assert c["valid_seconds"] == 2
    assert c["causes"] == {"partial_initial_interval": 1, "missing_or_stale": 1}
    assert c["receipt_age_at_use_ms"]["max"] == 1000
    assert c["receipt_age_at_use_ms"]["min"] == 999.999999
    assert c["update_seconds"] == 1


def test_missing_timestamp_and_two_second_edge(tmp_path):
    data = rows(3)
    for e in data:
        if e["venue"] == CB and e["kind"] == "book":
            t = e["mono_ns"] - BASE
            if t == 0:
                e["exchange_ns"] = None
            elif t == S:
                e["exchange_ns"] = UTC - S
            elif t == 2 * S:
                e["exchange_ns"] = UTC - 1
    audit = recount(save(tmp_path, complete(data)))
    assert audit["coverage"]["causes"] == {
        "partial_initial_interval": 1,
        "exchange_stamp": 1,
    }
    cb = audit["venues"][CB]
    assert cb["book"]["missing_stamp"] == 1
    assert cb["scores"]["timestamped_books"]["fraction"] == 0.75
    assert cb["coverage"]["valid_seconds"] == 2


def test_late_bounded_book_then_recovery_in_same_second(tmp_path):
    data = [clock(), quote(CB, 3 * S, exchange_ns=UTC + 2 * S)] + rows()
    result = recount(save(tmp_path, complete(data)))
    c = result["coverage"]
    assert c["causes"] == {"partial_initial_interval": 1, "integrity_gap": 1}
    assert c["valid_seconds"] == 8
    assert c["six_mark_seconds"] == 1
    assert c["oldest_age_at_use_ms"]["n"] == 0  # Bitstamp has no probe
    cb = result["venues"][CB]
    assert cb["book"]["bound_exceeds_one_second"] == 1
    assert cb["book"]["same_receipt"] == 1
    assert cb["coverage"]["oldest_age_at_use_ms"]["n"] == 8
    assert cb["coverage"]["oldest_age_at_use_ms"]["min"] == 54.1001
    assert cb["scores"]["continuity"]["fraction"] == 8 / 9


def test_probe_expiry_impossible_interval_and_slow_probe(tmp_path):
    data = [clock(KR), clock(rtt=500 * MS + 1)] + rows(66)
    data.append(quote(KR, 66 * S + 1))
    data.append(trade(KR, S, 6, exchange_ns=UTC + 2 * S))
    audit = recount(save(tmp_path, complete(data)))
    k = audit["venues"][KR]
    assert k["book"]["no_probe"] == 2
    assert k["book"]["oldest_age_ms"]["n"] == 66
    assert k["trade"]["impossible_interval"] == k["trade"]["negative_apparent_age"] == 1
    assert k["trade"]["oldest_age_ms"]["n"] == 0
    assert audit["venues"][CB]["clock"]["usable_probes"] == 0
    assert audit["coverage"]["valid_seconds"] == 66


def test_local_clock_jump_resets_all_probes(tmp_path):
    data = complete([clock(), clock(KR)] + rows())
    for e in data:
        if e["mono_ns"] >= BASE + 3 * S:
            e["utc_ns"] += 51 * MS
    audit = recount(save(tmp_path, data))
    assert audit["clock_jumps"] == 1
    assert audit["coverage"]["reset_seconds"] == 1
    assert audit["coverage"]["valid_seconds"] == 8
    for source in (CB, KR):
        assert audit["venues"][source]["book"]["no_probe"] == 7


def test_numeric_depth_and_exact_repeats(tmp_path):
    one = quote(BS, 0)
    two = copy.deepcopy(one)
    three = copy.deepcopy(two)
    three["asks"][9][1] = "1.00"
    four = copy.deepcopy(three)
    four["asks"][9][1] = "1.01"
    five = copy.deepcopy(four)
    five["bids"][0][1] = "2"
    tape = save(tmp_path, complete([connect(BS), one, two, three, four, five]))
    bs = recount(tape)["venues"][BS]
    assert bs["book"]["unchanged"] == 2
    assert bs["book"]["exact_book_payload_repeat"] == 1
    assert bs["book"]["same_timestamp_changed_view"] == 2
    assert bs["book"]["depth_only_changed"] == bs["book"]["top_changed"] == 1
    assert bs["scores"]["changed_view"]["fraction"] == 0.5


def test_trade_identity_scoped_to_venue_and_across_sessions(tmp_path):
    same = trade(CB, S, 100)
    data = [
        connect(CB),
        connect(BS),
        same,
        trade(CB, S, 101),
        event(CB, "gap", S, reason="sequence issue"),
        connect(CB, S, 2),
        same,
        connect(CB, S, 3),
        same | {"side": "buy"},
        trade(BS, S, 100),
        trade(BS, 2 * S, 250),
    ]
    result = recount(save(tmp_path, complete(data)))
    cb = result["venues"][CB]
    assert cb["transport"]["gap_categories"] == {"sequence": 1}
    assert cb["trade"]["first_seen"] == 2
    assert cb["trade"]["repeated_identity"] == 1
    assert cb["trade"]["identity_conflict"] == 1
    assert cb["trade"]["repeated_trade_print"] == 1
    assert cb["trade"]["btc"] == {"buy": 0.05, "sell": 0.15, "first_seen": 0.10}
    assert result["venues"][BS]["trade"]["first_seen"] == 2


@pytest.mark.parametrize(
    ("index", "override", "message"),
    [
        (0, {"ordinal": True}, "nonnegative"),
        (0, {"ordinal": 2}, "ordinal"),
        (1, {"mono_ns": BASE - 1}, "regressed"),
        (1, {"mono_ns": 10**22}, "two-day"),
        (2, {"session": 2}, "session"),
        (3, {"snapshot": False}, "snapshot"),
        (4, {"crc32": 0}, "checksum"),
        (5, {"bids": [["101", "1"]] * 10}, "crossed"),
        (6, {"exchange_ns": UTC - 1}, "regressed"),
        (-2, {"counts": {"book": 10}}, "counts"),
        (-1, {"reason": "interrupted"}, "Interrupted"),
    ],
)
def test_invalid_tape_records_rejected_even_past_cap(
    tmp_path, index, override, message
):
    data = complete(rows())
    data[index].update(override)
    with pytest.raises(ValueError, match=message):
        recount(save(tmp_path, data), limit=1)


@pytest.mark.parametrize(
    ("v", "override"),
    [
        (CB, {"seq": 1}),
        (CB, {"trade_id": "3"}),
        (BS, {"seq": 2}),
        (BS, {"trade_id": "1"}),
        (KR, {"seq": 3}),
        (KR, {"qty": "0"}),
        (KR, {"side": "unknown"}),
        (KR, {"trade_id": 2}),
    ],
)
def test_bad_trade(tmp_path, v, override):
    records = [connect(v), trade(v, 0, 1), trade(v, S, 2) | override]
    with pytest.raises(ValueError):
        recount(save(tmp_path, complete(records)))


def test_tape_missing_end_truncation_and_duplicate_key(tmp_path):
    data = complete(rows())
    with pytest.raises(ValueError, match="completion"):
        recount(save(tmp_path, data[:-1]))
    path = save(tmp_path, data)
    good = path.read_bytes()
    path.write_bytes(good[:-5])
    with pytest.raises(ValueError, match="incomplete"):
        recount(path, limit=1)
    bad = gzip.decompress(good).replace(b'{"venue"', b'{"ordinal":1,"venue"', 1)
    path.write_bytes(gzip.compress(bad))
    with pytest.raises(ValueError, match="Repeated JSON"):
        recount(path)


def test_limit_changes_only_calendar_and_summary_scores(tmp_path):
    tape = save(tmp_path, complete(rows() + [trade(BS, 9 * S, 4)]))
    audit = recount(tape, limit=3)
    assert audit["coverage"]["scheduled_seconds"] == 3
    assert audit["coverage"]["valid_seconds"] == 2
    assert audit["coverage"]["trade_seconds"] == 0
    assert audit["venues"][BS]["trade"]["events"] == 1
    assert audit["venues"][BS]["book"]["events"] == 10
    assert audit["records"] == 37
    reference = tmp_path / "quality.json"
    reference.write_text(json.dumps(audit))
    with pytest.raises(ValueError, match="limit"):
        verify(tape, reference)
    with pytest.raises(ValueError, match="limit"):
        verify(tape, reference, limit=4)
    assert verify(tape, reference, limit=3)["scheduled_seconds"] == 3


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("schema", True),
        ("sha256", "0" * 64),
        ("records", 36.0),
        ("bytes", 0),
        ("coverage.valid_seconds", 8),
        ("coverage.receipt_age_at_use_ms.p95", 0.1),
        ("venues.kraken.book.crc_verified", 1),
        ("venues.bitstamp.book.identity_conflict", 0),
        ("venues.coinbase.trade.btc.first_seen", 0),
        ("venues.coinbase.scores.continuity.fraction", 0.95),
        ("venues.kraken.transport.lost_messages", 0),
        ("venues.kraken.clock.rtt_ms.n", 1),
        ("venues.coinbase.book.oldest_age_ms.p50", 0.0),
        ("venues.coinbase.book.unknown", 0),
    ],
)
def test_altered_reference_never_passes(tmp_path, field, replacement):
    tape = save(tmp_path, complete(rows()))
    reference = tmp_path / "quality.json"
    audit = recount(tape)
    node = audit
    *parts, last = field.split(".")
    for p in parts:
        node = node[p]
    node[last] = replacement
    reference.write_text(json.dumps(audit))
    with pytest.raises(ValueError, match="mismatch"):
        verify(tape, reference)


def test_changed_tape_with_unchanged_counts(tmp_path):
    data = complete(rows())
    tape = save(tmp_path, data)
    report = tmp_path / "quality.json"
    report.write_text(json.dumps(recount(tape)))
    # Change absolute displayed levels on every message of one source.
    # Numerical change counts and timing histograms stay the same.
    for row in data:
        if row["venue"] == BS and row["kind"] == "book":
            row["asks"][9][0] = "111"
    save(tmp_path, data)
    with pytest.raises(ValueError, match="sha256"):
        verify(tape, report)


def test_isolated_cli_and_invalid_json(tmp_path):
    tape = save(tmp_path, complete(rows()))
    report = tmp_path / "quality.json"
    report.write_text(json.dumps(recount(tape)))
    script = Path(__file__).resolve().parents[1] / "experiments" / "receipt_check.py"
    args = [sys.executable, "-I", "-S", str(script), str(tape), str(report)]
    output = subprocess.run(args, capture_output=True, text=True, check=True)
    summary = json.loads(output.stdout)
    assert summary["status"] == "matched"
    assert summary["valid_seconds"] == 9
    assert summary["checked_leaves"] > 500
    for bad in ('{"limit":null,"limit":null}', '{"limit":NaN}', "{}"):
        report.write_text(bad)
        output = subprocess.run(args, capture_output=True, text=True)
        assert output.returncode != 0 and not output.stdout
