"""Concurrent, read-only BTC/USD depth observations for paper research.

Coinbase level 2 and Bitstamp group=1 return price-aggregated depth. Their
book time and microtimestamp respectively date the snapshots. Bitfinex v1
group=1 supplies last-change times on levels, not a capture clock. Report
the oldest retained level time as a conservative bound at second resolution.
Bitfinex v2 has no book timestamp. Never substitute HTTP Date or a local clock.

The three public REST requests overlap but do not form an atomic observation.
Caching, clock offsets and in-flight changes can all create false spreads.
Callers must check age, inter-venue skew and available size at decision time.
Prices are USD/BTC, quantities BTC. The SHA-256 covers the exact HTTP body
after content decoding and before JSON parsing. No raw data is persisted.

https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-book
https://www.bitstamp.net/api/#tag/Order-book/operation/GetOrderBook
https://docs.bitfinex.com/v1/reference/rest-public-orderbook
"""

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import httpx
import pandas as pd

from .live_data import CLOCK_SKEW, MAX_AGE, _now, _utc
from .validation_data import _digest

DEPTH = 50
URLS = {
    "coinbase": "https://api.exchange.coinbase.com/products/BTC-USD/book?level=2",
    "bitstamp": "https://www.bitstamp.net/api/v2/order_book/btcusd/?group=1",
    "bitfinex": (
        f"https://api.bitfinex.com/v1/book/btcusd?limit_bids={DEPTH}&limit_asks={DEPTH}&group=1"
    ),
}
_NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?(?:[Ee][+-]?[0-9]+)?")
_ISO = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?(?:Z|[+-][0-9]{2}:[0-9]{2})"
)


def _quantity(value):
    # No binary float conversion or rounding to a local tick size.
    literal = str(value)
    if len(literal) > 64 or not _NUMBER.fullmatch(literal):
        raise ValueError("invalid decimal")
    number = Decimal(literal)
    if not (number > 0 and -30 <= number.adjusted() <= 30):
        raise ValueError("invalid price or size")
    return number


def _unix(value, unit):
    scaled = _quantity(value) * unit
    if scaled != int(scaled):
        raise ValueError("invalid timestamp precision")
    return pd.Timestamp(int(scaled), unit="ns", tz="UTC")


def _unique_object(items):
    obj = dict(items)
    if len(items) != len(obj):
        raise ValueError("duplicate JSON field")
    return obj


def _side(venue, side, rows, stamps):
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"empty or invalid {side}")
    levels = []
    previous = None
    for row in rows:
        if venue == "bitfinex":
            price, size = row["price"], row["amount"]
            stamp = _unix(row["timestamp"], 1_000_000_000)
            if len(levels) < DEPTH:
                stamps.append(stamp)
        elif not isinstance(row, list):
            raise ValueError("invalid level")
        elif venue == "coinbase":
            price, size, count = row
            if type(count) is not int or count < 1:
                raise ValueError("invalid order count")
        else:
            price, size = row
        price, size = _quantity(price), _quantity(size)
        if previous is not None and (
            price >= previous if side == "bids" else price <= previous
        ):
            raise ValueError(f"duplicate or unordered {side}")
        previous = price
        if len(levels) < DEPTH:
            levels.append([format(price, "f"), format(size, "f")])
    return levels


def _decode(venue, body, requested, received):
    if not requested <= received <= requested + MAX_AGE:
        raise ValueError("invalid round trip")
    payload = json.loads(body, parse_float=Decimal, object_pairs_hook=_unique_object)
    if not isinstance(payload, dict):
        raise ValueError("expected a book object")
    stamps = []
    if venue == "coinbase":
        if payload.get("auction_mode") is not False:
            raise ValueError("auction or unknown trading mode")
        if not _ISO.fullmatch(payload["time"]):
            raise ValueError("invalid book time")
        stamps.append(_utc(payload["time"]))
    elif venue == "bitstamp":
        micros = payload["microtimestamp"]
        if not str(micros).isdecimal():
            raise ValueError("invalid microtimestamp")
        stamp = _unix(micros, 1_000)
        if "timestamp" in payload and _unix(
            payload["timestamp"], 1_000_000_000
        ) != stamp.floor("s"):
            raise ValueError("inconsistent timestamps")
        stamps.append(stamp)
    bids = _side(venue, "bids", payload["bids"], stamps)
    asks = _side(venue, "asks", payload["asks"], stamps)
    if Decimal(bids[0][0]) >= Decimal(asks[0][0]):
        raise ValueError("locked or crossed book")
    if max(stamps) > received + CLOCK_SKEW:
        raise ValueError("future book time")
    if min(stamps) < received - MAX_AGE:
        raise ValueError("stale book at receipt")
    return {
        "venue": venue,
        "pair": "BTC/USD",
        "bids": bids,
        "asks": asks,
        "exchange_time": min(stamps).isoformat(),
        "requested_at": requested.isoformat(),
        "received_at": received.isoformat(),
        "sha256": _digest(body),
    }


def _fetch(client, venue):
    try:
        body = bytearray()
        deadline = time.monotonic() + 3
        requested = _now()
        with client.stream("GET", URLS[venue]) as response:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                if time.monotonic() > deadline or len(body) + len(chunk) > 8_388_608:
                    raise ValueError("book response exceeded time or size limit")
                body.extend(chunk)
            received = _now()
        return _decode(venue, body, requested, received)
    except (
        httpx.HTTPError,
        ValueError,
        TypeError,
        KeyError,
        ArithmeticError,
        RecursionError,
    ) as exc:
        return {"venue": venue, "error": f"{type(exc).__name__}: {exc}"}


def snapshot() -> dict:
    """One concurrent GET per venue. Failed or stale books return venue/error.

    Retain at most 50 levels per side. Reject quotes over five seconds old
    on receipt, more than one second in the future, or with unreliable clocks.
    No retries, fallback sources, account credentials or trading endpoints.
    """
    with (
        httpx.Client(timeout=2.0, headers={"Cache-Control": "no-cache"}) as client,
        ThreadPoolExecutor(max_workers=len(URLS)) as pool,
    ):
        pending = {venue: pool.submit(_fetch, client, venue) for venue in URLS}
        return {venue: job.result() for venue, job in pending.items()}
