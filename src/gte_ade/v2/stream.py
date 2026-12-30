"""Bounded public BTC/USD recorder. Protocol and caveats in docs/v2-stream.md."""

import argparse
import asyncio
import bisect
import gzip
import json
import os
import re
import time
import zlib
from collections import Counter
from decimal import Decimal
from pathlib import Path

import httpx
import pandas as pd
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

NS = 1_000_000_000
DEPTH = 10
MAX_LEVELS = 120_000
_DECIMAL = re.compile(r"[0-9]+(?:\.[0-9]+)?(?:[Ee][+-]?[0-9]+)?")
ENDPOINTS = {
    "coinbase": "wss://ws-feed.exchange.coinbase.com",
    "kraken": "wss://ws.kraken.com/v2",
    "bitstamp": "wss://ws.bitstamp.net",
}
SUBSCRIBE = {
    "coinbase": [
        dict(
            type="subscribe",
            product_ids=["BTC-USD"],
            channels=["level2_batch", "matches", "heartbeat"],
        )
    ],
    "kraken": [
        dict(
            method="subscribe",
            params=dict(channel="book", symbol=["BTC/USD"], depth=DEPTH),
        ),
        dict(
            method="subscribe",
            params=dict(channel="trade", symbol=["BTC/USD"], snapshot=False),
        ),
    ],
    "bitstamp": [
        dict(event="bts:subscribe", data=dict(channel=ch))
        for ch in ["order_book_btcusd", "live_trades_btcusd"]
    ],
}


def receipt():
    return time.monotonic_ns(), time.time_ns()


def _iso(value):
    if not isinstance(value, str) or not value.endswith("Z") or "T" not in value:
        raise ValueError("missing_utc_time")
    return pd.Timestamp(value).value


def _integer(x):
    if not str(x).isascii() or not str(x).isdecimal() or len(str(x)) > 24:
        raise ValueError("invalid_integer")
    return int(x)


def _number(value, *, allow_zero=False):
    if isinstance(value, bool) or not isinstance(value, (str, Decimal, int)):
        raise ValueError("invalid_decimal")
    if len(str(value)) > 64 or isinstance(value, str) and not _DECIMAL.fullmatch(value):
        raise ValueError("invalid_decimal")
    x = Decimal(value)
    if (
        not x.is_finite()
        or x < 0
        or (not x and not allow_zero)
        or abs(x.adjusted()) > 30
    ):
        raise ValueError("invalid_decimal")
    return x


def checksum(asks, bids):
    """Kraken v2. Preserve the exact number of trailing fractional zeros."""
    digits = "".join(
        s.replace(".", "").lstrip("0")
        for side in (asks, bids)
        for row in side[:DEPTH]
        for s in row
    )
    return zlib.crc32(digits.encode("ascii"))


class Side:
    """Ascending keys, best at end. Keep deeper Coinbase liquidity for promotion."""

    def __init__(self, bid):
        self.bid = bid
        self.prices = []
        self.amounts = {}

    def _key(self, value):
        p = _number(value)
        return p if self.bid else p.copy_negate()

    def replace(self, rows):
        if len(rows) > MAX_LEVELS:
            raise ValueError("snapshot_too_large")
        levels = {self._key(p): _number(q) for p, q in rows}
        if len(levels) != len(rows):
            raise ValueError("duplicate_snapshot_level")
        self.amounts = levels
        self.prices = sorted(levels)

    def apply(self, price, size):
        key = self._key(price)
        qty = _number(size, allow_zero=True)
        if not qty:
            if key in self.amounts:
                self.prices.pop(bisect.bisect_left(self.prices, key))
                del self.amounts[key]
        else:
            if key not in self.amounts:
                if len(self.prices) >= MAX_LEVELS:
                    raise ValueError("book_too_large")
                bisect.insort(self.prices, key)
            self.amounts[key] = qty

    def top(self, truncate=False):
        if len(self.prices) < DEPTH:
            raise ValueError("insufficient_depth")
        if truncate:
            for p in self.prices[:-DEPTH]:
                del self.amounts[p]
            del self.prices[:-DEPTH]
        return [
            [format(p.copy_abs(), "f"), format(self.amounts[p], "f")]
            for p in self.prices[: -DEPTH - 1 : -1]
        ]


class Feed:
    """State belongs to one socket only. Discard the entire instance on a gap."""

    def __init__(self, venue, started):
        self.venue = venue
        self.bids, self.asks = Side(True), Side(False)
        self.started = started
        self.last_book = None
        self.beat = started
        self.beat_count = 0
        self.trade_id = None
        self.heartbeat_id = None
        self.ping = None
        self.last_exchange = None
        self.pending = {
            "coinbase": {"subscriptions"},
            "kraken": {"book", "trade"},
            "bitstamp": {"order_book_btcusd", "live_trades_btcusd"},
        }[venue]

    def check(self, now):
        if self.venue != "bitstamp" and now - self.beat > 5 * NS:
            raise ValueError("heartbeat_timeout")
        if self.last_book is None:
            if now - self.started > 10 * NS:
                raise ValueError("snapshot_timeout")
        elif now - self.last_book > 5 * NS:
            raise ValueError("book_timeout")
        if self.ping and now - self.ping[1] > 5 * NS:
            raise ValueError("pong_timeout")
        if self.pending and now - self.started > 10 * NS:
            raise ValueError("subscription_timeout")

    def _book(self, now, stamp, snapshot, crc=None):
        if not snapshot and self.last_book is None:
            raise ValueError("update_before_snapshot")
        if snapshot and self.last_book is not None and self.venue != "bitstamp":
            raise ValueError("unexpected_snapshot")
        if (
            self.last_exchange is not None
            and stamp is not None
            and stamp < self.last_exchange
        ):
            raise ValueError("book_time_regression")
        bids, asks = self.bids.top(crc is not None), self.asks.top(crc is not None)
        if Decimal(bids[0][0]) >= Decimal(asks[0][0]):
            raise ValueError("crossed_book")
        if crc is not None and checksum(asks, bids) != crc:
            raise ValueError("kraken_checksum_mismatch")
        self.last_book, self.last_exchange = now, stamp
        return dict(
            kind="book",
            exchange_ns=stamp,
            bids=bids,
            asks=asks,
            snapshot=snapshot,
            crc32=crc,
        )

    def _trade(self, tid, price, qty, side, stamp, seq=None):
        tid = _integer(tid)
        if side not in ("buy", "sell"):
            raise ValueError("invalid_trade_side")
        if self.trade_id is not None:
            if tid <= self.trade_id:
                raise ValueError("trade_id_regression")
            if self.venue != "bitstamp" and tid != self.trade_id + 1:
                raise ValueError("trade_id_gap")
        self.trade_id = tid
        return dict(
            kind="trade",
            exchange_ns=stamp,
            seq=seq,
            trade_id=str(tid),
            price=format(_number(price), "f"),
            qty=format(_number(qty), "f"),
            side=side,
        )

    def decode(self, raw, now):
        self.check(now)
        msg = json.loads(raw, parse_float=Decimal)
        if not isinstance(msg, dict):
            raise ValueError("invalid_frame")
        if self.venue == "coinbase":
            return self._coinbase(msg, now)
        if self.venue == "kraken":
            return self._kraken(msg, now)
        return self._bitstamp(msg, now)

    def _coinbase(self, msg, now):
        kind = msg["type"]
        if kind == "subscriptions":
            channels = {
                item["name"]
                for item in msg["channels"]
                if "BTC-USD" in item["product_ids"]
            }
            if (
                not {"matches", "heartbeat"} <= channels
                or not {"level2_batch", "level2_50"} & channels
            ):
                raise ValueError("subscription_rejected")
            self.pending.discard("subscriptions")
            return []
        if msg.get("product_id") != "BTC-USD":
            raise ValueError("unexpected_coinbase_product_or_error")
        if kind == "snapshot":
            self.bids.replace(msg["bids"])
            self.asks.replace(msg["asks"])
            stamp = _iso(msg["time"]) if msg.get("time") else None
            return [self._book(now, stamp, True)]
        if kind == "l2update":
            for side, p, q in msg["changes"]:
                {"buy": self.bids, "sell": self.asks}[side].apply(p, q)
            return [self._book(now, _iso(msg["time"]), False)]
        if kind == "last_match":
            if self.trade_id is not None:
                raise ValueError("unexpected_trade_snapshot")
            self.trade_id = _integer(msg["trade_id"])
            return []
        if kind == "match":
            aggressor = {"sell": "buy", "buy": "sell"}[msg["side"]]
            return [
                self._trade(
                    msg["trade_id"],
                    msg["price"],
                    msg["size"],
                    aggressor,
                    _iso(msg["time"]),
                    _integer(msg["sequence"]),
                )
            ]
        if kind == "heartbeat":
            # The product sequence covers other channels and is not contiguous
            # here. Allow one heartbeat for the corresponding match to arrive.
            if self.heartbeat_id is not None and (
                self.trade_id is None or self.heartbeat_id > self.trade_id
            ):
                raise ValueError("heartbeat_missing_match")
            self.heartbeat_id = _integer(msg["last_trade_id"])
            self.beat = now
            self.beat_count += 1
            return []
        raise ValueError("unexpected_coinbase_frame")

    def _kraken(self, msg, now):
        if msg.get("method") == "subscribe":
            if msg.get("success") is not True:
                raise ValueError("subscription_rejected")
            ack = msg["result"]
            channel = ack["channel"]
            if ack["symbol"] != "BTC/USD" or channel not in self.pending:
                raise ValueError("unexpected_subscription")
            if channel == "book" and (
                ack["depth"] != DEPTH or ack["snapshot"] is not True
            ):
                raise ValueError("unexpected_book_depth_or_mode")
            if channel == "trade" and ack["snapshot"] is not False:
                raise ValueError("unexpected_trade_mode")
            self.pending.remove(channel)
            return []
        if msg.get("method") == "pong":
            if self.ping is None or msg["req_id"] != self.ping[0]:
                raise ValueError("unmatched_pong")
            elapsed = now - self.ping[1]
            self.ping = None
            return [
                dict(
                    kind="clock",
                    exchange_ns=_iso(msg["time_out"]),
                    rtt_ns=elapsed,
                    resolution_ns=1000,
                    source="ws_pong",
                )
            ]
        channel = msg["channel"]
        if channel == "heartbeat":
            self.beat = now
            self.beat_count += 1
            return []
        if channel == "status":
            if msg["data"][0]["system"] != "online":
                raise ValueError("kraken_not_online")
            return []
        rows = msg["data"]
        if not rows or any(r["symbol"] != "BTC/USD" for r in rows):
            raise ValueError("unexpected_kraken_symbol")
        if channel == "trade" and msg["type"] == "update":
            return [
                self._trade(
                    r["trade_id"],
                    r["price"],
                    r["qty"],
                    r["side"],
                    _iso(r["timestamp"]),
                    _integer(r["trade_id"]),
                )
                for r in rows
            ]
        if channel != "book" or msg["type"] not in ("snapshot", "update"):
            raise ValueError("unexpected_kraken_frame")
        (row,) = rows
        initial = msg["type"] == "snapshot"
        for label, side in (("bids", self.bids), ("asks", self.asks)):
            changes = [(x["price"], x["qty"]) for x in row[label]]
            if initial:
                side.replace(changes)
            else:
                for price, qty in changes:
                    side.apply(price, qty)
        return [
            self._book(now, _iso(row["timestamp"]), initial, _integer(row["checksum"]))
        ]

    def _bitstamp(self, msg, now):
        channel, event = msg.get("channel"), msg["event"]
        if event == "bts:subscription_succeeded":
            self.pending.remove(channel)
            return []
        if event == "bts:request_reconnect":
            raise ValueError("bitstamp_reconnect_requested")
        if event == "bts:heartbeat":
            self.beat_count += 1
            return []
        data = msg["data"]
        stamp = _integer(data["microtimestamp"]) * 1000
        if stamp // NS != _integer(data["timestamp"]):
            raise ValueError("inconsistent_bitstamp_timestamp")
        if channel == "order_book_btcusd" and event == "data":
            self.bids.replace(data["bids"])
            self.asks.replace(data["asks"])
            return [self._book(now, stamp, True)]
        if channel == "live_trades_btcusd" and event == "trade":
            side = {"0": "buy", "1": "sell"}[str(data["type"])]
            return [
                self._trade(
                    data["id"], data["price_str"], data["amount_str"], side, stamp
                )
            ]
        raise ValueError("unexpected_bitstamp_frame")


class Sink:
    """Single-event-loop synchronous writer. Preserve wire order within batches."""

    def __init__(self, file):
        self.file = file
        self.last = 0
        self.serial = 0
        self.stats = {v: Counter() for v in ENDPOINTS}

    def write(self, venue, stamp, kind, exchange_ns=None, seq=None, **fields):
        mono, utc = stamp
        if mono < self.last:
            raise RuntimeError("receipt order violated")
        self.last = mono
        self.serial += 1
        event = dict(
            kind=kind,
            venue=venue,
            utc_ns=utc,
            mono_ns=mono,
            exchange_ns=exchange_ns,
            seq=seq,
            ordinal=self.serial,
            **fields,
        )
        try:
            self.file.write(
                (
                    json.dumps(event, separators=(",", ":"), allow_nan=False) + "\n"
                ).encode()
            )
        except OSError as err:
            raise RuntimeError("recording failed") from err
        self.stats[venue][kind] += 1


async def _coinbase_clock(sink):
    async with httpx.AsyncClient(
        timeout=4, headers={"Cache-Control": "no-cache"}
    ) as client:
        while True:
            sent, _ = receipt()
            try:
                resp = await client.get("https://api.exchange.coinbase.com/time")
                stamp = receipt()
                resp.raise_for_status()
                if int(resp.headers.get("Age", "0")) > 0:
                    raise ValueError("cached_clock")
                exchange = _iso(resp.json()["iso"])
                sink.write(
                    "coinbase",
                    stamp,
                    "clock",
                    exchange_ns=exchange,
                    rtt_ns=stamp[0] - sent,
                    resolution_ns=1_000_000,
                    source="rest_time",
                )
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                sink.stats["coinbase"]["clock_failures"] += 1
            await asyncio.sleep(30)


async def _read(ws, venue, feed, sink):
    for subscription in SUBSCRIBE[venue]:
        await ws.send(json.dumps(subscription))
    ping_at, request_id = feed.started, 0
    while True:
        now = time.monotonic_ns()
        feed.check(now)
        if venue == "kraken" and now >= ping_at:
            request_id += 1
            feed.ping = (request_id, now)
            await ws.send(json.dumps(dict(method="ping", req_id=request_id)))
            ping_at = now + 30 * NS
        try:
            async with asyncio.timeout(1):
                raw = await ws.recv()
        except TimeoutError:
            continue
        stamp = receipt()
        # No await through validation and emission. One receive time for all
        # trades from a multi-trade frame. No reconstructed exchange clocks.
        events = feed.decode(raw, stamp[0])
        for event in events:
            sink.write(venue, stamp, **event)


async def _venue(venue, sink):
    retry = 1
    while True:
        ws = feed = None
        try:
            ws = await connect(
                ENDPOINTS[venue],
                max_size=8 * 1024 * 1024,
                max_queue=8,
                open_timeout=6,
                close_timeout=1,
                ping_interval=10,
                ping_timeout=5,
            )
            stamp = receipt()
            feed = Feed(venue, stamp[0])
            sink.write(
                venue,
                stamp,
                "connected",
                pair="BTC/USD",
                session=sink.stats[venue]["connected"] + 1,
            )
            await _read(ws, venue, feed, sink)
        except (
            OSError,
            WebSocketException,
            ValueError,
            TypeError,
            KeyError,
            ArithmeticError,
            IndexError,
            RecursionError,
        ) as err:
            reason = type(err).__name__
            if isinstance(err, (ValueError, KeyError)):
                reason += ": " + str(err)[:100]
            sink.write(venue, receipt(), "gap", reason=reason)
            if feed and feed.last_book and feed.last_book - feed.started > 30 * NS:
                retry = 1
        finally:
            if feed:
                sink.stats[venue]["heartbeats"] += feed.beat_count
            if ws is not None:
                await ws.close()
        await asyncio.sleep(retry)
        retry = min(30, 2 * retry)


async def _capture(sink, seconds):
    reason = "interrupted"
    try:
        async with asyncio.TaskGroup() as workers:
            tasks = [workers.create_task(_venue(v, sink)) for v in ENDPOINTS]
            tasks.append(workers.create_task(_coinbase_clock(sink)))
            await asyncio.sleep(seconds)
            for task in tasks:
                task.cancel()
        reason = "duration"
    finally:
        for venue in ENDPOINTS:
            sink.write(
                venue, receipt(), "end", reason=reason, counts=dict(sink.stats[venue])
            )


def record(name, seconds, directory=Path("data/raw/v2")):
    """Exclusive creation, private file mode, no background tasks after return."""
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", name):
        raise ValueError("Expected a simple recording name")
    if type(seconds) is not int or not 1 <= seconds <= 86_400:
        raise ValueError("Expected an integer duration between 1 and 86400 seconds")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = directory / (name + ".jsonl.gz")
    with (
        open(path, "xb", opener=lambda file, flags: os.open(file, flags, 0o600)) as raw,
        gzip.GzipFile(filename="", fileobj=raw, mode="wb", compresslevel=1) as zipped,
    ):
        sink = Sink(zipped)
        asyncio.run(_capture(sink, seconds))
    return sink.stats


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--name", required=True)
    cli.add_argument("--seconds", type=int, required=True)
    args = cli.parse_args()
    stats = record(args.name, args.seconds)
    print(json.dumps(stats))
    if any(not item["book"] for item in stats.values()):
        raise SystemExit("Missing verified book observations")
