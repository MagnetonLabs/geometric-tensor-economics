# What price had reached the observer?

This [post hoc diagnostic](../experiments/delivery.py) reuses the separate [Coinbase delivery control](receipt-overlap.md). The two delivery paths carried Coinbase Exchange BTC-USD prints priced in US dollars. Their last received trade prices differed for 140.536 of 150 elapsed seconds. Across four alignments of a one-second grid, prices differed at 140 to 143 of 150 instants. Every matched interior trade eventually agreed on price, size and maker side. Thus checking a completed trade history for agreement misses a measurable difference at the receiver.

The control began at 06:03:00.058252 UTC on 30 December 2026 and lasted three minutes. The WebSocket and REST clients ran on one host. REST requested the latest 500 prints every three seconds. Network delay, exchange batching, poll timing and response availability can all contribute. The original [report](../benchmarks/overlap/report.json) fixes the recording digest. The calculations below were added after its inspection. They do not enter any forecast, decision or hypothesis test of the [GTE-ADE V2 study](../experiments/information-protocol.md).

## Same observation at two times

Restrict this comparison to the 2,739 eventually matched interior trade IDs. Let $a_i$ and $b_i$ be the local monotonic receipts of the first WebSocket and REST copies. Match by market and trade ID, require identical price, size and maker side, and allow strictly less than one millisecond between source timestamps. The [original boundaries](receipt-overlap.md) use two retrospective watermarks per path. All 2,739 integers strictly between the resulting limits were present on both. This cannot detect omissions outside the interval or validate the assignment of exchange identifiers.

Measure availability at $t_i=\min(a_i,b_i)+\delta$. Exclude a deadline that reaches or exceeds the 180-second recording boundary, even if the other copy already arrived. Equality at a valid deadline counts as present. Intervals start at the first local receipt on either path, with no use of the source clock.

| After first arrival | Eligible | WebSocket only | REST only | Both | Censored |
|---|---:|---:|---:|---:|---:|
| Immediately | 2,739 | 2,739 | 0 | 0 | 0 |
| 250 ms | 2,739 | 2,739 | 0 | 0 | 0 |
| 1 second | 2,739 | 2,646 | 0 | 93 | 0 |
| 5 seconds | 2,739 | 773 | 0 | 1,966 | 0 |
| 30 seconds | 2,613 | 0 | 0 | 2,613 | 126 |

These counts condition on eventual matching inside an interval chosen using the two paths through second 165. A sufficiently slow or absent last page can shrink this interval. The 126 excluded deadlines at 30 seconds concern records already inside that interval. Excluding them does nothing to recover late or missing IDs outside it.

As a second count, start instead with the 3,202 IDs first received by either client from second 15 inclusive until second 180 exclusive. Impose no eventual match or upper watermark. Include each ID whenever the deadline falls strictly before second 180. At one second 2,966 of 3,177 eligible IDs appeared only on the WebSocket, 211 appeared on both and 25 deadlines extended to or beyond the end. At five seconds the corresponding counts were 825 of 3,014, 2,189 and 188. None appeared only on REST at these deadlines. No further poll was scheduled after the last nonempty response at second 177.140. At one second the WebSocket-only count includes 36 first copies that arrived after that final page. A deadline can extend past that response even when the first copy arrived before it. Neither count estimates the probability of a lost trade.

The final page alone delivered **118 of the 211** qualifying second copies within one second. The same page can therefore drive many apparently separate measurements. Keeping only deadlines strictly before its receipt leaves 93 of 3,023 IDs on both paths within one second, and 2,107 of 2,932 within five. That sensitivity check excludes 179 and 270 deadlines respectively from the original 3,202. The two denominators measure different cohorts. Neither a single burst nor a three-minute sample is a service guarantee.

The 93 records delivered on both paths within a second differ from the 83 REST copies in the earlier apparent-age calculation. That calculation starts at the exchange's timestamp and depends on the offset between clocks. A local delivery lead can be known even when the publication time is uncertain.

## Two observations at the same time

Use every available trade on each path, including edge IDs and records seen on just one path. Exclude the WebSocket startup snapshot. At each cutoff take the greatest numeric trade ID received by that instant. A repeat leaves the original first receipt in place. The file and shared identities must pass the integrity checks for a report to be issued. No later watermark or eventual match selects the latest trade. The interpretation assumes IDs order trades within this product. It makes no claim about when other market participants saw them.

The main grid covers seconds 16 through 165 inclusive relative to capture start. At all 150 instants both paths had a trade, and the WebSocket ID was greater every time. The WebSocket last-trade price was higher than the REST price 101 times, lower 41 times and equal eight times. One quiet or directional episode can affect many checks. The 150 instants do not give 150 independent experiments.

For sensitivity, the first column gives the offset added to each integer from 15 through 164. Compare last-trade prices using $10^4 |P_{WS}-P_{REST}|/P_{REST}$ in basis points. Use the median and nearest-rank 95th percentile of the 150 absolute differences per grid. Age here starts at the first local receipt of the selected ID on that path. It does not measure publication delay.

| Offset | Same ID | Different prices | Median (bp) | 95th (bp) | Max (bp) | WebSocket age > 1 s | REST age > 1 s |
|---|---:|---:|---:|---:|---:|---:|---:|
| 250 ms | 2 | 140 | 0.635 | 5.358 | 9.642 | 4 | 120 |
| 500 ms | 2 | 140 | 0.804 | 5.358 | 11.410 | 5 | 120 |
| 750 ms | 0 | 143 | 0.959 | 5.786 | 13.863 | 7 | 120 |
| 1,000 ms | 0 | 142 | 1.026 | 5.880 | 13.863 | 6 | 120 |

Timing the checks matters. REST polls were scheduled at multiples of three seconds. All 50 polls scheduled in the interval from 15 seconds inclusive to 165 exclusive returned between 63.37 and 106.88 ms after their scheduled times. An integer-second check at a poll instant sees only previous responses. A quarter-second offset there includes the new response. Twenty of those 50 pages failed to advance the highest REST ID. At the local receipt of every one of those 20 pages, the WebSocket had already delivered a higher ID than the REST maximum, including any ties in local receipt time. With three-second polling, each grid has 50 checks during the first second after a page arrives. Only 30 such checks see a newly advanced maximum, leaving 120 checks with a selected REST print first received more than one second earlier.

To remove the arbitrary choice of phase, take every instant in the 150-second interval and accumulate time between changes in either path's visible state. Both paths always had an observation. They showed the same trade ID for 1.142 seconds, different IDs at the same price for 8.322 seconds and different prices for 140.536 seconds (93.69%). At an instant selected uniformly over that interval, the absolute price difference had mean 1.653 bp, median 0.925 bp, 95th percentile 5.567 bp and maximum 13.863 bp. Each price gap receives its duration in nanoseconds, including zero gaps. A reported quantile is the smallest gap whose cumulative share reaches that probability. This removes the one-second grid alignment but retains the particular three-second polling policy.

All these observations are already executed trades at **one venue**. The two visible prices are historical marks. No pair of executable bid and ask prices, simultaneous fills or future returns can be inferred from this comparison. A receiver already using the faster path gained no earlier interior print from this polling schedule. The slower copy might still help detect faults. This short interval had no observed disconnection and cannot price that benefit.

## Reproduction

The [aggregate](../benchmarks/overlap/deadlines.json) includes each grid and relative deadline. The first three commands need the exact private archive. The last uses only artificial receipts. No command sends a network request.

~~~sh
uv run --locked python -m experiments.receipt_overlap replay first --verify
uv run --locked python -m experiments.delivery --check
uv run --locked python -I -S experiments/delivery_check.py
uv run --locked pytest -q tests/test_delivery.py tests/test_receipt_overlap.py
~~~

Replay requires the earlier report to match first. It then reconstructs first receipts, rejects conflicting identities even outside the bracket and compares regenerated aggregate bytes. A [separate calculation](../experiments/delivery_check.py) on the archived bytes selected the maximum visible ID independently at each cutoff and used rational arithmetic for price ratios. It agreed at the reported precision. These checks cannot authenticate the exchange, estimate tradeable spreads or recover unobserved packets.
