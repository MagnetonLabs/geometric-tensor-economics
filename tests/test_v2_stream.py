"""Public feed semantics and private recorder behaviour, all offline."""

import asyncio
import gzip
import io
import json
import zlib

import pytest

from gte_ade.v2 import stream as st

ISO = "2026-01-01T00:00:01.123456789Z"
MID = 1_767_225_601
BIDS = [[str(100 - i), "0.10000000"] for i in range(12)]
ASKS = [[str(102 + i), "1.0"] for i in range(12)]


def coin(f, kind, t=1, **fields):
    return f.decode(
        json.dumps(dict(type=kind, product_id="BTC-USD", time=ISO, **fields)), t
    )


def test_coinbase_absolute_updates_preserve_deeper_levels():
    f = st.Feed("coinbase", 0)
    (book,) = coin(f, "snapshot", bids=BIDS, asks=ASKS)
    assert book["exchange_ns"] == MID * st.NS + 123456789
    assert book["bids"] == BIDS[:10]
    (update,) = coin(
        f,
        "l2update",
        changes=[["buy", "100", "0"], ["sell", "102", "0"], ["buy", "99", "2.30"]],
    )
    assert update["bids"][0] == ["99", "2.30"] and update["bids"][-1] == BIDS[10]
    assert update["asks"] == ASKS[1:11]
    with pytest.raises(ValueError, match="crossed"):
        coin(f, "l2update", changes=[["buy", "104", "3"]])


def test_reset_and_trade_snapshot():
    f = st.Feed("coinbase", 0)
    assert not coin(f, "last_match", trade_id=8)
    (trade,) = coin(
        f, "match", trade_id=9, sequence=2320, side="sell", price="9", size="1e-8"
    )
    assert (
        trade["qty"] == "0.00000001" and trade["side"] == "buy" and trade["seq"] == 2320
    )
    with pytest.raises(ValueError, match="trade_id_gap"):
        coin(f, "match", trade_id=11, sequence=2400, side="buy", price="9", size="1")
    with pytest.raises(ValueError, match="before_snapshot"):
        coin(st.Feed("coinbase", 0), "l2update", changes=[])


def test_watchdogs_and_delayed_match_detection():
    f = st.Feed("coinbase", 0)
    coin(f, "last_match", trade_id=5)
    coin(f, "heartbeat", last_trade_id=6)
    with pytest.raises(ValueError, match="missing_match"):
        coin(f, "heartbeat", last_trade_id=6)
    with pytest.raises(ValueError, match="heartbeat_timeout"):
        st.Feed("kraken", 0).check(6 * st.NS)
    with pytest.raises(ValueError, match="snapshot_timeout"):
        st.Feed("bitstamp", 0).check(12 * st.NS)


def _kraken(kind, bids, asks, crc):
    data = dict(
        symbol="BTC/USD",
        timestamp=ISO,
        checksum=crc,
        bids=[dict(price=p, qty=q) for p, q in bids],
        asks=[dict(price=p, qty=q) for p, q in asks],
    )
    # Numeric JSON tokens with trailing fractional zeros must survive parsing.
    return json.dumps(dict(channel="book", type=kind, data=[data])).replace(
        '"0.10000000"', "0.10000000"
    )


def test_kraken_crc_and_repeated_level_changes():
    f = st.Feed("kraken", 0)
    asks = "".join(p + "10" for p, _ in ASKS[:10])
    bids = "".join(p + "10000000" for p, _ in BIDS[:10])
    crc = zlib.crc32((asks + bids).encode())
    (first,) = f.decode(_kraken("snapshot", BIDS[:10], ASKS[:10], crc), 1)
    assert first["crc32"] == crc and first["bids"] == BIDS[:10]
    newer = zlib.crc32(
        (asks + "1012" + "".join(p + "10000000" for p, _ in BIDS[:9])).encode()
    )
    (second,) = f.decode(_kraken("update", [[101, 1], [101, 2]], [], newer), 2)
    assert second["bids"][0] == ["101", "2"]
    assert len(f.bids.amounts) == 10
    with pytest.raises(ValueError, match="checksum"):
        f.decode(_kraken("update", [], [], 0), 3)


def test_kraken_trade_batch_and_clock():
    f = st.Feed("kraken", 0)
    rows = [
        dict(symbol="BTC/USD", trade_id=k, timestamp=ISO, side="sell", price=100, qty=2)
        for k in (34, 35)
    ]
    batch = json.dumps(dict(channel="trade", type="update", data=rows))
    assert [(t["trade_id"], t["side"]) for t in f.decode(batch, 1)] == [
        ("34", "sell"),
        ("35", "sell"),
    ]
    f.ping = (10, 13)
    (clock,) = f.decode(json.dumps(dict(method="pong", req_id=10, time_out=ISO)), 50)
    assert clock["rtt_ns"] == 37 and clock["resolution_ns"] == 1000
    assert clock["exchange_ns"] == MID * st.NS + 123456789


def bitstamp(f, trade=False, **fields):
    timestamp = dict(timestamp=str(MID), microtimestamp=str(MID * 1_000_000 + 123456))
    channel, event = (
        ("live_trades_btcusd", "trade") if trade else ("order_book_btcusd", "data")
    )
    return f.decode(
        json.dumps(dict(channel=channel, event=event, data=timestamp | fields)), 1
    )[0]


def test_bitstamp_complete_replacement_and_decimal_strings():
    f = st.Feed("bitstamp", 0)
    assert bitstamp(f, bids=BIDS, asks=ASKS)["bids"] == BIDS[:10]
    assert bitstamp(f, bids=BIDS[2:], asks=ASKS)["bids"] == BIDS[2:]
    for tid, kind, side in [(2, 0, "buy"), (48, 1, "sell")]:
        trade = bitstamp(
            f, True, type=kind, id=tid, amount_str="0.00000010", price_str="10.01"
        )
        assert trade["side"] == side and trade["qty"] == "0.00000010"
        assert trade["exchange_ns"] == MID * st.NS + 123456000
    with pytest.raises(ValueError, match="book_timeout"):
        f.check(7 * st.NS)


def test_receipt_order_for_batched_frames():
    buf = io.BytesIO()
    sink = st.Sink(buf)
    sink.write("coinbase", (4, 12), "connected")
    sink.write("kraken", (5, 20), "gap", reason="test")
    sink.write("kraken", (5, 20), "end")
    with pytest.raises(RuntimeError, match="receipt order"):
        sink.write("bitstamp", (4, 21), "connected")
    rows = list(map(json.loads, buf.getvalue().splitlines()))
    assert [r["ordinal"] for r in rows] == [1, 2, 3]
    assert rows[0]["exchange_ns"] is None and rows[0]["seq"] is None


def test_private_file_no_overwrite(tmp_path, monkeypatch):
    async def fake(sink, seconds):
        await asyncio.sleep(0)
        sink.write("coinbase", (1, 2), "end", reason="test")

    monkeypatch.setattr(st, "_capture", fake)
    for bad in ("../escape", "a/b", ".", "", "a b"):
        with pytest.raises(ValueError):
            st.record(bad, 1, tmp_path)
    for bad in (0, -1, 86401, True):
        with pytest.raises(ValueError):
            st.record("test", bad, tmp_path)
    st.record("test", 1, tmp_path)
    path = tmp_path / "test.jsonl.gz"
    assert path.stat().st_mode & 0o077 == 0
    assert json.loads(gzip.decompress(path.read_bytes()))["kind"] == "end"
    with pytest.raises(FileExistsError):
        st.record("test", 1, tmp_path)


def test_fresh_subscription_required_after_socket_failure(monkeypatch):
    connections = []
    buf = io.BytesIO()
    sink = st.Sink(buf)

    class Socket:
        closed = False

        async def close(self):
            self.closed = True

    async def opened(url, **options):
        conn = Socket()
        connections.append(conn)
        return conn

    async def read(ws, venue, feed, output):
        if len(connections) == 1:
            stamp = st.receipt()
            (book,) = coin(feed, "snapshot", t=stamp[0], bids=BIDS, asks=ASKS)
            output.write(venue, stamp, **book)
            raise OSError("fake disconnect")
        assert feed.last_book is None
        assert not feed.bids.prices and not feed.asks.prices
        raise asyncio.CancelledError

    async def no_delay(seconds):
        assert seconds == 1

    monkeypatch.setattr(st, "connect", opened)
    monkeypatch.setattr(st, "_read", read)
    monkeypatch.setattr(st.asyncio, "sleep", no_delay)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(st._venue("coinbase", sink))
    assert all(c.closed for c in connections)
    rows = list(map(json.loads, buf.getvalue().splitlines()))
    assert [r["kind"] for r in rows] == ["connected", "book", "gap", "connected"]
    assert rows[-1]["session"] == 2


def test_missing_subscription_and_corrupt_levels():
    f = st.Feed("bitstamp", 0)
    f.last_book = 10 * st.NS
    with pytest.raises(ValueError, match="subscription_timeout"):
        f.check(11 * st.NS)
    with pytest.raises(ValueError, match="subscription_rejected"):
        st.Feed("kraken", 0).decode('{"method":"subscribe","success":false}', 1)
    for price in ("0", "-1", "Infinity", "NaN", "1_2", " " * 100 + "2"):
        with pytest.raises(ValueError, match="invalid_decimal"):
            st.Side(True).apply(price, "1")
