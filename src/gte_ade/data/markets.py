"""Read-only historical market records and a public trade stream."""

import json
from collections.abc import AsyncIterator, Callable, Iterator
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import httpx
import pandas as pd
from websockets.asyncio.client import connect

from .events import Event, lagged, utc


def massive_trades(
    client: httpx.Client,
    ticker: str,
    start: datetime,
    end: datetime,
    *,
    api_key: str,
    lag: timedelta = timedelta(),
) -> Iterator[Event]:
    """Equity symbol or O:-prefixed option contract, [start, end) in SIP time."""
    first, stop = utc(start), utc(end)
    if not api_key or first >= stop:
        raise ValueError("provide a key and a nonempty interval")
    url = f"https://api.massive.com/v3/trades/{quote(ticker, safe=':')}"
    params = {
        "timestamp.gte": first.value,
        "timestamp.lt": stop.value,
        "sort": "timestamp",
        "order": "asc",
        "limit": 50000,
    }
    seen = set()
    while url:
        target = httpx.URL(url)
        if (
            target.scheme != "https"
            or target.host != "api.massive.com"
            or target.port not in (None, 443)
        ):
            raise ValueError("untrusted pagination origin")
        if url in seen:
            raise ValueError("repeated Massive cursor")
        seen.add(url)
        response = client.get(
            url,
            params=params,
            headers={"Authorization": f"Bearer {api_key}"},
            follow_redirects=False,
        )
        response.raise_for_status()
        page = response.json()
        for row in page["results"]:
            sip = pd.Timestamp(row["sip_timestamp"], unit="ns", tz="UTC")
            participant = pd.Timestamp(
                row.get("participant_timestamp") or row["sip_timestamp"],
                unit="ns",
                tz="UTC",
            )
            yield Event(
                "massive",
                ticker,
                participant,
                lagged(max(sip, participant), lag),
                {
                    "price": row["price"],
                    "size": row["size"],
                    "id": row.get("id"),
                    "exchange": row.get("exchange"),
                    "conditions": row.get("conditions", []),
                },
            )
        url = page.get("next_url")
        params = None


def databento_trades(
    historical,
    dataset: str,
    symbol: str,
    start: datetime,
    end: datetime,
    *,
    lag: timedelta = timedelta(),
) -> Iterator[Event]:
    """Pass an explicitly initialized databento.Historical client."""
    first, stop = utc(start), utc(end)
    if first >= stop:
        raise ValueError("empty interval")
    store = historical.timeseries.get_range(
        dataset=dataset, schema="trades", symbols=[symbol], start=first, end=stop
    )
    for row in store.to_df().itertuples():
        observed = utc(row.ts_event)
        yield Event(
            f"databento/{dataset}",
            row.symbol,
            observed,
            lagged(max(observed, utc(row.Index)), lag),
            {
                "price": row.price,
                "size": row.size,
                "instrument_id": row.instrument_id,
                "sequence": row.sequence,
            },
        )


def ib_bars(
    contract,
    end: datetime,
    *,
    duration: str = "1 D",
    client_id: int = 71,
    port: int = 7497,
    lag: timedelta = timedelta(),
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    factory=None,
) -> list[Event]:
    """Completed one-minute trade bars via a local paper TWS or paper Gateway."""
    stop = utc(end)
    if client_id <= 0 or port not in (7497, 4002):
        raise ValueError("use a dedicated positive client ID and a paper port")
    if factory is None:
        from ib_async import IB

        factory = IB
    ib = factory()
    ib.RaiseRequestErrors = True
    try:
        ib.connect("127.0.0.1", port, clientId=client_id, readonly=True, fetchFields=0)
        bars = ib.reqHistoricalData(
            contract,
            endDateTime=stop.to_pydatetime(),
            durationStr=duration,
            barSizeSetting="1 min",
            whatToShow="TRADES",
            useRTH=True,
            formatDate=2,
            keepUpToDate=False,
        )
        completed_through = min(stop, utc(clock()))
        if not bars:
            raise ValueError("no IB historical bars received")
        asset = (
            f"STK/{contract.symbol}/{contract.currency}"
            if getattr(contract, "secType", "") == "STK"
            else contract.localSymbol
        )
        if not asset:
            raise ValueError("qualify non-stock contracts with a localSymbol")
        events = []
        for bar in bars:
            opened = utc(bar.date)
            closed = opened + timedelta(minutes=1)
            if closed <= completed_through:
                events.append(
                    Event(
                        "ib",
                        asset,
                        opened,
                        lagged(closed, lag),
                        {
                            k: getattr(bar, k)
                            for k in ("open", "high", "low", "close", "volume")
                        },
                    )
                )
        return events
    finally:
        ib.disconnect()


async def coinbase_trades(
    *,
    connector=connect,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> AsyncIterator[Event]:
    """One public BTC-USD subscription. Fail on trade ID gaps or disconnect."""
    product = "BTC-USD"
    async with connector("wss://ws-feed.exchange.coinbase.com") as socket:
        await socket.send(
            json.dumps(
                {
                    "type": "subscribe",
                    "product_ids": [product],
                    "channels": ["matches", "heartbeat"],
                }
            )
        )
        previous = None
        async for frame in socket:
            received = utc(clock())
            msg = json.loads(frame)
            if msg["type"] == "error":
                raise RuntimeError(msg["message"])
            if (
                msg["type"] not in ("match", "last_match")
                or msg["product_id"] != product
            ):
                continue
            trade_id = int(msg["trade_id"])
            if previous is not None and trade_id != previous + 1:
                raise RuntimeError(
                    f"nonconsecutive Coinbase trades {previous}, {trade_id}"
                )
            previous = trade_id
            # The initial last_match is a snapshot, possibly stale.
            if msg["type"] == "match":
                observed = utc(msg["time"])
                yield Event(
                    "coinbase",
                    product,
                    observed,
                    max(observed, received),
                    {
                        "price": float(msg["price"]),
                        "size": float(msg["size"]),
                        "maker_side": msg["side"],
                        "trade_id": trade_id,
                    },
                )
    raise ConnectionError("Coinbase stream closed")
