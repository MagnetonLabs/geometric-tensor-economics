# Are two trade feeds two sources of information?

## Protocol fixed before capture

Use one independent, read-only, 180-second Coinbase Exchange BTC-USD recording. Keep it separate from model data and report exclusions. No external orders, account access, personal feeds or paid subscriptions. Test whether two delivery paths carry the same prints, how often each repeats, and which reaches a single local observer first under the chosen request schedule. Neither a new trade nor a faster copy identifies an independent economic shock.

* Subscribe once on the [public WebSocket endpoint](https://docs.cdp.coinbase.com/exchange/websocket-feed/overview) to matches and heartbeat. The [channel definitions](https://docs.cdp.coinbase.com/exchange/websocket-feed/channels) specify a last_match snapshot and possible drops. Exclude this snapshot from live prints. Record subscription acknowledgement, heartbeat trade watermarks, live match IDs and message sequence diagnostics. The sequence spans other message types. Do not count sequence jumps on this subset as lost trades.
* Poll [the latest trades](https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-trades) every three seconds starting at second zero, 60 slots with up to 500 records each. This single client schedules one third of a request per second under the documented [public rate limits](https://docs.cdp.coinbase.com/exchange/rest-api/rate-limits). Use one [latest page](https://docs.cdp.coinbase.com/exchange/rest-api/pagination) per slot without retries or pagination. Keep failures. Stop sending requests after a rate-limit response. The provider's public limit applies across the IP. No reconnects or tape extension.
* Restrict comparison to one product on one exchange. The documented trade_id is the key, with the maker side on both paths. Validate positive decimal USD price, positive decimal BTC size, maker side and source UTC timestamp. Compare exact decimal values regardless of trailing zeros. Report exact timestamp agreement, distinct times in the same millisecond, differences under one millisecond across a millisecond boundary, and larger differences. Granularity compatibility alone does not prove rounding. A conflict in repeated fields on one path invalidates that key for paired comparisons. Do not join by proximity. We do not assume another venue provides comparable keys.
* Timestamp application delivery before parsing on a common local monotonic clock with UTC sampled alongside. Retain the first receipt for each key on each path. Wall-clock age includes clock offset, polling and buffering. Report local clock offset drift. A sign on first REST receipt minus first socket receipt is meaningful for these paths on this clock. It cannot estimate pure network latency, participant reaction time or opportunity duration. Define operational freshness as an apparent age from zero to one second inclusive on first delivery. Report negative ages separately.
* Remove edges without selecting on agreement. Take each path's greatest live trade ID received by seconds 15 and 165. Use the larger early watermark as the exclusive lower limit and smaller late watermark as the exclusive upper limit. Allow delivery over the entire recording for these interior IDs. Require both paths to establish both boundaries. Publish counts for excluded IDs. This bracket assumes increasing trade IDs, so also report regressions and gaps. ID holes on both paths are diagnostics and provide no proof of a missing trade.
* Use the interior union for overlap. Report the interior socket-only IDs lying inside any observed REST page range separately from those that could fit between successive ranges ending in a full page. Classify remaining socket-only IDs as unresolved. Distinguish REST-only IDs. This design cannot establish which side is complete. Summarize repeated deliveries, timing, field discrepancies and heartbeat gaps separately. No predictions or returns are estimated.

## Replay

Run from the repository root. The first command obtains a new recording in data/raw/overlap using an unused label. The second prints a deterministic aggregate. The third checks against the published report when the original private archive is available.

~~~sh
uv run --locked python -m experiments.receipt_overlap capture example
uv run --locked python -m experiments.receipt_overlap replay example
uv run --locked python -m experiments.receipt_overlap replay first --verify
uv run --locked pytest -q tests/test_receipt_overlap.py
~~~

Keep the private feed bodies out of source control. A new collection will differ. The archive digest identifies the exact input, without authenticating the exchange. It includes timing and acquisition metadata so an altered schedule or receiver is a different experiment. Acquisition cost is unmeasured. Read the [aggregate report](../benchmarks/overlap/report.json) for the recorded sample.

For a new study without an existing report, replay with --save writes a new benchmarks/overlap/report.json and refuses to overwrite it. The digest of this file's protocol section, ending immediately before the Replay heading, is in the capture header. Replay validates the original plan, monotonic receipt order, ordinals, complete request clock, socket acknowledgement and end marker. Each clock slot has at most one request. A start delayed more than half a second is skipped. A request can run for 2.5 seconds. A broken socket is recorded without reconnection.

## Reading the aggregate

Whole-run delivery and repeat counts include edge IDs. Interior first-receipt ages exclude IDs with conflicting fields within that path. A repeat of the first normalized price, size, side and time adds one delivery, but zero new identifiers. Repeated conflicts are counted separately against that first observation. Compare fields on the intersection after excluding conflicts on either path. The paired arrival-time table uses identical price, size and maker side with source timestamps differing by strictly less than one millisecond. The exact-time count remains separate. All quantiles use linear interpolation on the empirical sample. Heartbeat gap diagnostics include the first and last partial intervals. These summaries cannot establish accuracy against a separate exchange engine or independent price discovery.

## First recording

On 30 December 2026 at 06:03 UTC, the three-minute collector received 3,293 live WebSocket prints and 60 successful REST pages of 500 rows each. Across those pages, 30,000 deliveries corresponded to 3,793 distinct IDs. The remaining 26,207 repeated an earlier observation on that path. Pages include prints from before the recording. The boundary rule removed 1,054 REST IDs and 554 WebSocket IDs.

| Observation on the common interior | WebSocket | REST |
|---|---:|---:|
| Distinct trade IDs | 2,739 | 2,739 |
| Unique to this path | 0 | 0 |
| First receipt with apparent age from 0 to 1 second | 2,739 | 83 |
| Median first apparent age | 53.75 ms | 4,041.83 ms |
| First path to arrive at the observer | 2,739 | 0 |

Every interior ID agreed on price, size and maker side. The two timestamps were identical on 1,434 prints. On the remaining 1,305 the REST timestamp was one microsecond later. One such difference crossed a millisecond boundary. Joining on timestamps alone could lose valid matches, including after flooring to milliseconds. The exact cause of the difference is unknown.

This common bracket conditions on both paths staying active. A stopped path can shrink the interval, hiding observations on the other path. Read the transport and edge counts together with the overlap. During the sample there were 180 heartbeats, no detected jumps in live trade IDs, no recorded disconnections and no missed polls. The range of local UTC minus monotonic time spanned 1.36 ms. That range does not measure absolute clock accuracy.

The WebSocket age's 5th and 95th percentiles were 44.84 and 89.13 ms. Paired REST lag had 5th and 95th percentiles of 1,305.40 and 6,624.94 ms with a maximum of 7,855.66 ms. The median paired REST delay relative to the socket was 3,984.92 ms under this three-second poll schedule. The median HTTP round trip was 67.13 ms. In a descriptive check added after capture, 24 of the 59 adjacent pairs of successful REST polls returned the same ordered IDs and identical decoded bodies. We also counted the one-microsecond differences after observing the timestamp range. These diagnostics cannot distinguish caching from other publication and transport behavior.

Both paths repeated the same underlying trades in this bracket. For these data a second path can check consistency, while a second copy should contribute no additional trade volume. This experiment does not establish independent information, venue completeness outside the observed union, or predictive power.

## Recorder failure handling

The integrity checks now reject altered tapes containing a successful response outside the 2.5-second request budget or at or beyond the end of the session. During capture a late HTTP 200 is a LatePage failure. A UTF-8 decoding failure records a failed request or a socket disconnect. Empty HTTP trade lists are counted as empty_page failures and excluded from page coverage and round-trip statistics. A server error message on the socket increments websocket_errors when present, without publishing its text. Replay still requires a subscription, heartbeat coverage and the two ID boundaries. Missing support for comparison causes rejection. These checks were added after collection and leave the first recording and aggregate unchanged.
