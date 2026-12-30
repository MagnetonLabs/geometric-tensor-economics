# Information source registry

Which records could have changed a decision at the time? A fund's later estimate of yesterday's flow, a revised candle and a newly received match describe different clocks. Start with the [machine-readable inventory](../config/information-sources.json) and keep the original timestamp alongside the first usable receipt.

## Find a source

From a source checkout, run the following offline commands.

~~~sh
uv run --locked python -m gte_ade.data.registry --check
uv run --locked python -m gte_ade.data.registry --lineage coinbase.btcusd.trade
uv run --locked python -m gte_ade.data.registry --kind book --status observed --venue kraken --json
uv run --locked python -m gte_ade.data.registry --status proposed
uv run --locked python -m pytest -q tests/test_source_registry.py
~~~

The JSON option returns objects keyed by feed ID. Filters use exact equality and combine with logical AND. With no filters the result includes uncollected leads. Outside the checkout, pass the path to the inventory explicitly with `--registry PATH` or `load_registry(path)`. The `--check` option also needs a checkout containing the referenced source files. It parses the adapter entry points and checks evidence paths without calling any provider. It does not authenticate data, prove access, run tests, open private recordings or guarantee future coverage.

~~~python
from gte_ade.data.registry import discover, load_registry

paths = load_registry()
books = discover(paths, kind="book", instrument="BTC/USD", status="observed")
same_family = discover(paths, lineage=paths["v2.coinbase.trade"]["lineage"])
~~~

## Evidence on 30 December 2026

A row identifies a collection path and scope. The 52 entries include 41 implemented paths. They classify the evidence available at the time of this audit.

| Status | Paths | Evidence |
|---|---:|---|
| archived | 7 | Three pilot and three follow-up hourly inputs, plus a historical industry panel. Digest and aggregate records support replay with the exact private archives. |
| observed | 28 | At least one live or historical public response documented for the path. An empty status summary still counts as a response. |
| tested | 6 | Offline fixtures for SEC, FRED, two Massive instruments, Databento and IB. No assertion of live access. |
| proposed | 11 | Discovery leads. No implemented path in that scope, no verified access and no test data. |

The [Coinbase overlap control](receipt-overlap.md) recorded 2,739 interior IDs on both the REST and WebSocket paths. The two collectors share the same trade lineage. Treat the two deliveries as a consistency check and attribute volume to each original print once. That recording was separate from the price-discovery sample.

The [historical audit](defects.md), [industry panel](../benchmarks/industries/README.md), [adapter checks](feeds.md), [stream check](v2-stream.md), [replay checks](v2-replay.md) and [notice experiment](v2-news.md) document separate sources of evidence. A responsive endpoint can still deliver stale, incomplete or repeated records.

### Additional public checks

Between 05:39:22 and 05:39:55 UTC we requested the latest 96 completed hourly bars once, polled one best quote from each venue, collected one concurrent depth snapshot, then listened to the three public trade feeds for 30 seconds. Each socket acknowledged its subscription and reached the local deadline. We kept only these counts. These requests were separate from the scored recordings.

| BTC/USD venue | Complete closes / volumes | Top quote passed local freshness rule | Retained bids / asks | Accepted trades | Stream error markers |
|---|---:|---|---:|---:|---:|
| Coinbase | 96 / 96 | Yes | 50 / 50 | 346 | 0 |
| Bitstamp | 96 / 96 | Yes | 50 / 50 | 5 | 0 |
| Bitfinex | 96 / 96 | Yes | 50 / 50 | 8 | 0 |

This checks adapter behavior over a short interval. Message counts depend on both market activity and feed design. Zero warnings cannot establish that all trades arrived. No price, fee, fill probability or trading return can be inferred from the counts. Repeating the check observes a different market.

To repeat the optional public check without writing a recording, run this snippet from the repository root. It uses the same per-venue stream reader as the bounded [collector](../src/gte_ade/trade_stream.py).

~~~sh
uv run --locked python - <<'PY'
import asyncio
from collections import Counter
from datetime import UTC, datetime
from gte_ade import books, live_data, trade_stream
def now():
    return datetime.now(UTC)
print(now(),flush=True)
panel=live_data.latest_bars(now())
print('bars',panel.count().to_dict(),flush=True)
for v in live_data.BOOKS:
    b=live_data.top_of_book(v)
    print(v,'top',b['stale'],b['stale_reason'],flush=True)
for v,b in books.snapshot().items():
    print(v,'depth',len(b.get('asks',[])),len(b.get('bids',[])),b.get('error'),flush=True)
print(now(),flush=True)
async def run():
    c=Counter()
    end=asyncio.get_running_loop().time()+30
    def emit(row):
        c[(row['venue'],row['kind'],row.get('reason'))]+=1
    await asyncio.gather(*(trade_stream._stream(v,end,emit) for v in trade_stream.FEEDS))
    print(c)
asyncio.run(run())
print(now())
PY
~~~

## What the fields mean

- `venue` identifies the source endpoint or organization. `instrument` and `kind` describe the data. A broker or aggregator can expose multiple economic origins.
- `origin` classifies a first-party venue or publisher record as primary, redistributed records as distributor, and rolled, coded or constructed series as derived. A first-party price-level book already aggregates individual orders. A trade, the book update it caused and a candle containing it may all reflect the same event.
- `lineage` is a conservative grouping for potential overlap. `identity` describes the comparison key and any reconciliation still needed. Within each group retain the original timestamps and versions. Deduplicate exact copies before counting novel events. Isolate conflicts for the same version. Never delete independent trades merely because their prices and times match.
- `channel` identifies the transport or dataset. `adapter` points to a module and its callable or class. Paths default to the `src/gte_ade` package. Entries beginning with `src/gte_ade/` or `experiments/` are relative to the repository root. Absolute paths, traversal and indirect files are rejected by the offline check. `evidence` points to a local result, test or documented observation. `reference` links to a public specification or a prospective provider. Provider documentation describes interfaces. The local adapter determines what was collected.
- `availability` records receipt rules or historical assumptions. `coverage`, `checks` and `limitations` record scope and failure modes. A registry status measures the strength of evidence that a path has been exercised. Compute reliability from the actual session, with counts of eligible seconds, gaps and age distributions.
- `access` describes the mechanism, such as a public endpoint or a required key. It conveys no account authorization. `cost_usd` is null and `cost_basis` is unknown throughout this inventory. No all-in acquisition quote was verified. Unknown acquisition cost cannot be set to zero or inferred from trading commissions. For a verified quote supply a nonnegative USD amount, the billing unit and effective date in the basis, and the source of the quote within `cost_basis`. Keep raw material private. `restrictions` describes handling constraints and checks before reuse.

## Dependence and what remains missing

The [Coinbase channels](https://docs.cdp.coinbase.com/exchange/websocket-feed/channels) illustrate the main problem. A BTC/USD trade can reach the generic socket, the [flow capture](books.md) and the [V2 recorder](v2-stream.md). Its ID can identify a duplicate across those streams after normalization. The associated hourly close and volume share exposure to the same trades. Bar records have no constituent IDs, so the engine must keep the overlap visible and compare representations on the same clock. Across vendors, a security identifier, event attributes, trading calendar, corrections and venue mapping are prerequisites for matching. Different lineage labels do not imply statistically independent signals.

The [Kraken book](https://docs.kraken.com/exchange/api-reference/spot-websocket-v2/book) supplies a checksum. Coinbase batches and [Bitstamp snapshots](https://www.bitstamp.net/websocket/v2/) impose different limits on observing intervening changes. Preserve separate receipt and event clocks, and compare freshness and missingness by venue. Bitstamp lacks a verified clock probe here. [Bitfinex REST levels](https://docs.bitfinex.com/v1/reference/rest-public-orderbook) use level-change times, so approximating their age as network delay would be unsound.

Two [Kraken status](https://status.kraken.com/api) endpoints can expose the same update. In the notice check, seven versions appeared on both local paths. Count each version once. A shared publication is insufficient to infer that market participants saw the story. [GDELT coded rows](https://data.gdeltproject.org/documentation/GDELT-Event_Codebook-V2.0.pdf) lack the original versioned article in this adapter. They cannot replace evidence of who received what and when.

| Candidate question | Information gap and prospective check |
|---|---|
| Did the observed pressure arrive before the move? | Validate the host clock independently. Measure receipt age, packet gaps and missing periods. Resolve the distinction between reported trade direction and a book change. Record fee terms, queue priority and actual transport assumptions separately from forecast inputs. |
| Did a different market lead? | [Bitcoin futures](https://www.cmegroup.com/markets/cryptocurrencies/bitcoin/bitcoin.html) could broaden coverage. Match expiry, trading hours, carry and receipt times before testing their contribution to spot forecasts. |
| What was new in an earnings event? | Link [filings](https://www.sec.gov/edgar/sec-api-documentation) and [issuer materials](https://investor.coinbase.com/financials/quarterly-results/default.aspx) by version. Capture accepted, disseminated and first-seen times. Retain genuine call transcripts when available and match changes already disclosed. |
| What did markets expect before a release? | Align the [release calendar](https://www.bls.gov/schedule/news_release/cpi.htm), original vintage, later revisions and a separately frozen expectation for that exact variable. [FRED vintages](https://fred.stlouisfed.org/docs/api/fred/series_observations.html) by themselves cannot supply those expectations. |
| Did risk prices or flows change? | Obtain synchronized [option quotes](https://massive.com/docs/rest/options/trades-quotes/quotes) and underlying prices. Reconcile [credit prints](https://www.finra.org/filing-reporting/trace) by issuer. Treat [fund flow estimates](https://www.ici.org/research/stats/flows), [positions](https://www.cftc.gov/MarketReports/CommitmentsofTraders/index.htm) and [manufacturing releases](https://www.census.gov/manufacturing/m3/) at their observed publication horizons. None identifies individual intraday institutions or a firm's complete supply chain. |

Measure contribution only after recording availability, checking conflicts, and fixing the common prediction clock. Compare a fixed baseline with and without a source on the intersection of eligible observations. Also report coverage lost by requiring that source, and evaluate an explicit fallback on the full deployment clock. A lower forecast error concerns the stated target and sample. Estimating the dollar value of access requires a separate, costed decision with and without the source, including the acquisition charge.
