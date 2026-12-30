"""Synthetic public trade feed messages. No network or credentials."""

import asyncio
import json
from contextlib import asynccontextmanager

import pandas as pd
import pytest

from gte_ade import trade_stream as ts

NOW = pd.Timestamp("2026-12-30T05:00:01Z")
STAMP = NOW - pd.Timedelta(milliseconds=567)
ACK = {
    "coinbase": {
        "type": "subscriptions",
        "channels": [
            {"name": k, "product_ids": ["BTC-USD"]} for k in ("matches", "heartbeat")
        ],
    },
    "bitstamp": {
        "event": "bts:subscription_succeeded",
        "channel": "live_trades_btcusd",
    },
    "bitfinex": {
        "event": "subscribed",
        "channel": "trades",
        "chanId": 12,
        "symbol": "tBTCUSD",
    },
}
MATCH = dict(
    type="match",
    product_id="BTC-USD",
    trade_id=42,
    side="buy",
    time=STAMP.isoformat(),
    size="0.001",
    price="10000.05",
    sequence=137,
)
TRADE = dict(
    id=13,
    type=0,
    microtimestamp=str(STAMP.value // 1000),
    timestamp=str(int(STAMP.timestamp())),
    amount=0.001,
    amount_str="0.00100000",
    price_str="10000.05",
    price=10000.05,
)


def fixture(venue):
    rows = []
    feed = ts.Feed(venue, rows.append)

    def send(message):
        feed.handle(json.dumps(message), NOW)

    send(ACK[venue])
    assert rows.pop() == dict(
        kind="connected", venue=venue, received_at=NOW.isoformat(), pair="BTC/USD"
    )
    return send, rows


def test_coinbase_maker_inversion_last_match_and_heartbeat():
    send, rows = fixture("coinbase")
    send(MATCH | dict(type="last_match", trade_id=41))
    assert not rows
    send(MATCH)
    send(MATCH)
    send(MATCH | dict(trade_id=43, sequence=583, side="sell"))
    assert [r["side"] for r in rows] == ["sell", "buy"]
    assert rows[0] == dict(
        kind="trade",
        pair="BTC/USD",
        venue="coinbase",
        price="10000.05",
        quantity="0.001",
        side="sell",
        exchange_time=STAMP.isoformat(),
        received_at=NOW.isoformat(),
        trade_id="42",
    )
    send(dict(type="heartbeat", product_id="BTC-USD", last_trade_id=44))
    send(MATCH | dict(trade_id=45))
    assert [r["reason"] for r in rows if r["kind"] == "error"] == [
        "heartbeat_ahead",
        "trade_id_discontinuity",
    ]
    assert rows[-1]["trade_id"] == "45"


def test_bitstamp_aggressor_microseconds_and_nonconsecutive_ids():
    send, rows = fixture("bitstamp")
    for ident, side in [(13, 0), (31, "1")]:
        msg = dict(
            event="trade", channel=ts.CHANNEL, data=TRADE | dict(id=ident, type=side)
        )
        send(msg)
        send(msg)
    assert [r["side"] for r in rows] == ["buy", "sell"]
    assert rows[0]["quantity"] == "0.00100000"
    assert rows[0]["exchange_time"] == STAMP.isoformat()


def test_bitfinex_confirmed_only_no_snapshot_replay_or_double_count():
    send, rows = fixture("bitfinex")
    ms = STAMP.value // 1_000_000
    send([12, "hb"])
    send([12, [[34, ms, 0.003, 100]]])
    send([12, "tu", [34, ms, 0.003, 100]])
    send([12, "te", [35, ms, -0.002, 100]])
    assert not rows
    send([12, "tu", [35, ms, -0.002, 100]])
    send([12, "tu", [35, ms, -0.002, 100]])
    send([12, "tu", [83, ms, 1e-8, 99]])
    assert [r["side"] for r in rows] == ["sell", "buy"]
    assert [r["quantity"] for r in rows] == ["0.002", "0.00000001"]
    assert rows[0]["exchange_time"] == STAMP.isoformat()


@pytest.mark.parametrize(
    "venue,message",
    [
        ("coinbase", MATCH | {"product_id": "ETH-USD"}),
        ("coinbase", MATCH | {"time": "2026-12-30T00:00:00"}),
        ("coinbase", MATCH | {"side": "BUY"}),
        ("coinbase", MATCH | {"size": "0"}),
        ("coinbase", MATCH | {"price": "NaN"}),
        (
            "bitstamp",
            dict(event="trade", channel=ts.CHANNEL, data=TRADE | dict(amount=0.05)),
        ),
        (
            "bitstamp",
            dict(
                event="trade",
                channel=ts.CHANNEL,
                data=TRADE | dict(timestamp="1700000123"),
            ),
        ),
        ("bitstamp", dict(event="bts:request_reconnect")),
        ("bitfinex", [17, "tu", [18, STAMP.value // 1_000_000, 0.5, 50]]),
        ("bitfinex", [12, "tu", [18, STAMP.value // 1000, 0.5, 50]]),
        ("bitfinex", dict(event="info", code=20051)),
    ],
)
def test_invalid_message_never_becomes_trade(venue, message):
    send, rows = fixture(venue)
    with pytest.raises((ValueError, KeyError)):
        send(message)
    assert not rows


@pytest.mark.parametrize(
    "bad_message", ['{"event":"bts:error"}', "[" * 5000 + "]" * 5000]
)
def test_bounded_stream_fault_isolation_and_exclusive_creation(
    tmp_path, monkeypatch, bad_message
):
    monkeypatch.setattr(ts, "DIRECTORY", tmp_path)
    requests = {}
    closed = []

    @asynccontextmanager
    async def fake(url, **kwargs):
        venue = next(k for k, (endpoint, _) in ts.FEEDS.items() if endpoint == url)

        class WS:
            async def send(self, raw):
                requests[venue] = json.loads(raw)

            async def recv(self):
                await asyncio.sleep(0)
                if venue == "bitstamp":
                    return bad_message
                if not getattr(self, "ready", False):
                    self.ready = True
                    return json.dumps(ACK[venue])
                if venue == "coinbase":
                    raise ConnectionResetError()
                if not getattr(self, "sent", False):
                    self.sent = True
                    return json.dumps(
                        [12, "te", [12, STAMP.value // 1_000_000, 0.03, 10]]
                    )
                await asyncio.sleep(60)

        try:
            yield WS()
        finally:
            closed.append(venue)

    monkeypatch.setattr(ts, "connect", fake)
    for name, seconds in [
        ("../file", 1),
        ("test", 0),
        ("sample", 86401),
        ("bad.jsonl", 1),
    ]:
        with pytest.raises(ValueError):
            asyncio.run(ts.capture(name, seconds))
    result = asyncio.run(ts.capture("synthetic", 1))
    path = tmp_path / "synthetic.jsonl"
    assert result["path"] == str(path)
    assert path.stat().st_mode & 0o077 == 0
    assert requests == {k: v[1] for k, v in ts.FEEDS.items()}
    assert set(closed) == set(ts.FEEDS)
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert not any(r["kind"] == "trade" for r in rows)
    assert sorted(r["venue"] for r in rows if r["kind"] == "end") == sorted(ts.FEEDS)
    assert {r["venue"] for r in rows if r["kind"] == "connected"} == {
        "coinbase",
        "bitfinex",
    }
    assert {r["reason"] for r in rows if r["kind"] == "error"} == {
        "connection_interrupted",
        "invalid_or_rejected_message",
        "unconfirmed_updates",
    }
    original = path.read_bytes()
    with pytest.raises(FileExistsError):
        asyncio.run(ts.capture("synthetic", 1))
    assert path.read_bytes() == original
