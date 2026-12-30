# Read-only data feeds

Each `gte_ade.data.Event` carries a source, asset, UTC observation time,
UTC availability time and source-specific fields. Pass aware timestamps.
Use an inclusive decision cutoff on `available_at`. Historical availability
is an estimate unless receipt times were archived. Increase `lag` for
redistribution, delayed subscriptions, outages and processing. Archive
the original responses and local receipt times for reproducible replays.
For live capture, floor availability at receipt time before applying a
decision rule. Do not use a future revision to replace an earlier input.

| Feed | Observation | Earliest modeled availability |
|---|---|---|
| [SEC company facts](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) | Accounting period end | 05:00 UTC the day after filing, allowing for US Eastern standard time |
| [FRED observations](https://fred.stlouisfed.org/docs/api/fred/series_observations.html) | Economic period date | 06:00 UTC the day after each vintage date, allowing for US Central standard time |
| [GDELT 2.0](https://data.gdeltproject.org/documentation/GDELT-Event_Codebook-V2.0.pdf) | Event day | Latest of batch time, DATEADDED and event day, plus 15 minutes by default |
| [Databento trades](https://databento.com/docs/schemas/trades) | Venue timestamp | Later of capture receipt and venue time |
| [Massive stocks](https://massive.com/docs/rest/stocks/trades-quotes/trades) and [options](https://massive.com/docs/rest/options/trades-quotes/trades) | Participant timestamp if supplied, else SIP | Later of SIP and participant time |
| [Interactive Brokers](https://www.interactivebrokers.com/campus/trading-lessons/python-receiving-market-data/) | One-minute bar open | Bar close |
| [Coinbase Exchange](https://docs.cdp.coinbase.com/exchange/websocket-feed/channels) | Exchange match time | Later of local receipt and exchange time |

Date-only release boundaries are explicit research assumptions. SEC
company facts can include amendments or several facts for one period. Keep
the accession and select the intended duration and filing form before
aggregation. SEC duration assets include the period start. Same-date
ties follow input order. Resolve ambiguous filings before using them.
FRED queries use output type 1 over the full available real-time history
through the requested date. An explicit "." becomes a missing value.
Coverage depends on archival history. Restrict the vintage horizon to
the study window. Calendar dates alone cannot establish intraday receipt.
Historical tapes and reconstructed bars can reflect later corrections.
Apply a separate treatment for corrections, sale conditions and corporate
actions before using trade prints as executable prices.

## Public and macro records

Run from an installed checkout or set `PYTHONPATH=src`. Use a dedicated
HTTP client with finite timeouts and no redirects. Pace requests within
each provider's limits. SEC requires an identifying organization and
contact email. Disable URL logging because FRED uses query authentication.

```python
import os
from datetime import UTC, date, datetime, timedelta
import httpx
from gte_ade.data import as_of, latest, gdelt_events, sec_facts, fred_vintages

batch = datetime(2025, 1, 1, tzinfo=UTC)
cutoff = batch + timedelta(minutes=30)
with httpx.Client(timeout=30) as client:
    stories = as_of(gdelt_events(client, batch), cutoff)
    filings = sec_facts(client, 320193, "Assets", "USD",
                        user_agent=os.environ["SEC_USER_AGENT"])
    releases = fred_vintages(client, "UNRATE", date(2024, 1, 1), batch.date(),
                             through=batch.date(), api_key=os.environ["FRED_API_KEY"])
    current = latest(filings + releases, cutoff)
    history = {e.observed_at: e.fields["value"] for e in as_of(releases, cutoff)}
```

`as_of` keeps all visible events in release order. The comprehension
above retains the last visible revision per observation for one series.
`latest` returns one observation per (source, asset), preferring the most
recent period and then its latest visible revision. Use `as_of` for
counts and windows over multiple news events or trades.

## Historical market data

These requests may require paid entitlements. Run only with authorization
and an approved cost limit. Supply keys explicitly from a secure runtime.
Keep query windows small because Databento materializes a DataFrame.
Use the SDK's [range request](https://databento.com/docs/api-historical/timeseries/timeseries-get-range)
with a dataset that carries trade records. Massive accepts a single equity
or option contract per call and follows same-origin cursors.

```python
import databento
from gte_ade.data import databento_trades, massive_trades

start = datetime(2025, 1, 2, 15, tzinfo=UTC)
end = start + timedelta(minutes=1)
sdk = databento.Historical(os.environ["DATABENTO_API_KEY"])
ticks = list(databento_trades(sdk, "XNAS.ITCH", "AAPL", start, end))
with httpx.Client(timeout=30) as client:
    for symbol in ["AAPL", "O:AAPL250117C00200000"]:
        prints = list(massive_trades(client, symbol, start, end,
                                     api_key=os.environ["MASSIVE_API_KEY"]))
```

For local paper TWS (7497) or paper Gateway (4002), verify the paper
session and enable read-only API mode in the application. Port numbers
are configurable and cannot attest to the session type. The optional
[ib_async SDK](https://ib-api-reloaded.github.io/ib_async/api.html)
must support `fetchFields`. The adapter uses a positive client ID, skips
optional startup fetches, requests regular-session historical trade
bars and disconnects in a finally block.

```python
from ib_async import Stock
from gte_ade.data import ib_bars

bars = ib_bars(Stock("AAPL", "SMART", "USD"), end, duration="1 D", port=7497)
```

## Public BTC-USD stream

```python
import asyncio
from contextlib import aclosing
from gte_ade.data import coinbase_trades

async def sample():
    async with asyncio.timeout(30), aclosing(coinbase_trades()) as feed:
        for _ in range(5):
            print(await anext(feed))

asyncio.run(sample())
```

The initial snapshot seeds the trade ID. A gap, error or disconnect
ends the subscription. Record the discontinuity and reconcile against
an archive before combining sessions. The stream does not backfill.

## Verification

`.venv/bin/pytest -q tests/test_data_feeds.py` uses HTTP fixtures, mock
SDKs and a mock socket. A separate public smoke check parsed 1,567 rows
from the [2025-01-01 00:00 UTC GDELT export](https://data.gdeltproject.org/gdeltv2/20250101000000.export.CSV.zip)
and received a BTC-USD match from Coinbase. SEC, FRED, Databento, Massive
and IB were exercised with test doubles only. These checks establish
adapter behavior on the tested inputs. Provider entitlements, complete
historical coverage and true publication latency require separate evidence.

## Historical coverage limits

The SEC and FRED adapters skip rows with a period end after filing or
an observation date after the vintage date, respectively. This excludes
forward projections and future-dated filing errors from realized history.
IB includes bars closed by both the requested end and local response
time. Synchronize the host clock and supply additional lag for delayed
subscriptions. Stock identifiers use STK/symbol/currency across contract
qualification. Other instruments require a local symbol.
