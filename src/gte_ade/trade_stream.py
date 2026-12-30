"""Bounded observation of public BTC/USD trade updates. No credentials or orders.

One new private JSONL log interleaves all venues by application receipt.
Coinbase matches report the maker side. The other two report aggressor side.
Coinbase last_match and Bitfinex snapshots are historical. For Bitfinex use
the confirmed tu only, so its receive time includes the update delay.
Coinbase gap warnings use product trade IDs, never full-feed sequences.
The absence of errors does not establish completeness on any venue.

https://docs.cdp.coinbase.com/exchange/websocket-feed/channels
https://www.bitstamp.net/websocket/v2/
https://www.bitstamp.net/api/#tag/Transactions-public
https://docs.bitfinex.com/reference/ws-public-trades
"""

import argparse
import asyncio
import json
import os
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path

from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from .books import _ISO, _quantity, _unique_object, _unix
from .live_data import CLOCK_SKEW, _now, _utc

DIRECTORY = Path("data/raw/flow")
CHANNEL = "live_trades_btcusd"
FEEDS = {
    "coinbase": (
        "wss://ws-feed.exchange.coinbase.com",
        {
            "type": "subscribe",
            "product_ids": ["BTC-USD"],
            "channels": ["matches", "heartbeat"],
        },
    ),
    "bitstamp": (
        "wss://ws.bitstamp.net",
        {"event": "bts:subscribe", "data": {"channel": CHANNEL}},
    ),
    "bitfinex": (
        "wss://api-pub.bitfinex.com/ws/2",
        {
            "event": "subscribe",
            "channel": "trades",
            "symbol": "tBTCUSD",
        },
    ),
}


def _id(number):
    if not re.fullmatch(r"[1-9][0-9]{0,19}", str(number)):
        raise ValueError("Invalid trade or channel identifier")
    return int(number)


def _time(number, digits):
    if not re.fullmatch(rf"[1-9][0-9]{{{digits - 1}}}", str(number)):
        raise ValueError("Unexpected timestamp precision")
    return _unix(number, 10 ** (19 - digits))


def _price(value):
    return format(_quantity(value), "f")


def _bitstamp_amount(data, key):
    # Prefer the exchange's exact decimal text, checking redundant numeric fields.
    value = data.get(key + "_str", data.get(key))
    if key in data and _quantity(value) != _quantity(data[key]):
        raise ValueError("Conflicting Bitstamp amounts")
    return value


class Feed:
    """One connection, with a separate trade ID namespace per venue."""

    def __init__(self, venue, emit):
        self.venue = venue
        self.emit = emit
        self.confirmed = False
        self.channel_id = None
        self.seen = set()
        self.last_match = None
        self.last_heartbeat = None
        self.pending = set()

    def log(self, kind, received, **fields):
        self.emit(
            dict(
                kind=kind, venue=self.venue, received_at=received.isoformat(), **fields
            )
        )

    def _confirm(self, received):
        if self.confirmed:
            raise ValueError("Duplicate subscription confirmation")
        self.confirmed = True
        self.log("connected", received, pair="BTC/USD")

    def _trade(self, received, number, price, quantity, side, stamp):
        trade_id = _id(number)
        price, quantity = _price(price), _price(quantity)
        if trade_id in self.seen:
            return
        self.seen.add(trade_id)
        if self.venue == "coinbase":
            prior = self.last_match
            if prior is not None and trade_id != prior + 1:
                self.log(
                    "error",
                    received,
                    reason="trade_id_discontinuity",
                    previous_id=str(prior),
                    trade_id=str(trade_id),
                )
            self.last_match = max(prior or 0, trade_id)
        if stamp > received + CLOCK_SKEW:
            self.log(
                "error", received, reason="future_exchange_time", trade_id=str(trade_id)
            )
        self.log(
            "trade",
            received,
            pair="BTC/USD",
            price=price,
            quantity=quantity,
            side=side,
            exchange_time=stamp.isoformat(),
            trade_id=str(trade_id),
        )

    def _coinbase(self, data, received):
        kind = data["type"]
        if kind == "subscriptions":
            channels = {
                c["name"] for c in data["channels"] if c["product_ids"] == ["BTC-USD"]
            }
            if not {"matches", "heartbeat"} <= channels:
                raise ValueError("Wrong Coinbase channels")
            return self._confirm(received)
        if not self.confirmed or data.get("product_id") != "BTC-USD":
            raise ValueError("Unconfirmed or wrong Coinbase product")
        if kind == "last_match" and self.last_match is None:
            self.last_match = _id(data["trade_id"])
            self.seen.add(self.last_match)
            return
        if kind == "heartbeat":
            trade_id = _id(data["last_trade_id"])
            if (
                self.last_match is not None
                and trade_id > self.last_match
                and trade_id != self.last_heartbeat
            ):
                self.log(
                    "error",
                    received,
                    reason="heartbeat_ahead",
                    trade_id=str(trade_id),
                    previous_id=str(self.last_match),
                )
            self.last_heartbeat = trade_id
            return
        if kind != "match" or not _ISO.fullmatch(data["time"]):
            raise ValueError("Invalid Coinbase message")
        aggressor = {"sell": "buy", "buy": "sell"}[data["side"]]
        self._trade(
            received,
            data["trade_id"],
            data["price"],
            data["size"],
            aggressor,
            _utc(data["time"]),
        )

    def _bitstamp(self, message, received):
        event = message["event"]
        if message.get("channel") != CHANNEL:
            raise ValueError("Unexpected Bitstamp event or channel")
        if event == "bts:subscription_succeeded":
            return self._confirm(received)
        if not self.confirmed or event != "trade":
            raise ValueError("Unexpected Bitstamp message")
        data = message["data"]
        side = {"0": "buy", "1": "sell"}[str(data["type"])]
        stamp = _time(data["microtimestamp"], 16)
        if "timestamp" in data and _time(data["timestamp"], 10) != stamp.floor("s"):
            raise ValueError("Inconsistent Bitstamp timestamps")
        self._trade(
            received,
            data["id"],
            _bitstamp_amount(data, "price"),
            _bitstamp_amount(data, "amount"),
            side,
            stamp,
        )

    def _bitfinex(self, data, received):
        if isinstance(data, dict):
            platform = data.get("platform", {})
            if (
                data["event"] == "info"
                and data.get("version") == 2
                and isinstance(platform, dict)
                and platform.get("status", 1) == 1
                and "code" not in data
            ):
                return
            if (
                data["event"] != "subscribed"
                or data["channel"] != "trades"
                or data["symbol"] != "tBTCUSD"
            ):
                raise ValueError("Unexpected Bitfinex event")
            self.channel_id = _id(data["chanId"])
            return self._confirm(received)
        if (
            not self.confirmed
            or not isinstance(data, list)
            or data[0] != self.channel_id
        ):
            raise ValueError("Unexpected Bitfinex channel")
        if len(data) == 2 and data[1] == "hb":
            return
        if len(data) == 2 and isinstance(data[1], list):
            self.seen.update(_id(row[0]) for row in data[1])
            return
        _, kind, (number, milliseconds, amount, price) = data
        trade_id = _id(number)
        if kind == "te":
            if trade_id not in self.seen:
                self.pending.add(trade_id)
            return
        if kind != "tu":
            raise ValueError("Unexpected Bitfinex update")
        self.pending.discard(trade_id)
        side = "sell" if str(amount).startswith("-") else "buy"
        self._trade(
            received,
            trade_id,
            price,
            str(amount).removeprefix("-"),
            side,
            _time(milliseconds, 13),
        )

    def handle(self, raw, received):
        message = json.loads(raw, parse_float=Decimal, object_pairs_hook=_unique_object)
        if self.venue == "coinbase":
            self._coinbase(message, received)
        elif self.venue == "bitstamp":
            self._bitstamp(message, received)
        else:
            self._bitfinex(message, received)


async def _stream(venue, deadline, emit):
    feed = Feed(venue, emit)
    url, request = FEEDS[venue]
    limit = asyncio.timeout_at(deadline)
    reason = "deadline"
    try:
        async with limit:
            async with connect(
                url, open_timeout=10, close_timeout=1, ping_timeout=10
            ) as ws:
                await ws.send(json.dumps(request))
                while True:
                    # Coinbase emits 1 s heartbeats. Bitfinex sends channel heartbeats
                    # after inactivity. Bitstamp can be quiet and uses WS ping/pong.
                    idle = (
                        {"coinbase": 10, "bitfinex": 35, "bitstamp": None}[venue]
                        if feed.confirmed
                        else 10
                    )
                    async with asyncio.timeout(idle):
                        raw = await ws.recv()
                        received = _now()
                    feed.handle(raw, received)
    except TimeoutError:
        if not limit.expired() or not feed.confirmed:
            reason = "idle_timeout" if feed.confirmed else "subscription_timeout"
            feed.log("error", _now(), reason=reason)
    except (WebSocketException, OSError, EOFError) as exc:
        reason = "connection_interrupted"
        feed.log("error", _now(), reason=reason, detail=type(exc).__name__)
    except (
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        ArithmeticError,
        RecursionError,
    ) as exc:
        reason = "invalid_or_rejected_message"
        feed.log("error", _now(), reason=reason, detail=type(exc).__name__)
    except asyncio.CancelledError:
        reason = "cancelled"
        feed.log("error", _now(), reason=reason)
        raise
    finally:
        if feed.pending:
            feed.log(
                "error", _now(), reason="unconfirmed_updates", count=len(feed.pending)
            )
        feed.log("end", _now(), reason=reason)


async def capture(name: str, seconds: int):
    """Simultaneous subscription attempts with a single monotonic cutoff."""
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", name):
        raise ValueError("Expected a simple capture name without a path or extension")
    if type(seconds) is not int or not 1 <= seconds <= 86400:
        raise ValueError("Duration must be 1 to 86400 whole seconds")
    DIRECTORY.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = DIRECTORY / f"{name}.jsonl"
    counts = {venue: Counter() for venue in FEEDS}
    with open(
        path,
        "x",
        encoding="utf-8",
        buffering=1,
        opener=lambda p, flags: os.open(p, flags, 0o600),
    ) as stream:

        def emit(row):
            stream.write(json.dumps(row, allow_nan=False, separators=(",", ":")) + "\n")
            counts[row["venue"]][row["kind"]] += 1

        deadline = asyncio.get_running_loop().time() + seconds
        async with asyncio.TaskGroup() as tasks:
            for venue in FEEDS:
                tasks.create_task(_stream(venue, deadline, emit))
    return dict(path=str(path), counts=counts)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True)
    parser.add_argument("--seconds", type=int, default=90)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(asyncio.run(capture(args.name, args.seconds))))
    except (ValueError, FileExistsError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
