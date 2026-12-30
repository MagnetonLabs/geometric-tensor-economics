# Information quality of a BTC/USD recording

Run the audit after a [public WebSocket recording](v2-stream.md) closes. Use a different file for each session and keep the original private. No future prices, model predictions, account keys or trade instructions enter this calculation.

~~~sh
uv run --locked python -m gte_ade.v2.quality data/raw/v2/smoke-v2-ack-20261230T0519.jsonl.gz
uv run --locked pytest -q tests/test_v2_quality.py
~~~

The Python entry point is `gte_ade.v2.quality.audit(path, *, limit=None)`. It returns strict JSON-compatible aggregates. To align with a capped study calendar, pass the same integer second count to `audit` and `panel.replay`. The limit applies to the scheduled grid only. Message, connection, clock and identity totals cover the complete recording, including trailing events.

## Trust boundary

The SHA-256 identifies the compressed bytes. It cannot certify that a publisher generated them. The audit checks file identity, size and modification metadata for changes during the run. It then uses the [replay validator](v2-replay.md) for each normalized event, in file order, through all three completion markers and the gzip trailer. A broken checksum, missing end record or truncated tape raises an exception even after the optional calendar limit. `replay_integrity: passed` describes the container and replay checks. Inspect the independent quality fields below before interpreting any result.

The file ordinal establishes local order. It has no bearing on missing source messages. The observed trade identifier checks restart on a new connection. Coinbase and Kraken require consecutive trade IDs within a connection. Bitstamp permits jumps. Coinbase product sequences cover other channels. Only Kraken supplies a verified depth-ten checksum. None of the three recorded book streams provides a contiguous sequence for every delivered book. Consequently `lost_messages` and book identity conflict counts are unknown. See the [recorder's venue limitations and source links](v2-stream.md#venue-specific-integrity-and-timing).

* `transport` counts connections, reconnects after the first successful one, reported heartbeats, gap causes and recorder gaps per elapsed hour. Elapsed time runs from first to last recorded monotonic receipt. The diagnostic categorizes recorder remarks without returning arbitrary exception text. One malformed frame can trigger one disconnect and many missing observations. A time-out can also reflect a quiet market.
* `clock` counts probes, accepted probes and round-trip delays. The recorder separately counts failed requests for Coinbase only. A fresh clock probe is possible on Coinbase and Kraken. Bitstamp has no independent probe in this design. A zero bound-coverage score on that venue reflects uncertainty.
* `book` and `trade` count all accepted records. A recorder can discard malformed wire data before it creates a gap marker. No estimate of total wire volume or provider accuracy follows from these counts.

## Freshness and clock uncertainty

For observation $i$, apparent age is local UTC receipt minus the exchange stamp. It can be negative. Count negative ages, ages above one second, missing stamps and regressions of available source timestamps separately. Interarrival is the monotonic difference between successive receipts of the same kind on the same venue, including reconnect delays. Multiple trades in a frame can have zero interarrival. A period without trades cannot by itself distinguish missing trades from quiet conditions.

The [probe model](v2-replay.md#clock-model-and-limitations) yields an interval $[L,U]$ for the source time on the local monotonic clock. Given receipt $r$, the youngest and oldest ages are $r-U$ and $r-L$, and the width is $U-L$. Apply the 50 ms batching allowance to Coinbase book updates only. The analogous trade bounds use the trade timestamp without that allowance. These are diagnostics under assumptions about clocks and drift. Individual resting orders can predate the message by an arbitrary time. A future probe never retimes an earlier event.

Each timing distribution includes the count, mean, extrema and nearest-rank percentiles in ms. Histograms retain the first ten significant binary digits of absolute integer nanoseconds, quantize toward zero and clip quantiles to the observed range. Relative quantile error from binning is below 0.2% for nonzero durations. Counts, integer sums, extrema and outage lengths use unbinned values. An empty distribution has null summary statistics. This one-pass decoding keeps histogram storage independent of the number of events. A separate sequential byte pass computes the file digest.

## Repetition and volume

Within one connection, adjacent books fall into four mutually exclusive classes. The first view seeds the comparison. A change of best price or size on either side is a top change. A change confined to levels two through ten is a depth-only change. All other views are unchanged. This numerical check ignores trailing decimal zeros. `repeated_snapshot_view` counts an unchanged view delivered as a snapshot. For any unchanged view, snapshot or update, `exact_book_payload_repeat` requires an identical exchange time, snapshot flag, CRC and normalized price and quantity strings. A shared timestamp with different depth is counted separately. It cannot serve as a unique book ID.

Two adjacent trades can have exactly the same exchange timestamp, side, price and quantity while carrying different IDs. Count these as `repeated_trade_print` within a connection. Keep both in volume. For the whole file, compare every (venue, numeric trade ID) against its first payload including exchange timestamp, sequence, reported side, price string and quantity string. The checks distinguish a repeated identical payload from a conflicting payload under that ID. A change of decimal formatting can produce a conservative conflict. The disposable, connection-private SQLite index contains only SHA-256 keys and payload digests. Its page cache target is 8 MiB and temporary space grows with unique IDs.

`trade.btc.buy` and `trade.btc.sell` sum reported quantities as received. `trade.btc.first_seen` sums the first payload per key. A repeat or conflict across connections needs reconciliation before relying on flow totals. This diagnostic leaves the tape untouched. Inspect such sessions separately rather than silently counting both or choosing a preferred revision. Do not add order-flow imbalance and aggressive volume as independent reports of trading. A single market order can generate both observations. Repeated states, distinct IDs and price changes do not identify independent information shocks.


## Coverage and reliability scores

At each integer monotonic second, only observations received by that time enter the [protocol](../experiments/v2-protocol.md). Require the latest visible book to be received within the previous second and the source clock stamp to be within two seconds of local UTC at use. For probed books, replay also rejects the quote once the oldest possible age exceeds one second. Receipt-only books can inform the forecast under the wall-clock screen. They cannot establish synchronized execution.

Each venue and the joint timeline receive one mutually exclusive status per scheduled second, in priority order. Exclude the first potentially partial interval, then seconds with any replay reset, then missing or stale books, then failed source-time checks. The remaining marks are valid. Multiple rejected messages in one second invalidate one decision. A good book later in the same interval cannot hide the interruption. A reconnect, a wall-clock jump or an invalid origin can trigger a reset even without an explicit recorder gap. Do not add reset counts to recorder gaps or the durations lost to warmup.

* `outage_ms` measures consecutive invalid scheduled slots, including initial and terminal runs. A slot is 1,000 ms. This measures unavailable decisions, without estimating exact socket downtime.
* `six_mark_seconds` counts valid marks with five valid predecessors. Clear rolling histories after any unusable mark. A broken interval may also invalidate several future-horizon labels. Report label eligibility independently.
* `update_seconds` and `trade_seconds` count full intervals containing at least one respective message, including intervals later rejected. At the joint level all three venues must supply the relevant type. For joint resets one affected venue suffices.
* `receipt_age_at_use_ms` and `oldest_age_at_use_ms` summarize the current book on valid marks. Joint ages use the maximum across venues, requiring all three bounds for the latter. A valid mark can have an unknown bound.

Each venue score contains a numerator, denominator and fraction. A zero denominator gives null. Read the components separately. No fitted weighting, source ranking or composite trust probability is implied.

| Component | Numerator | Denominator |
|---|---|---|
| Coverage | Valid mark seconds | Scheduled seconds |
| Continuity | Full seconds with an update and no reset | Full seconds with an update |
| Reset incidence | Full seconds with a reset | Full seconds |
| Timestamped books | Books with exchange time | Books |
| Changed view | Top or deeper changes | Books after each initial view |
| First-seen trade | Unique venue trade IDs | Trade records |
| Quote age bounded | Books with a plausible probe interval | Books |
| Within one second bound | Oldest possible age at receipt at most one second | Books with a plausible probe interval |

## Smoke diagnostic

On the 05:19 UTC recorder check of 30 December 2026, 12,161 normalized records produced 61 scheduled seconds. One initial interval and one reset second left 59 valid marks. Applying the five-return history left 49. These figures matched the independent panel assembly on the same replay. Two Coinbase updates exceeded the bounded-age limit in one second. No recorder gap or trade-ID conflict was found.

| Venue | Books | Top changes | Depth only | Unchanged | Trades | Repeated prints | Unique trade IDs |
|---|---:|---:|---:|---:|---:|---:|---:|
| Bitstamp | 592 | 489 | 102 | 0 | 22 | 0 | 22 |
| Coinbase | 982 | 658 | 224 | 99 | 1,873 | 32 | 1,873 |
| Kraken | 8,573 | 1,784 | 6,784 | 4 | 109 | 0 | 109 |

Each venue had one initial book. The 32 matching adjacent prints on Coinbase were real examples of distinct trade IDs sharing displayed fields. Collapsing identical-looking prints would have discarded trades. This short infrastructure check establishes neither predictive value nor executable alpha.
