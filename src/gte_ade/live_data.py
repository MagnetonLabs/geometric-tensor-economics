"""Public BTC/USD candles and book snapshots for prospective paper observations.

Book specifications
https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-book
https://www.bitstamp.net/api/#tag/Order-book/operation/GetOrderBook
https://docs.bitfinex.com/v1/reference/rest-public-orderbook
"""

import math

import httpx
import pandas as pd

from .validation_data import _assemble, _digest, _download

BOOKS = {
    "coinbase": "https://api.exchange.coinbase.com/products/BTC-USD/book?level=1",
    "bitstamp": "https://www.bitstamp.net/api/v2/order_book/btcusd/?group=1",
    "bitfinex": "https://api.bitfinex.com/v1/book/btcusd?limit_bids=1&limit_asks=1&group=1",
}
MAX_AGE = pd.Timedelta(seconds=5)
CLOCK_SKEW = pd.Timedelta(seconds=1)


def _now():
    return pd.Timestamp.now(tz="UTC")


def _utc(value):
    stamp = pd.Timestamp(value)
    if pd.isna(stamp) or stamp.tzinfo is None:
        raise ValueError("A timezone-aware timestamp is required")
    return stamp.tz_convert("UTC")


def latest_bars(asof: pd.Timestamp) -> pd.DataFrame:
    """Get the 96 completed UTC hours preceding asof, retaining missing hours.

    asof bounds the candle timestamps only. The actual time of availability
    is at or after receipt. Historical REST responses can include revisions.
    Use once per hour, and inspect frame.attrs["receipts"] for retrieval times.
    """
    asof = _utc(asof)
    if asof > _now():
        raise ValueError("asof is in the future")
    stop = asof.floor("h")
    start = stop - pd.Timedelta(hours=96)
    receipts = {}
    with httpx.Client(timeout=15, headers={"Cache-Control": "no-cache"}) as client:

        def receive(venue, name, url):
            requested = _now()
            payload = _download(client, url)
            receipts[venue] = {
                "url": url,
                "requested_at": requested.isoformat(),
                "received_at": _now().isoformat(),
                "sha256": _digest(payload),
            }
            return payload

        frame = _assemble(start, stop, receive, verbose=False)
    frame.attrs["receipts"] = receipts
    return frame


def _best(rows, *, bid):
    levels = []
    for price, size, *_ in rows:
        p, q = float(price), float(size)
        if not (0 < p < math.inf and 0 < q < math.inf):
            raise ValueError("Invalid price or size")
        levels.append((p, q))
    return max(levels) if bid else min(levels)


def _decode(venue, payload):
    if venue == "bitfinex":
        # The v1 book reports last-change times. v2 lacks a book timestamp.
        (buy,), (sell,) = payload["bids"], payload["asks"]
        bids = [(buy["price"], buy["amount"])]
        asks = [(sell["price"], sell["amount"])]
        times = [
            pd.Timestamp(float(r["timestamp"]), unit="s", tz="UTC")
            for r in (buy, sell)
            if r.get("timestamp") is not None
        ]
        # Require a coherent snapshot of both sides before marking it fresh.
        stamp = times[0] if len(times) == 2 and times[0] == times[1] else None
    else:
        bids, asks = payload["bids"], payload["asks"]
        if venue == "coinbase":
            if payload.get("auction_mode"):
                raise ValueError("Indicative auction quotes are unsupported")
            stamp = _utc(payload["time"]) if payload.get("time") else None
        elif payload.get("microtimestamp") is not None:
            stamp = pd.Timestamp(int(payload["microtimestamp"]), unit="us", tz="UTC")
        elif payload.get("timestamp") is not None:
            stamp = pd.Timestamp(int(payload["timestamp"]), unit="s", tz="UTC")
        else:
            stamp = None
    bid, bid_size = _best(bids, bid=True)
    ask, ask_size = _best(asks, bid=False)
    if bid >= ask:
        raise ValueError("Locked or crossed market")
    return bid, ask, bid_size, ask_size, stamp


def top_of_book(venue: str) -> dict:
    """Read a single aggregated book. No retries or order submission.

    Prices are USD per BTC and sizes are BTC. A round trip over five seconds,
    an exchange quote over five seconds old, clock skew exceeding one second
    into the future, or an absent exchange timestamp fails the freshness test.
    Recheck age at use if the quote is retained beyond receipt.
    """
    if venue not in BOOKS:
        raise ValueError(f"Unsupported BTC/USD venue: {venue}")
    with httpx.Client(timeout=8, headers={"Cache-Control": "no-cache"}) as client:
        requested = _now()
        response = client.get(BOOKS[venue])
        received = _now()
        response.raise_for_status()
    try:
        bid, ask, bid_size, ask_size, stamp = _decode(venue, response.json())
    except (ValueError, TypeError, KeyError, OverflowError) as exc:
        raise ValueError(f"Invalid {venue} book: {exc}") from exc
    reason = None
    if received < requested or received - requested > MAX_AGE:
        reason = "invalid_round_trip"
    elif stamp is None or pd.isna(stamp):
        reason = "missing_exchange_time"
    elif stamp > received + CLOCK_SKEW:
        reason = "future_exchange_time"
    elif received - stamp > MAX_AGE:
        reason = "old_quote"
    return {
        "bid": bid,
        "ask": ask,
        "bid_size": bid_size,
        "ask_size": ask_size,
        "exchange_time": None if pd.isna(stamp) else stamp.isoformat(),
        "requested_at": requested.isoformat(),
        "received_at": received.isoformat(),
        "stale": reason is not None,
        "stale_reason": reason,
    }
