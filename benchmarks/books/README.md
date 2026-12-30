# What survived the costs on 30 December 2026?

From 05:05:41 to 06:05:31 UTC we collected 360 ten-second observations of BTC/USD books on Coinbase Exchange, Bitstamp and Bitfinex. This prospective engineering check followed the [fixed plan](../../experiments/books-protocol.md). It used a different clock, set of venues and pricing rule from the V2 comparison. The [aggregate JSON](report.json) contains digests of the private data and the [replay guide](../../docs/books.md) defines the clock, amount, formulas and exclusions.

## Route screens

Out of 2,160 possible directed comparisons, 442 exceeded the clock-skew limit and four lacked a required book. Of 1,714 eligible comparisons, 783 offered a positive gross spread. **None had positive net proceeds.** The best net quote still lost $0.142 per 0.01 BTC. The maximum equal break-even charge per side was 8.537 bp, below the assumed 10 bp fee after reserving 1 bp on each leg for adverse fills and 2 bp of buy notional for rebalancing.

| Buy → sell | Eligible | Positive gross | Rechecked | Still positive | Highest break-even fee per side (bp) |
|---|---:|---:|---:|---:|---:|
| Bitstamp → Bitfinex | 233 | 233 | 126 | 126 | 7.215 |
| Coinbase → Bitfinex | 283 | 283 | 210 | 210 | 8.537 |
| Bitstamp → Coinbase | 341 | 167 | 154 | 94 | 0.473 |
| Coinbase → Bitstamp | 341 | 100 | 98 | 44 | 0.628 |
| Bitfinex → Bitstamp | 233 | 0 | 0 | 0 | −9.738 |
| Bitfinex → Coinbase | 283 | 0 | 0 | 0 | −6.634 |

Of 783 positive gross quotes, 192 lacked an eligible next observation and three were at the end. Of 588 checked, 474 stayed positive. The consistent premium on sales into Bitfinex is compatible with a persistent basis. These are competing uses of the same funds and repeated views of the same books. No orders were submitted and no fills were observed.

## Forecast results

Only 208 observations met the three-venue input rules. For the 359 adjacent pairs, 152 had no initial forecast and 110 others lacked a usable next observation. The 97 eligible transitions (27.0%) provide 291 overlapping venue outcomes. Below, lower MSE in squared log basis points is better.

| Target | No change | Half gap | Independent sources | Original shared rule |
|---|---:|---:|---:|---:|
| Bitfinex | 12.02 | 90.12 | 17.32 | 49.73 |
| Bitstamp | 13.79 | 29.66 | 14.23 | 21.43 |
| Coinbase | 12.61 | 26.19 | 12.26 | 13.96 |
| Pooled | **12.81** | 48.65 | 14.61 | 28.38 |

The original shared rule uses a new three-depth imbalance placement in this diagnostic. Its valuation formula alone prescribes neither a horizon nor a speed of correction. The ten-second data do not support using its full adjustment as the next price change.

## What moved

The following diagnostics are exploratory. The original forecasts and route results are unchanged. The [supplement](quality.json) gives distributions for the 97 scored transitions. Their initial gap signs never varied by venue.

| Target | Mean gap | Mean next move | Signed target contribution | Outside reversal | Net closure | Gaps narrowed |
|---|---:|---:|---:|---:|---:|---:|
| Bitfinex | −16.909 | +0.4163 | −0.4163 | +0.3451 | −0.0712 | 48 |
| Bitstamp | +8.560 | +0.3227 | +0.3227 | −0.3919 | −0.0691 | 49 |
| Coinbase | +8.350 | +0.3674 | +0.3674 | −0.3695 | −0.0021 | 50 |

All quantities except counts are basis points. All three mean moves were positive. A common rise increases one signed contribution and reduces the other by the same amount. Treating them as independent convergence and reversal effects would be misleading. The mean gaps widened slightly in signed terms.

Only four of 208 Coinbase starting gaps reached at most half size within 60 seconds on the observed clock. Of the remaining 204, 203 lost continuity and one reached the end. Neither of the other two targets recorded a hit. Heavy censoring and overlapping windows preclude estimating the typical convergence time.

## How much movement was prescribed

| Target | Mean shared cost | Mean pair cost | Mean shared weight | Mean pair weight | Shared minus pair MSE (bp²) | Descriptive block interval |
|---|---:|---:|---:|---:|---:|---:|
| Bitfinex | 0.1364 | 0.3292 | 0.2961 | 0.0874 | +32.41 | [25.32, 39.89] |
| Bitstamp | 0.1406 | 0.3314 | 0.2947 | 0.0903 | +7.20 | [3.31, 10.94] |
| Coinbase | 0.2451 | 0.3836 | 0.1742 | 0.0694 | +1.70 | [−0.53, 3.68] |

Pair cost equals shared cost plus half the outside distance. Since the weight decreases with cost, the pair forecast always assigns a smaller or equal weight to the gap. The half-gap rule assigns the largest possible weight. When a large basis persists, the larger weights can increase bias. This confounds interpretation of the error ranking. Coinbase's pair-minus-zero MSE difference of −0.344 bp² has an interval [−1.401, +0.614]. A session with mostly positive drift and one-sided gaps is a weak test of directional information.

The geometry put Bitstamp closest to Bitfinex, with mean distance 0.2770. Coinbase was farther from each, at 0.3857 from Bitstamp and 0.3815 from Bitfinex. In prices, Coinbase and Bitstamp differed by only 0.14 bp on average in signed terms, while Bitfinex stood about 16.91 bp above their mean. Subtracting half the large Coinbase–Bitstamp distance lowered the shared cost for Bitfinex, increasing the weight on that persistent gap. Volume shares at one, three and five occupied levels can cover different price ranges because tick sizes, gaps and aggregation differ. This placement cannot tell us which venues heard the same news.

## Which observations passed

Each accepted response retained 50 levels per side here. Median lags from source timestamp to decision were 2.982 seconds for Bitfinex, 1.268 for Bitstamp and 1.726 for Coinbase. On scored starting marks those medians were 2.099, 1.344 and 1.764 seconds respectively. Bitfinex dates individual levels and uses the oldest retained timestamp here. That implementation choice predates the run but is absent from the short protocol. Other venues use snapshot clocks. Of 360 slots for each pair, skew excluded 126 for Bitstamp–Bitfinex, 76 for Coinbase–Bitfinex and 19 for Coinbase–Bitstamp. The sampled market is therefore weighted toward rapid refresh of deeper Bitfinex levels. Even if costs fell enough, selling five full 0.01 BTC orders on Bitfinex without offsetting purchases would exhaust its initial inventory.

| Accepted books | Count | Request to receipt | Source stamp to receipt | Receipt to decision |
|---|---:|---:|---:|---:|
| Bitfinex | 359 | 321 | 2,936 | 73 |
| Bitstamp | 360 | 330 | 1,169 | 79 |
| Coinbase | 360 | 367 | 1,625 | 29 |

Each column gives a separate median in milliseconds. Medians need not add. The local collector applied a two-second HTTP timeout and a three-second elapsed check on response chunks before the five-second replay screen. Source lags can include an old snapshot, the age of a standing level or clock offsets as well as transport delay.

## Flow sensitivity

A separate 40-minute WebSocket recording covered the preceding ten seconds on 73 of 97 transitions. The original flow window ended at the completed REST decision. The book may already be old at that time. Trades arriving after the earliest book event could appear to predict a catch-up in the next mark. This overlap affects the exploratory flow calculation only. No flow variable entered the forecasts above.

We repeated the diagnostic with a ten-second window ending before every current book request, receipt and apparent exchange timestamp. The median shift was 2.571 seconds. Within each source we also restricted to nonzero signs at both cutoffs and removed the product of sample means from mean signed movement to cancel a constant drift. Numbers below are original → earlier cutoff, in bp.

| Flow source | Matched windows | Bitfinex move | Bitstamp move | Coinbase move |
|---|---:|---:|---:|---:|
| Bitfinex | 43 | +0.431 → −0.279 | −0.068 → −0.124 | +0.010 → −0.008 |
| Bitstamp | 57 | +1.309 → +1.116 | +0.923 → +1.065 | +1.232 → +1.304 |
| Coinbase | 73 | −0.184 → −0.033 | −0.388 → +0.091 | −0.087 → +0.311 |

The original window included a receipt at or after the earlier cutoff in 29 of 48 Bitfinex, 31 of 61 Bitstamp and 73 of 73 Coinbase signed windows. For scale, these are sample standard deviations of the underlying signed moves in bp, before centering and on the same matched windows as above.

| Flow source | Bitfinex move | Bitstamp move | Coinbase move |
|---|---:|---:|---:|
| Bitfinex | 3.714 → 3.718 | 4.087 → 4.086 | 4.128 → 4.129 |
| Bitstamp | 3.439 → 3.507 | 3.881 → 3.839 | 3.705 → 3.670 |
| Coinbase | 3.433 → 3.440 | 3.777 → 3.797 | 3.695 → 3.684 |

These are dispersions of individual observations. The uncertainty in a paired difference also depends on within-pair covariance and serial dependence. Several small associations changed sign. Even keeping the earlier cutoff and changing only sample membership moved the Bitfinex-flow association with Coinbase from +0.135 bp on 50 windows to −0.008 on 43. The rows have different samples and share market moves. The clock shift changes which trades enter the window. It cannot remove common shocks, source clock uncertainty or every publication delay. The table is a sensitivity check on alignment, without a test of causal leadership, tradable forecasting value or fine-scale timing.
