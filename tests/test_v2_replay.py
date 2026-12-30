"""Synthetic normalized sessions. No network, paid data or wall clock."""

import gzip
import json
import math
from collections import Counter

import pytest

from gte_ade.v2.execution import Arbitrage
from gte_ade.v2.replay import VENUES, events, frames, frames_from_events
from gte_ade.v2.stream import checksum

T, Q, MS = 10_000_000_000, 250_000_000, 1_000_000
OFFSET = 1_790_000_000_000_000_000
C, K, B = "coinbase", "kraken", "bitstamp"


def event(v, kind, t=T, **extra):
    return (
        dict(
            venue=v, kind=kind, mono_ns=t, utc_ns=t + OFFSET, seq=None, exchange_ns=None
        )
        | extra
    )


def connect(v=C, t=T, session=1):
    return event(v, "connected", t, session=session, pair="BTC/USD")


def quote(v=C, t=T, bid=99, bq=2, aq=3, initial=True, **extra):
    bids = [[str(bid - i), str(bq)] for i in range(10)]
    asks = [[str(bid + 2 + i), str(aq)] for i in range(10)]
    return (
        event(
            v,
            "book",
            t,
            bids=bids,
            asks=asks,
            snapshot=initial,
            crc32=checksum(asks, bids) if v == K else None,
            exchange_ns=t + OFFSET - 20 * MS,
        )
        | extra
    )


def clock(v=C, t=T, rtt=25 * MS):
    return event(
        v,
        "clock",
        t,
        source="rest_time" if v == C else "ws_pong",
        resolution_ns=MS if v == C else 1000,
        exchange_ns=t + OFFSET,
        rtt_ns=rtt,
    )


def trade(v=C, t=T, tid=42, side="buy"):
    return event(
        v,
        "trade",
        t,
        trade_id=str(tid),
        qty="0.11",
        price="99.01",
        exchange_ns=t + OFFSET - 30 * MS,
        side=side,
        seq={C: 10 * tid, K: tid, B: None}[v],
    )


def tape(*rows, until=T + Q):
    end = [
        event(
            v,
            "end",
            until,
            reason="duration",
            counts=Counter(e["kind"] for e in rows if e["venue"] == v),
        )
        for v in VENUES
    ]
    return [dict(e, ordinal=i) for i, e in enumerate((*rows, *end), 1)]


def replay(*rows, **kw):
    return list(frames_from_events(iter(tape(*rows, **kw))))


def test_file_order_inclusive_boundary_and_complete_activity():
    data = replay(
        connect(t=T + 1),
        quote(t=T + 3),
        quote(t=T + Q, bid=101, bq=4, initial=False),
        quote(t=T + Q, bid=101, bq=5, aq=2, initial=False),
        trade(t=T + Q),
        trade(t=T + Q, tid=43, side="sell"),
        quote(t=T + Q + 1, bid=99, initial=False),
        until=T + 3 * Q + 1,
    )
    assert [f.mono_ns for f in data] == [T + Q, T + 2 * Q, T + 3 * Q]
    first, second, last = data
    assert first.books[C]["ordinal"] == 4
    assert first.activity[C] == dict(
        trades=2,
        buy_qty=0.11,
        sell_qty=0.11,
        updates=3,
        ofi=4 + 3 + (5 - 4) + (3 - 2),
        variation=pytest.approx(1e4 * math.log(102 / 100)),
        gaps=0,
    )
    assert second.activity[C]["ofi"] == -5 - 3
    assert second.activity[C]["variation"] == pytest.approx(1e4 * math.log(102 / 100))
    assert second.activity[C]["trades"] == 0
    assert all(set(f.activity) == set(VENUES) for f in data)
    assert all(not v for a in last.activity.values() for v in a.values())
    assert last.books[C] is second.books[C]


def test_future_jump_and_probe_cannot_change_earlier_frames():
    prefix = connect(), quote()
    control = replay(*prefix, until=T + 3 * Q)
    records = tape(
        *prefix, clock(t=T + Q + MS), quote(t=T + 2 * Q, initial=False), until=T + 3 * Q
    )
    for e in records[2:]:
        e["utc_ns"] -= 500 * MS
    shifted = list(frames_from_events(records))
    assert control[:2] == shifted[:2]
    after = shifted[2]
    assert after.utc_ns == after.mono_ns + OFFSET - 500 * MS
    assert after.books[C]["generation"] == 1
    assert after.activity[C]["gaps"] == 1
    assert after.activity[C]["ofi"] == 0
    # The clock request straddled the wall jump.
    assert not after.books[C]["clock_ok"]


def test_clock_bounds_and_paper_execution():
    first, second = replay(
        clock(),
        connect(),
        quote(bid=105),
        connect(K),
        clock(K),
        quote(K),
        connect(B),
        quote(B, bid=200),
    )
    for v, precision in ((C, MS), (K, 1000)):
        book = first.books[v]
        assert book["clock_ok"]
        epsilon = precision + 2 * MS + 4500
        assert book["min_origin_ns"] == T - 45 * MS - epsilon
        assert book["max_origin_ns"] == T - 20 * MS + epsilon
    assert first.books[B]["clock_ok"] is False
    assert first.books[B]["min_origin_ns"] is first.books[B]["max_origin_ns"] is None
    sim = Arbitrage()
    route = sim.check(first.mono_ns, first.books)
    assert (route["buy"], route["sell"]) == (K, C)
    assert sim.settle(second.mono_ns, second.books)["status"] == "full"


def test_last_usable_probe_and_coinbase_batch_origin():
    frame = replay(
        connect(),
        clock(),
        quote(exchange_ns=None),
        clock(t=T + Q - 1, rtt=500 * MS + 1),
        quote(t=T + Q, initial=False),
    )[-1]
    book = frame.books[C]
    assert book["clock_ok"]
    assert book["min_origin_ns"] == T + Q - (20 + 25 + 3 + 50) * MS - 25500


def test_probe_expiry_and_no_retroactive_time_correction():
    expiry = T + 65_000_000_000
    data = replay(
        connect(),
        quote(exchange_ns=None),
        clock(t=T + MS),
        quote(t=expiry, initial=False),
        until=expiry + Q,
    )
    assert not data[1].books[C]["clock_ok"]
    assert data[-2].books[C]["clock_ok"]
    assert not data[-1].books[C]["clock_ok"]
    assert data[-1].books[C]["max_origin_ns"] is None
    first = replay(connect(), clock(rtt=500 * MS + 1), quote())[0]
    assert not first.books[C]["clock_ok"]


def test_stale_and_impossible_origin_cannot_restore_old_mark():
    first, second = replay(
        connect(),
        clock(),
        quote(),
        quote(t=T + Q, initial=False, exchange_ns=OFFSET + T + 2 * Q),
    )
    assert first.books[C]["clock_ok"] and C not in second.books
    data = replay(connect(), clock(), quote(), connect(B), quote(B), until=T + 5 * Q)
    assert set(data[4].books) == {
        B
    }  # older than 1 s by earliest origin, still fresh locally
    assert not data[-1].books
    data = replay(connect(), clock(), quote(exchange_ns=T + OFFSET - 990 * MS))
    assert not data[0].books


def test_gap_and_reconnect_break_trade_clock_and_ofi_continuity():
    first, empty, reconnected, again = replay(
        connect(),
        clock(),
        quote(),
        trade(),
        event(C, "gap", T + Q, reason="timeout"),
        connect(t=T + Q, session=2),
        trade(t=T + Q, tid=70),
        quote(t=T + 2 * Q, bid=104),
        connect(t=T + 3 * Q, session=3),
        quote(t=T + 3 * Q, bid=90),
        until=T + 3 * Q,
    )
    assert first.books[C]["generation"] == 0
    assert empty.books == {} and empty.activity[C]["gaps"] == 1
    assert reconnected.books[C]["generation"] == 1
    assert not reconnected.books[C]["clock_ok"]
    assert again.books[C]["generation"] == 2
    for f in [reconnected, again]:
        assert f.activity[C]["ofi"] == f.activity[C]["variation"] == 0


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ((connect(), quote(initial=False)), "snapshot"),
        ((connect(), quote(), quote()), "snapshot"),
        ((connect(), event(C, "gap", reason="drop"), quote()), "disconnected"),
        ((connect(), quote(), quote(initial=False, exchange_ns=T)), "regression"),
        ((connect(K), quote(K, crc32=0)), "CRC32"),
        ((connect(), quote(crc32=1)), "CRC32"),
        ((connect(), quote(bids=[])), "depth"),
        ((connect(), quote(bq="NaN")), "decimal"),
        ((connect(), quote(aq=0)), "quantity"),
        ((connect(), trade(), trade(tid=44)), "trade ID"),
        ((connect(), trade(), trade(tid=43) | dict(seq=417)), "sequence"),
        ((connect(K), trade(K) | dict(seq=44)), "sequence"),
        ((connect(B), trade(B), trade(B, tid=41)), "trade ID"),
        ((connect(B), clock(B)), "probe"),
    ],
)
def test_invalid_session(rows, message):
    with pytest.raises(ValueError, match=message):
        replay(*rows)


def test_bitstamp_ids_can_skip_and_snapshots_replace():
    data = replay(connect(B), trade(B), trade(B, tid=44), quote(B), quote(B, bid=90))
    assert data[0].activity[B]["trades"] == 2
    assert data[0].books[B]["bids"][0][0] == "90"


@pytest.mark.parametrize(
    ("index", "change", "message"),
    [
        (0, dict(ordinal=True), "integer"),
        (1, dict(ordinal=3), "ordinal"),
        (1, dict(mono_ns=T - 1), "regression"),
        (1, dict(utc_ns=1.5), "integer"),
        (1, dict(pair="ETH/USD"), "pair"),
        (-2, dict(counts={}), "counts"),
        (-2, dict(reason="interrupted"), "interrupted"),
        (-1, dict(venue=C), "after end"),
    ],
)
def test_strict_file_integrity(index, change, message):
    rows = tape(connect(), quote())
    rows[index].update(change)
    with pytest.raises(ValueError, match=message):
        list(frames_from_events(rows))


def test_gzip_roundtrip_checks_trailer_and_end_markers(tmp_path):
    path = tmp_path / "recording.jsonl.gz"
    rows = tape(connect(), quote(), until=T + 4 * Q)

    def write(records):
        with gzip.open(path, "wt") as stream:
            for row in records:
                print(json.dumps(row), file=stream)

    write(rows)
    assert list(events(path)) == rows
    assert list(frames(path)) == list(frames_from_events(rows))
    path.write_bytes(path.read_bytes()[:-4])
    with pytest.raises(EOFError):
        list(frames(path))
    write(rows[:-1])
    with pytest.raises(ValueError, match="missing end"):
        list(events(path))


def test_lazy_with_one_event_lookahead_and_no_future_book():
    def generate():
        yield from tape(connect(), quote(), trade(t=T + Q))[:3]
        raise RuntimeError("no further reads allowed")

    frame = next(frames_from_events(generate()))
    assert frame.mono_ns == T and frame.activity[C]["trades"] == 0


def test_replacement_does_not_hide_an_invalid_quote_inside_tick():
    decision, arrival = replay(
        connect(),
        clock(),
        quote(),
        quote(t=T + MS, bid=102, initial=False, exchange_ns=T + OFFSET + 100 * MS),
        quote(t=T + Q, bid=103, initial=False),
    )
    assert arrival.books[C]["clock_ok"]
    assert arrival.books[C]["generation"] != decision.books[C]["generation"]
    assert arrival.activity[C]["gaps"] == 1
    assert arrival.activity[C]["updates"] == 2
    assert arrival.activity[C]["ofi"] == 0


@pytest.mark.parametrize("case", ["duplicate", "cross", "crc", "trailing"])
def test_depth_integrity_includes_non_top_levels_and_decimal_format(case):
    book = quote(K)
    if case == "duplicate":
        book["bids"][8] = book["bids"][9]
    elif case == "cross":
        book["bids"][0][0] = book["asks"][0][0]
    elif case == "crc":
        del book["crc32"]
    else:
        book["asks"][-1][-1] += ".00"
    with pytest.raises(ValueError):
        replay(connect(K), book)


def test_end_markers_keep_boundary_frame_and_last_partial_interval_is_omitted():
    rows = tape(connect(t=T - 1), quote(), until=T + Q)
    rows[-3]["mono_ns"] -= 1
    rows[-3]["utc_ns"] -= 1
    out = list(frames_from_events(rows))
    assert [f.mono_ns for f in out] == [T, T + Q]
    assert out[-1].books[C]["mono_ns"] == T
    assert replay(connect(t=T + 1), until=T + Q - 1) == []
