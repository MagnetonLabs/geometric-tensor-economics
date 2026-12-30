"""Synthetic receipt-time audit tapes. No credentials, market data or network."""

import gzip
import hashlib
import json
from collections import Counter

import pytest

from gte_ade.v2 import quality, replay
from gte_ade.v2.stream import checksum

C, K, B = "coinbase", "kraken", "bitstamp"
T, S, M = 10_000_000_000, 1_000_000_000, 1_000_000
OFFSET = 1_790_000_000_000_000_000


def record(v, kind, t=T, **kw):
    return (
        dict(
            venue=v, kind=kind, mono_ns=t, utc_ns=OFFSET + t, exchange_ns=None, seq=None
        )
        | kw
    )


def connect(v, t=T, session=1):
    return record(v, "connected", t, session=session, pair="BTC/USD")


def book(v, t=T, *, level=0, qty="0.50", lag=20 * M, initial=True, **kw):
    bids = [[str(100 - i), "0.50"] for i in range(10)]
    asks = [[str(101 + i), "1"] for i in range(10)]
    bids[level][1] = qty
    return (
        record(
            v,
            "book",
            t,
            exchange_ns=OFFSET + t - lag,
            bids=bids,
            asks=asks,
            snapshot=initial,
            crc32=checksum(asks, bids) if v == K else None,
        )
        | kw
    )


def clock(v=C, t=T, rtt=10 * M):
    src, res = replay.CLOCKS[v]
    return record(
        v, "clock", t, source=src, resolution_ns=res, exchange_ns=t + OFFSET, rtt_ns=rtt
    )


def trade(v, t=T, tid=41, **kw):
    return (
        record(
            v,
            "trade",
            t,
            trade_id=str(tid),
            seq=tid if v != B else None,
            price="100",
            qty="0.005",
            side="buy",
            exchange_ns=OFFSET + T,
        )
        | kw
    )


def write(path, rows, end=T + S):
    rows = list(rows)
    for v in replay.VENUES:
        counts = Counter(r["kind"] for r in rows if r["venue"] == v)
        rows.append(record(v, "end", end, reason="duration", counts=counts))
    with gzip.open(path, "wt") as stream:
        for i, row in enumerate(rows, 1):
            print(json.dumps(row | {"ordinal": i}), file=stream)
    return path


@pytest.fixture
def path(tmp_path):
    return tmp_path / "test.jsonl.gz"


def test_completeness_provenance_replay_and_no_identifiers(path):
    rows = [connect(v) for v in replay.VENUES] + [clock(), clock(K)]
    for j in range(10):
        rows.extend(book(v, T + j * S, initial=not j or v == B) for v in replay.VENUES)
    write(path, rows, end=T + 9 * S)
    q = quality.audit(path)
    assert q == quality.audit(path)
    assert q["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert q["elapsed_seconds"] == 9
    assert q["records"] == len(rows) + 3
    assert q["replay_integrity"] == "passed"
    assert q["scheduled_seconds"] == 10
    assert q["coverage"]["valid_seconds"] == 9
    assert q["coverage"]["six_mark_seconds"] == 4
    assert q["coverage"]["outage_ms"]["p95"] == 1000
    assert q["coverage"]["oldest_age_at_use_ms"]["n"] == 0
    assert q["venues"][K]["book"]["crc_verified"] == 10
    assert q["venues"][C]["scores"]["within_one_second_bound"]["fraction"] == 1
    assert q["venues"][B]["scores"]["within_one_second_bound"]["fraction"] is None
    assert q["venues"][B]["scores"]["quote_age_bounded"]["fraction"] == 0
    assert q["venues"][C]["scores"]["first_seen_trade"]["fraction"] is None
    report = json.dumps(q, allow_nan=False)
    assert all(
        x not in report for x in ("test.jsonl.gz", '"bids"', '"asks"', '"trade_id"')
    )
    short = quality.audit(path, limit=3)
    assert short["coverage"]["valid_seconds"] == 2
    assert short["venues"][C]["book"]["events"] == 10


def test_first_interval_is_incomplete_even_with_four_timer_ticks(path):
    start = T - 800 * M
    rows = [connect(B, start), book(B, start), book(B, T + S)]
    q = quality.audit(write(path, rows))
    assert q["venues"][B]["coverage"]["causes"] == {"partial_initial_interval": 1}
    assert q["venues"][B]["coverage"]["full_seconds"] == 1


def test_depth_novelty_is_distinct_from_exact_payload_repetition(path):
    rows = [
        connect(B),
        book(B),
        book(B),
        book(B, T + 1),
        book(B, T + 2, qty="0.5"),
        book(B, T + 2, level=8, qty="3"),
        book(B, T + 3, qty="4"),
    ]
    q = quality.audit(write(path, rows))["venues"][B]
    b = q["book"]
    assert b["initial"] == 1 and b["unchanged"] == 3
    assert b["repeated_snapshot_view"] == 3
    assert b["exact_book_payload_repeat"] == 1
    assert b["depth_only_changed"] == b["top_changed"] == 1
    assert b["same_timestamp_changed_view"] == 1
    assert b["identity_conflict"] is None
    assert q["scores"]["changed_view"] == {"n": 2, "denominator": 5, "fraction": 0.4}


def test_trade_repeat_identity_conflict_and_distinct_aggressors(path):
    rows = [
        connect(C),
        trade(C),
        trade(C, tid=42),
        connect(K),
        trade(K),
        record(C, "gap", reason="ValueError: trade_id_gap PRIVATE-MARKER"),
        connect(C, T + 1, 2),
        trade(C, T + 1),
        connect(C, T + 2, 3),
        trade(C, T + 2, side="sell"),
    ]
    report = quality.audit(write(path, rows))
    c = report["venues"][C]
    assert "PRIVATE-MARKER" not in json.dumps(report)
    assert c["transport"]["reconnects"] == 2
    assert c["transport"]["gap_categories"] == {"sequence": 1}
    assert c["trade"]["first_seen"] == 2
    assert c["trade"]["repeated_identity"] == 1
    assert c["trade"]["identity_conflict"] == 1
    assert c["trade"]["repeated_trade_print"] == 1
    assert c["trade"]["same_receipt"] == 1
    assert c["trade"]["btc"] == {"buy": 0.015, "sell": 0.005, "first_seen": 0.01}
    assert report["venues"][K]["trade"]["first_seen"] == 1


def test_unavailable_clock_and_unobserved_venue_are_unknown(path):
    rows = [connect(C), book(C, exchange_ns=None)]
    report = quality.audit(write(path, rows))
    v = report["venues"][C]
    assert v["coverage"]["causes"]["exchange_stamp"] == 1
    assert v["book"]["missing_stamp"] == 1
    assert v["book"]["apparent_age_ms"]["p50"] is None
    assert v["book"]["oldest_age_ms"]["n"] == 0
    assert v["trade"]["events"] == 0
    absent = report["venues"][B]
    assert absent["scores"]["continuity"]["fraction"] is None
    assert absent["scores"]["coverage"]["fraction"] == 0
    assert absent["transport"]["lost_messages"] is None
    assert absent["clock"]["source"] is None
    assert absent["clock"]["clock_failures"] is None
    assert absent["coverage"]["outage_ms"]["max"] == 2000


def test_clock_uncertainty_and_fresh_replacement_cannot_hide_a_gap(path):
    rows = [
        connect(C),
        clock(),
        book(C),
        trade(C),
        book(C, T + S, lag=980 * M, initial=False),
        book(C, T + S, initial=False),
        book(C, T + 2 * S, initial=False),
    ]
    q = quality.audit(write(path, rows, T + 2 * S))["venues"][C]
    # Coinbase book updates include a 50 ms allowance, individual trades do not.
    assert q["book"]["oldest_age_ms"]["max"] == pytest.approx(1043.003)
    assert q["trade"]["oldest_age_ms"]["max"] == pytest.approx(13.001)
    assert q["book"]["bound_exceeds_one_second"] == 1
    assert q["book"]["over_one_second_apparent"] == 0
    assert q["coverage"]["valid_seconds"] == 1
    assert q["coverage"]["causes"]["integrity_gap"] == 1
    assert q["coverage"]["reset_seconds"] == 1
    assert q["scores"]["continuity"]["fraction"] == 0.5
    assert q["transport"]["recorder_gaps"] == 0


def test_clock_jump_and_rtt_exclusion(path):
    rows = [
        connect(C),
        clock(),
        book(C),
        clock(C, T + S),
        clock(C, T + S, rtt=501 * M),
        book(C, T + S, initial=False),
    ]
    for r in rows[3:]:
        r["utc_ns"] += 100 * M
    report = quality.audit(write(path, rows))
    # Jump back on the end markers also invalidates clocks.
    assert report["clock_jumps"] == 2
    c = report["venues"][C]
    assert c["clock"]["usable_probes"] == 1
    assert c["clock"]["probes"] == 3
    assert c["book"]["no_probe"] == 1
    assert c["coverage"]["reset_seconds"] == 1
    assert c["coverage"]["valid_seconds"] == 0


def test_future_and_old_stamps_preserve_receipt_order(path):
    rows = [
        connect(C),
        clock(),
        book(C, lag=-S),
        connect(B),
        book(B, lag=3 * S),
        trade(B),
        trade(B, tid=49, exchange_ns=OFFSET + T - S - 1),
    ]
    q = quality.audit(write(path, rows))["venues"]
    assert q[C]["book"]["impossible_interval"] == 1
    assert q[C]["book"]["negative_apparent_age"] == 1
    assert q[C]["book"]["apparent_age_ms"]["p50"] == -1000
    assert q[B]["book"]["over_one_second_apparent"] == 1
    assert q[B]["trade"]["source_time_regressions"] == 1
    assert q[B]["trade"]["same_receipt"] == 1
    assert q[B]["coverage"]["valid_seconds"] == 0
    assert q[B]["coverage"]["causes"]["exchange_stamp"] == 1


def test_clock_expiry_and_lookahead_do_not_retime_earlier_events(path):
    rows = [
        connect(C),
        book(C),
        clock(C, T + 2 * S),
        book(C, T + 2 * S, initial=False),
        book(C, T + 68 * S, initial=False),
    ]
    q = quality.audit(write(path, rows, T + 68 * S))["venues"][C]
    assert q["book"]["no_probe"] == 2
    assert q["book"]["oldest_age_ms"]["n"] == 1
    assert q["coverage"]["valid_seconds"] == 3
    assert q["coverage"]["oldest_age_at_use_ms"]["n"] == 1
    assert q["coverage"]["outage_ms"]["max"] == 65000


def test_corruption_after_requested_grid_still_fails(path):
    rows = [connect(K), book(K), book(K, T + 3 * S, initial=False)]
    write(path, rows, T + 3 * S)
    path.write_bytes(path.read_bytes()[:-4])
    with pytest.raises(EOFError):
        quality.audit(path, limit=1)
    rows[-1]["crc32"] += 1
    with pytest.raises(ValueError, match="CRC32"):
        quality.audit(write(path, rows, T + 3 * S), limit=1)


def test_concurrent_changes_invalidate_digest(path, monkeypatch):
    write(path, [connect(C), book(C)])
    old = replay.events

    def events(p):
        yield from old(p)
        path.write_bytes(path.read_bytes() + b"x")

    monkeypatch.setattr(replay, "events", events)
    with pytest.raises(ValueError, match="changed"):
        quality.audit(path)


@pytest.mark.parametrize("limit", [-1, 0, 1.25, False])
def test_invalid_limit(path, limit):
    with pytest.raises(ValueError, match="positive integer"):
        quality.audit(path, limit=limit)


def test_empty_clock_serializes_nulls(path):
    report = quality.audit(write(path, [], end=T + M))
    assert report["scheduled_seconds"] == 0
    assert report["venues"][C]["scores"]["coverage"]["fraction"] is None
    assert report["venues"][K]["transport"]["gaps_per_hour"] is None
    assert report["coverage"]["outage_ms"]["mean"] is None
    json.dumps(report, allow_nan=False)


def test_signed_histogram_percentiles_are_bounded():
    x = [-(10**18), -521751922, 0, 4234567, 10**19]
    ts = quality._Times()
    for t in x:
        ts.add(t)
    d = ts.report()
    assert d["n"] == 5
    assert d["min"] == x[0] / M
    assert d["max"] == x[-1] / M
    assert d["p50"] == 0
    assert d["p95"] == pytest.approx(d["max"], rel=0.002)
    assert d["min"] <= d["p50"] <= d["p95"] <= d["p99"] <= d["max"]


def test_joint_eligibility_matches_panel_with_reconnect(tmp_path):
    from gte_ade.v2.panel import replay as assemble

    start = T - 800 * M
    rows = [connect(v, start) for v in replay.VENUES]
    for j in range(22):
        if j == 8:
            rows.extend(
                [
                    record(C, "gap", T + j * S, reason="TimeOut"),
                    connect(C, T + j * S, session=2),
                ]
            )
        rows.extend(
            book(v, T + j * S, initial=j == 0 or v == B or (v == C and j == 8))
            for v in replay.VENUES
        )
    path = write(tmp_path / "replay.jsonl.gz", rows, end=T + 21 * S)
    for cap in (15, None):
        q = quality.audit(path, limit=cap)["coverage"]
        p = assemble(path, limit=cap).quality
        assert q["six_mark_seconds"] == p["observations"]
        assert q["scheduled_seconds"] == p["scheduled"]
        assert q["causes"] | {"ok": q["valid_seconds"]} == p["status"]
