# Information Quality Report

**Geometric Tensor Economics · first BTC/USD campaign · 30 December 2026**

The first measurement is whether the observer could use a record before deciding. In the 90-minute development recording, the three books jointly met the timing rules for 5,321 seconds. Five lagged returns reduced the usable histories to 5,018. All three venues reported at least one trade in the same second only 457 times. A forecast using signed activity has to distinguish no trade, a quiet book, a repeated state and an outage.

## Scope and publication history

The [input inventory](source-registry.md) covers 52 collection paths. Seven have archived evidence, 28 have produced an observed response, six have only offline adapter tests and eleven are proposals. An empty but valid response counts as observed. No measured acquisition cost or redistribution right follows from receiving public data. The [machine-readable registry](../config/information-sources.json) records the lineage, identity rule, availability clock and access limitations.

Six market channels enter the comparison, a public BTC/USD book and a trade stream at each of Coinbase Exchange, Kraken and Bitstamp. The [collector](v2-stream.md) also records Coinbase and Kraken time probes. The reference is the median log midquote on the same three venues. Its changes can partly reflect movements of the input prices. There is no observed latent fair value. The separate Coinbase outcome and matched-size order simulation ask different questions.

* The original [publication](../paper/main.pdf) and follow-up hourly analyses use different clocks. [Independent reconstruction](defects.md) reconciles the original data and seven half-sized trades. Neither archive provides receiver-time event order.
* The [method commit](https://github.com/MagnetonLabs/geometric-tensor-economics/commit/1bfad842f7d9529c4ecd127895494e772bc6f762) fixes the four-cell comparison. The [seal commit](https://github.com/MagnetonLabs/geometric-tensor-economics/commit/089085d75dcee78acd82e8afd95eff8dc4c49fe2) records input and code hashes, fitted-state fingerprints, development losses and duration. Both precede the separate evaluation request. This history records the sequence of work. It cannot authenticate a provider or establish external preregistration.
* Development capture started while the recording infrastructure was being tested. Its [archived recorder patch](../experiments/recorders/first-development.patch) predates stricter decimal and acknowledgement guards. The development and evaluation recordings use the same replay rules. The [runbook](v2-runbook.md) gives the exact recovery command and limitations.

## Quality decisions

| Concern | Measurement | Interpretation |
|---|---|---|
| Origin and version | Pair, venue, channel and versioned ID where present | Count a validated match once in each event total. Compare alternative deliveries separately. A price move cannot identify the news that caused it. |
| Time | Exchange stamp, local monotonic receipt, local UTC, file order and prior probe interval | Admit the latest visible admissible state. Never grant early access by sorting on exchange time. A receiver measures its own access only. |
| Coverage | Valid seconds, contiguous six-mark histories, full future paths and outages | Show each denominator. Missing intervals interrupt state. Future eligibility can select for active markets and cannot be a trading condition. |
| Integrity | Gzip closure, terminal counts, connection generation, native trade IDs and Kraken depth checksum | Reject broken files and conflicting trades. Missing source messages remain possible because none of the three book streams has an independently verified continuous sequence here. |
| Novelty | First-seen ID, repeated state, exact print matches, revision and same-event overlap | Equal prices or timestamps are insufficient for deduplication. A new ID can still be a fill from the same economic order. |
| Independence | Co-movement, symbol agreement, conditional omissions and distribution scores | Price correlation, event identity and conditional forecast gain answer separate questions. Neither a small correlation nor two providers establish independence. |
| Economic value | Paired forecast loss, cash after simulated costs, missing execution and data expense | An observation that changes a sign distribution can leave the mean and the trading decision unchanged. Unknown operating costs remain unknown. |

The [quality module](v2-quality.md) keeps a vector of scores and an explicit denominator for each. Coverage measures usable seconds. Continuity measures uninterrupted update intervals conditional on an update. Bound coverage measures how often a quote has an interval for its origin. They cannot be averaged into a probability that a venue is right. The [independent receipt calculation](receipt-check.md) starts with the same normalized file and implements a separate one-second calendar. Neither checker recovers wire messages that the local recorder never retained.

## Development measurements

First and last local receipts were 05:18:43 and 06:48:43 UTC. The two calculations agreed across 589 fields for **576,994 normalized records**, with 5,400 scheduled seconds, no detected wall-clock jump and no repeated or conflicting venue trade IDs. These totals include transport and clock records. Consult [the full quality evidence](../benchmarks/v2/first/development-quality.json) for counts, quantiles, numerators and denominators.

| Venue | Book messages | Top changed | Deeper only | Unchanged | Trade prints | Adjacent lookalikes | Seconds with a trade |
|---|---:|---:|---:|---:|---:|---:|---:|
| Coinbase | 87,597 | 35,872 | 20,234 | 31,490 | 60,785 | 1,155 | 5,157 |
| Kraken | 365,248 | 68,142 | 297,057 | 48 | 7,828 | 6 | 1,870 |
| Bitstamp | 53,268 | 25,917 | 24,554 | 2,793 | 1,897 | 4 | 1,137 |

The three change columns exclude the initial view of each connection. Coinbase and Kraken each had one. Bitstamp had four. Lookalikes share exchange time, side, price and size with the previous trade on that connection. They all had distinct IDs. Collapsing them would discard volume. On Kraken, **31,058 changed views** shared the preceding book's source timestamp. Deduplicating on timestamp alone would erase actual changes. On Coinbase 31,490 book messages left the displayed top ten unchanged. This can reflect updates outside the retained depth.

| Venue | Valid seconds | Recorder gaps | Usable probes / recorded | Receipt age p95 at use | Oldest plausible age p95 at use |
|---|---:|---:|---:|---:|---:|
| Coinbase | 5,398 | 0 | 178 / 179 | 64.75 ms | 388.50 ms |
| Kraken | 5,328 | 0 | 179 / 180 | 371.72 ms | 547.36 ms |
| Bitstamp | 5,393 | 3 | None | 101.32 ms | Unknown |

Receipt age is time since the last local message on valid venue marks. A probe-based upper age adds uncertainty about when a message originated, including an allowance for batched Coinbase updates. Coinbase recorded no transport gap. Two books breached the one-second upper age bound. Each triggered a local state reset during replay. Both fell in the same second, costing one integrity interval. The full tape has 87,597 updates and 60,785 trades there, while the 5,400-second grid counted 87,591 and 60,783. The difference is outside the grid. Kraken lost 71 seconds to missing or stale state. Bitstamp passed the receipt screen frequently but lacks the independent time probe required for execution. No joint origin-age upper bound exists for all three.

The joint clock lost one partial initial interval, four integrity intervals and 74 missing or stale intervals. The 79 unusable marks occurred in 65 runs, the longest three seconds. Losing those marks and requiring five predecessors also ruled out 303 histories on otherwise valid marks, leaving 5,018 possible inputs. The future target imposed another restriction. For the four validation folds, 3,277 of 3,600 scheduled times had sufficient history. Only 3,073 had a complete five-second outcome path.

## Which observations survive?

The [supplemental measurement](../benchmarks/v2/first/development-measurement.json) reconstructs availability venue by venue. It uses the sealed labels without changing them. Across all 5,018 input histories, Coinbase supplied 39.27% of the median marks, Kraken 22.74% and Bitstamp 37.99%. Each of the 19 ties shared one unit equally among the venues at the median. On 1,663 of the 3,073 five-second validation paths, no venue was at the median at both ends. The reference can switch venues when a local basis changes.

The basis quantiles use all 5,018 histories. Restricting to the 3,277 inputs in the validation folds shifted the median Coinbase less Bitstamp basis to −0.121 bp and Kraken less Bitstamp to −0.179 bp. In that subset Bitstamp supplied 39.32% of median marks, Coinbase 37.18% and Kraken 23.50%.

| First log midquote less second, bp | 5th percentile | Median | 95th percentile |
|---|---:|---:|---:|
| Coinbase less Bitstamp | −1.103 | 0.005 | 1.118 |
| Coinbase less Kraken | −1.635 | 0.030 | 1.855 |
| Kraken less Bitstamp | −1.828 | −0.073 | 1.687 |

Each row below starts with 3,277 eligible development validation histories. An outcome requires every intervening mark from all three venues. The last two columns show average total absolute within-second log midquote variation across venues **at decision time**, in bp.

| Horizon | Scored | Past end | Interrupted | Kraken only | Bitstamp only | Variation scored | Variation interrupted |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 s | 3,233 | 1 | 43 | 42 | 1 | 1.141 | 0.187 |
| 5 s | 3,073 | 5 | 199 | 194 | 5 | 1.170 | 0.500 |
| 30 s | 2,338 | 30 | 909 | 879 | 30 | 1.246 | 0.844 |

Coinbase alone stayed observable throughout **every interrupted path** in this table. At five seconds the interruptions removed 6.1% of eligible histories. Those losses select for activity even when evaluating Coinbase. With 5,384 Kraken heartbeats and no recorded disconnect, some stale marks could represent an unchanged resting book. A heartbeat cannot establish that a particular book is still correct. The data do not identify the cause of each silent second. The next study should distinguish verified unchanged state from a broken feed and report both venue-specific and common samples.

The passage task records the first observed move of at least one log bp, no move by 30 seconds or loss of observation before resolution. An interruption competes with observing a threshold crossing. The resulting probabilities describe observed hits before a gap. They cannot identify passage times through unobserved intervals.

### The Coinbase paths we can recover

A post hoc [development check](../experiments/development_clock.py) preserved the 3,277 predictions and reconstructed the Coinbase midquote before masking it on future readings at the other two venues. Coinbase alone was usable at all 3,600 validation ticks. The 323 seconds without an eligible three-venue input still have no predictions. Every restored observation requires a valid Coinbase book at each second through the endpoint. No forecast crosses the end of the recording. All 26 original forecasts agree with the original common-path losses within $10^{-12}$ absolute or relative tolerance. We changed no model and made no selection using these additional outcomes.

| Horizon | Paths | Count | Unchanged | Mean absolute move, log bp | Liquidity gain, bp² |
|---|---|---:|---:|---:|---:|
| 1 s | Common | 3,233 | 1,806 | 0.291 | +0.0044 |
| | Peer interruption | 43 | 40 | 0.011 | −0.0240 |
| | Combined | 3,276 | 1,846 | 0.287 | +0.0040 |
| 5 s | Common | 3,073 | 368 | 1.126 | +0.0270 |
| | Peer interruption | 199 | 89 | 0.376 | −0.0877 |
| | Combined | 3,272 | 457 | 1.080 | +0.0200 |
| 30 s | Common | 2,338 | 2 | 3.148 | −1.4330 |
| | Peer interruption | 909 | 2 | 2.980 | −1.2444 |
| | Combined | 3,247 | 4 | 3.101 | −1.3802 |

Liquidity gain is A's mean squared error minus the error after adding liquidity variables. At five seconds the gain on the larger sample was about 26% smaller than on common paths. In the 199 excluded cases, 44.7% of moves were flat compared with 12.0% among retained cases. At thirty seconds only two additional paths were flat. The effects of filtering depend on the horizon. Overlapping paths share interruptions, so the counts cannot be treated as independent events.

At five seconds the combined Coinbase MSE was 2.6156 bp² for prices and 2.5956 with liquidity. No change (2.5649) and the three-venue imbalance model (2.5037) both had smaller errors. The apparent benefit over A does not clear those alternatives.

This sensitivity check concerns **the Coinbase target in development**. An observed five-second Coinbase change cannot recover a missing change in the three-venue median. All reported evaluation losses use the prespecified common filter. At decision time the interruption is still unknown. A trading simulation must attempt each eligible action even when a subsequent loss is unobservable.

The [three-venue endpoint calculation](median-bounds.md) uses different information. All three quotes were visible at 151 of the 199 interrupted endpoints. At the remaining 48 the two surviving quotes bound the median. Across those possible completions the five-second gain from adding liquidity to A is about 0.01799–0.02121 bp² for all 3,272 in-range forecasts. This is about 22–34% smaller than on the original 3,073. It remains below the imbalance control in forecast quality. The tiny tree augmentation difference changes sign when the 151 known endpoints enter the calculation. These development ranges concern missing observations only and give no confidence level.

The [aggregate record](../benchmarks/v2/first/development-clock.json) gives both targets' passage bins using a volatility split at 0.127594 log bp. The passage threshold is one log bp. Among 1,639 low-variation and 1,638 high-variation input histories, 105 and 211 median changes respectively reached an absolute log bp by the next second. Unresolved counts were 239 and 161. Over the full 5,400 ticks we checked the Coinbase and Kraken books for bounded, recent origins before any inventory, depth or fill constraints. At 72 ticks we lacked both required bounds or a usable book, and at 265 ticks the largest possible separation exceeded 500 ms. The other 5,063 passed this clock screen. This is a necessary condition for the route simulation, not a count of opportunities.

## Redundancy and the support for interactions

An instrument can move on two venues in the same direction without a shared information event. On 5,018 six-mark histories the contemporaneous associations were as follows. The pressure code combines signed changes in displayed queues and aggressive trades relative to depth. A single order can affect both components. Equality can reflect common neutral states. The correlations of the ternary pressure codes were 0.478, 0.467 and 0.439 in table order.

| Venue pair | One-second return correlation | Five-level imbalance correlation | Quote-flow correlation | Pressure codes equal |
|---|---:|---:|---:|---:|
| Coinbase and Bitstamp | 0.852 | 0.326 | 0.499 | 2,921 |
| Coinbase and Kraken | 0.584 | 0.443 | 0.321 | 2,798 |
| Kraken and Bitstamp | 0.554 | 0.252 | 0.321 | 2,765 |

Each fitted five-second sign table has 54 possible context and two-source combinations and 162 cells including outcome. Each table uses 4,778 complete paths including the initial count warmup. The two views are P (prices) and M (market activity). All 54 combinations occurred in each table. The minimum outcome-cell count is zero in all six.

| Target | Down / flat / up | Flat share | Minimum context P / M | Contexts below five P / M | Empty outcome cells P / M |
|---|---|---:|---:|---:|---:|
| Coinbase | 2,159 / 420 / 2,199 | 8.8% | 1 / 8 | 9 / 0 | 20 / 6 |
| Kraken | 1,470 / 1,771 / 1,537 | 37.1% | 2 / 5 | 3 / 0 | 7 / 2 |
| Bitstamp | 2,003 / 813 / 1,962 | 17.0% | 1 / 7 | 5 / 0 | 18 / 6 |

The [fitted support counts](../benchmarks/v2/first/development.json) at one and thirty seconds also cover all 54 combinations in each view. Each table still has at least one empty outcome cell. Each row's denominator is the number of usable development paths for that horizon, before the downstream exclusion.

| Seconds | Target | Paths | Flat | Minimum context P / M | Contexts below five P / M | Empty outcome cells P / M |
|---|---|---:|---:|---:|---:|---:|
| 1 | Coinbase | 4,966 | 2,420 | 1 / 8 | 9 / 0 | 16 / 1 |
| 1 | Kraken | 4,966 | 3,825 | 2 / 5 | 3 / 0 | 15 / 11 |
| 1 | Bitstamp | 4,966 | 2,848 | 1 / 7 | 5 / 0 | 13 / 1 |
| 30 | Coinbase | 3,868 | 4 | 1 / 5 | 9 / 0 | 56 / 50 |
| 30 | Kraken | 3,868 | 123 | 2 / 4 | 7 / 2 | 32 / 27 |
| 30 | Bitstamp | 3,868 | 23 | 1 / 6 | 8 / 0 | 49 / 40 |

The corresponding consensus had 2,471 flat paths at one second, 521 at five and 11 at thirty. These counts concern the forecast benchmark. The individual tables estimate venue-specific directional laws.

For training row $t$, the geometry and tensor features use expanding counts from $s$ with $s+h<t$. Downstream fitting excludes the first 300 scheduled seconds. At second 300 the [training reconstruction](../benchmarks/v2/first/development-columns.json) found 278 complete five-second paths strictly mature across 54 combinations and 162 cells per table. The other five of the 283 earlier eligible decisions had outcomes at or after that cutoff. Early rows use sparser tables with more influential smoothing. Only subsequent predictions use the full frozen tables, so the feature distribution can shift between training and evaluation. Uneven flat rates and empty cells matter. In the [planted-signal controls](v2-synthetic.md), smoothing and centering could produce nonzero coordinates without a genuine interaction.

A separate [delivery comparison](receipt-overlap.md) found a second risk. Of 30,000 HTTP row deliveries, 26,207 repeated previously delivered IDs. The 2,739 interior IDs observed over both HTTP and WebSocket agreed on price, size and maker side, even though 1,305 differed by one microsecond in their reported times. Under a three-second poll schedule the median first arrival over WebSocket was 3.985 seconds earlier. The [delivery deadline check](delivery-deadlines.md) shows why both identity and local time matter. One second after the first matching copy, only 93 of the 2,739 pairs were available through both paths. Last-trade prices differed for 140.536 of 150 elapsed seconds. Their median absolute difference over time was 0.925 bp. These were past trades on one exchange. A second delivery can help detect an error or cover an outage while still describing just one trade.

## What changes between models?

The [four-cell experiment](../experiments/information-protocol.md) uses standardized ridge with an unpenalized intercept. The [amendment](../experiments/v2-amendment.md) removes whitening. Price inputs P include 15 one-second returns, three deviations from the median and six codes for price sign and local context. The M group supplies 63 additional book, flow, trade, time and pressure fields across three venues. Each encoding has a G block of 21 conditional-law summaries (KL, changes in directional balance and flat probability, and Hellinger distance) and a T block of six contrasts of centered log counts across the two sources and target outcome. The six Wasserstein distances use the two sides of all three pairs of ten-level books. See [feature construction](../src/gte_ade/v2/value.py) and [the mathematical specification](v2-math.md).

| Procedure | Ordinary fields | Added blocks | Candidate columns before removal |
|---|---|---|---:|
| A | P | None | 24 |
| B | P | Price G and T | 51 |
| C | P and M | None | 87 |
| D | P and M | Price and market G and T | 141 |
| Ordinary ridge | P without the six price codes, plus M | None | 81 |
| Full GTE | Same as ordinary ridge | Market G and T plus six Wasserstein distances | 114 |
| Imbalance | Five-level imbalance at each venue | None | 3 |

These counts exclude the intercept. They describe supplied columns before projection and duplicate removal. They do not measure effective degrees of freedom. Ridge differs from C in the price codes. The full procedure differs from D in those codes, the omission of price G and T, and extra book-shape information. D adds 54 columns to C while B adds 27 to A. This asymmetry makes the interaction sensitive to the variance cost of fitting the additional coefficients.

Price codes matter. A and C can subtract a price symbol from its context to isolate the indicator that a venue is at or above the median. C can also subtract that symbol from the market context to isolate the sign of imbalance. The ordinary 81-column ridge omits the price symbol. A lone linear slope on a ternary code still cannot generally encode whether a change was flat. A performance gain from a nonlinear main effect would be compatible with no interaction between the two sources.

For the final five-second median fit, projection left 85.75% of the standardized sum of squares in B's geometry block and 71.93% in its subsequent interaction block. D retained 75.31% and 76.04%. Full GTE retained 63.83% in its 27-column geometry block, including six Wasserstein distances, and 87.00% in its subsequent interaction block. All candidate added columns survived the sequential independence screen on these training rows. Early training encodings change as counts grow, unlike the frozen table at prediction time. Noise and changing counts can leave large residuals even when a feature is unhelpful.

Let $L_i$ denote mean squared error of method $i$ on a common sample. For a given intervention, positive control-minus-candidate differences favor it. The data comparisons are $L_A-L_C$ and $L_B-L_D$. The representation comparisons are $L_A-L_B$ and $L_C-L_D$. The interaction $(L_C-L_D)-(L_A-L_B)=(L_B-L_D)-(L_A-L_C)$ measures how much more the representation helps with rich inputs. It can be positive when both representation gains are negative.

## Development benchmark and evaluation budget

The [development report](../benchmarks/v2/first/development.json) gives the complete training folds and candidate list. These are mean squared errors (MSE, bp²) for the five-second change in the three-venue median log midquote. Lower is better. They inform comparison selection and power. They do not constitute the held-out evidence.

| Interval | Matched | A prices | B prices encoded | C enriched | D enriched encoded | Imbalance | No change |
|---|---:|---:|---:|---:|---:|---:|---:|
| First fold | 822 | 2.1881 | 2.3090 | 2.5377 | 2.7134 | 1.9919 | 2.0153 |
| Second | 790 | 4.2764 | 4.3441 | 4.2946 | 4.3690 | 4.2704 | 4.3802 |
| Third | 735 | 1.7322 | 1.7611 | 1.7968 | 1.8362 | 1.7141 | 1.7931 |
| Fourth | 726 | 2.0892 | 2.0892 | 2.0808 | 2.1142 | 1.9605 | 2.1606 |
| Pooled | 3,073 | 2.5925 | 2.6492 | 2.7042 | 2.7877 | 2.5038 | 2.6044 |

Adding depth to A reduced development error to 2.5652. Adding quote activity took it to 2.5941. Adding trade and combined pressure fields gave C. Starting from C, removing the non-price contribution of Coinbase gave 2.6236, Kraken 2.6898 and Bitstamp 2.6000. Removing trades gave 2.5941, removing quotes 2.6582 and removing depth 2.7094. These omissions keep all reference prices. They estimate the performance of a particular feature set, fit and observation rule.

The following pooled MSEs in bp² use the matched counts above. The ordinary reference was chosen on development consensus MSE separately at each horizon. Its identity is carried over for the Coinbase column comparisons. The full procedure adds G and T to ordinary ridge and includes book-distribution distances omitted from B and D.

| Target | Seconds | A | B | C | D | No change | Reference | Reference MSE | Ridge | Full |
|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|
| Consensus | 1 | 0.3550 | 0.3645 | 0.3604 | 0.3787 | 0.3901 | Boosted trees | 0.3579 | 0.3589 | 0.3724 |
| Consensus | 5 | 2.5925 | 2.6492 | 2.7042 | 2.7877 | 2.6044 | Imbalance | 2.5038 | 2.6823 | 2.7703 |
| Consensus | 30 | 16.2996 | 16.9295 | 18.8798 | 19.8522 | 16.3732 | No change | 16.3732 | 18.7144 | 19.4925 |
| Coinbase | 1 | 0.4186 | 0.4297 | 0.4263 | 0.4434 | 0.4277 | Boosted trees | 0.4141 | 0.4253 | 0.4345 |
| Coinbase | 5 | 2.7524 | 2.8144 | 2.8659 | 2.9658 | 2.6979 | Imbalance | 2.6346 | 2.8444 | 2.9347 |
| Coinbase | 30 | 16.4853 | 17.1296 | 19.1425 | 20.1584 | 16.4397 | No change | 16.4397 | 18.9680 | 19.7391 |

B lost to A, D to C, C to A, D to B and full to ridge in every pooled target-horizon row. On five-second consensus the depth step helped. Quote activity erased that gain and the final trade and pressure group increased error further. Dropping any single venue’s non-price fields reduced error relative to C. This pattern suggests testing the simpler depth contribution on fresh data. It cannot show whether the fields would help a different model.

There is a specific variance risk. At five seconds 1,417, 2,239, 3,032 and 3,768 rows enter the four training sets. The final fit uses 4,495. With the fixed sum-of-squares penalty 10, a standardized isolated column shrinks by a factor $n/(n+10)$, roughly 0.993 to 0.998. Small singular directions can shrink much more. Additional inputs can lose to a narrower model through estimation noise even when they contain useful information. Differences between A and C or B and D cannot separate this cost from the input benefit. The comparison preserves that tradeoff. A future study could use a nested training-only choice of regularization.

At the 360 scheduled ten-second directional decisions, all 26 models had the same 333 eligible inputs. **None** crossed the fixed hurdle of one spread plus 22 bp. The largest absolute Coinbase forecast on these slots was 3.9043 bp. The imbalance model's root mean square forecast was 0.3251 bp. This rule may have little power to distinguish the economic value of sources even if predictive losses differ.

## How much evidence can one window provide?

Let $M_t$ be the complete-path mask and $d_t$ the paired loss difference. The [power calculation](v2-statistics.md) works per **scheduled** second. With $T_0=3600$, $\pi=\sum M_t/T_0$ and $\bar d$ the observed mean, use $Z_t=M_t(d_t-\bar d)/\pi$, zero on missing rows. Take $V$ as the larger of the average $Z_t^2$ and its Bartlett long-run estimate at bandwidth 120. For $m$ tests let $q=\Phi^{-1}(0.8)-\Phi^{-1}(0.05/(2m))$. The approximate detectable effect over $T$ seconds is $q\sqrt{V/T}$. Required duration for effect $\delta$ rounds $V(q/\delta)^2$ up to complete 120-second blocks with a ten-active-block floor. Coverage is already in $V$.

The 3,073 matched decisions give an estimated 2,489 effective observations for the ridge versus full difference. The original 18-test calculation gives 28,560 scheduled seconds for a 1% effect. Rounding to a half-hour and adding the specified allowance gives **30,600 seconds**. The [later-window design](../experiments/v2-repeat.md) keeps that duration and the original fit.

| Gain | Original family size | Seconds for 1% | Seconds under 23 | Detectable at 30,600 s under 23, bp² | % of reference |
|---|---:|---:|---:|---:|---:|
| Ridge minus full | 18 | 28,560 | 29,760 | 0.02641 | 0.984 |
| A minus C | 5 | 350,400 | 458,040 | 0.10030 | 3.869 |
| B minus D | 5 | 364,080 | 475,920 | 0.10223 | 3.943 |
| A minus B | 5 | 28,680 | 37,560 | 0.02869 | 1.107 |
| C minus D | 5 | 32,040 | 41,880 | 0.03160 | 1.169 |
| Interaction | 5 | 15,120 | 19,680 | 0.02076 | 0.801 |

The variability of the paired differences drives the large discrepancies in required duration. Below, $\gamma_0$ is the mean of $Z_t^2$, $L$ the Bartlett estimate and $V$ the larger of the two. Effective count is $3073\gamma_0/V$ rounded to the nearest second. It is a planning diagnostic.

| Gain | Mean, bp² | $\gamma_0$ | $L$ | $V$ | Effective count |
|---|---:|---:|---:|---:|---:|
| Ridge minus full | −0.0880 | 1.1323 | 1.3978 | 1.3978 | 2,489 |
| A minus C | −0.1117 | 17.0545 | 20.1652 | 20.1652 | 2,599 |
| B minus D | −0.1385 | 15.0904 | 20.9504 | 20.9504 | 2,213 |
| A minus B | −0.0567 | 1.1919 | 1.6500 | 1.6500 | 2,220 |
| C minus D | −0.0835 | 1.6715 | 2.0016 | 2.0016 | 2,566 |
| Interaction | −0.0268 | 0.8643 | 0.7101 | 0.8643 | 3,073 |

All six development means were negative. The data comparisons have much larger variances even before the lag correction. The interaction reached the variance floor. The gate has its own 1% point-improvement requirement plus adjusted comparisons against ordinary ridge, no change and the chosen comparator. For a true 1% gain with a fixed reference and symmetric sampling errors, roughly half the point estimates would clear that hurdle. The 80% target concerns significance for one contrast and says little about the probability of passing the whole rule.

The 1% reference is ordinary ridge for the full procedure, C for C minus D and A for the other four contrasts. The two data comparisons would detect approximately 0.08773 and 0.08942 bp² at the five-test cutoff. Joint attribution requires the stricter 23-test family. For data this implies about 5.30 and 5.51 **days per window** to detect 1% under similar conditions. The fixed study is too short for those small effects. With 4,999 resamples the Monte Carlo standard error near the first Holm cutoff of 0.05/23 is approximately 0.00066. Borderline decisions are unstable.

These estimates address one comparison at a conservative cutoff. They assume comparable activity and dependence. The no-change MSE ranged from 1.7931 to 4.3802 across the four folds. Marginal residual intervals from development can therefore have different coverage at another time. Between the first and last folds A minus C moved from −0.3496 to +0.0084 bp², A minus B from −0.1210 to nearly zero, C minus D from −0.1757 to −0.0334 and ridge minus full from −0.2225 to about −0.0068. Pooling expanding fits combines changes in training precision with market variation, so the variance may transfer poorly to a frozen fit. A null result alone cannot establish equivalence or exclude smaller gains.

The [liquidity-only planning calculation](liquidity-service.md) concerns the first step in the measurement sequence. Its estimated duration at 120 seconds is 45,840 scheduled seconds for one comparison, rising to 89,160 at the 23-comparison cutoff. These are conditional development estimates for the contents of one group. The timing of even a small number of missed forecasts can change its usefulness at the desk.

## Local processing time

On the [one-row replay](decision-time.md), the median time from a prepared whole-second frame to all 52 five-second forecasts was 12.50 ms, with a maximum of 36.41 ms across 3,277 eligible development rows. The signs of all 170,404 forecasts agreed with the batch run. Both calculations use the same normalized observations. The delay to receive and prepare those observations and the time for any order to reach a market remain unmeasured.

## Recheck the measurements

Run `python3 -m experiments.quality_brief` with Python 3.12 or later from the repository root. It uses the public development and overlap aggregates to check record links, counts, timing denominators and the weighted losses across disjoint groups. The [interactive view](https://geometric-tensor-economics.vercel.app/information/#measurement) reads the same summaries. These checks cannot recover the original measurements or validate timing against an independent observer.

With the original private development recording and sealed runtime, use `uv run --locked python -m experiments.training_columns --run first --check` and `uv run --locked python -m experiments.development_clock --run first --check`. Each command rebuilds the relevant quantities without opening an evaluation recording. The [two-delivery guide](delivery-deadlines.md) covers the separate control and its independent recount.

## Methodological context

[Hasbrouck](https://doi.org/10.1111/j.1540-6261.1995.tb04054.x) studies common price discovery across venues. [Cont, Kukanov and Stoikov](https://doi.org/10.1093/jjfinec/nbt003) motivate order-flow measurement. [Albers and coauthors](https://doi.org/10.1080/1350486X.2022.2080083) examine Bitcoin fragmentation and cross-impact. [Cristian](https://doi.org/10.1007/BF01784024) provides background on clock synchronization. Here the probe yields a conditional interval, with no symmetry assumption. [Diebold and Mariano](https://doi.org/10.1080/07350015.1995.10524599) motivate paired loss comparisons. Our analysis conditions on fixed fitted rules. [Giacomini and White](https://doi.org/10.1111/j.1468-0262.2006.00718.x) study conditional predictive ability with limited estimation memory. Their theory cannot be presumed to validate pooling expanding training folds. [West](https://doi.org/10.2307/2171956) and [Clark and West](https://doi.org/10.1016/j.jeconom.2006.05.023) discuss estimation effects. For planning we use a Bartlett long-run variance estimate following [Newey and West](https://doi.org/10.2307/1913610). Our paired resampling uses contiguous blocks in the tradition of [Künsch](https://doi.org/10.1214/aos/1176347265), with circular wrapping following [Politis and Romano](https://statistics.stanford.edu/technical-reports/circular-block-resampling-procedure-stationary-data) (1992), “A Circular Block-Resampling Procedure for Stationary Data,” in *Exploring the Limits of Bootstrap*, pp. 263–270, and [Holm](https://www.jstor.org/stable/4615733) adjustment. The assumptions behind these tools can fail on a single nonstationary day.

## What to acquire next

1. **Measure missing observations directly.** Record a second receiver with an independent network path and clock discipline. Join exact venue and trade identities, record how often either copy arrives first and identify periods with only one usable copy. Preserve outages and the first usable version. A common upstream gap can affect both.
2. **Test one source at a time across sessions.** Reserve disjoint sessions covering quiet and active hours. Size a new study on the data contrast itself. Compare a realistic fallback to price-only service during feed outages. A second receiver makes that comparison observable more often. State an economically relevant precision target before collecting the new evaluation.
3. **Identify original events.** Timestamp status notices and revisions by observed receipt and use verified source IDs. [The notice test](v2-news.md) matched some records from the same publisher on two paths. It did not observe when traders saw them. A price jump supplies no event ID.
4. **Measure costs separately.** Add actual subscription terms, a processing-time distribution, venue fee tiers, quote precision, queue and fill evidence, inventory transfers and shortfall. Until those are measured, assign no dollar value to the feed. Keep all order evaluation in simulation.
5. **Extend to equities on their own clock.** The [daily industry portfolio test](../benchmarks/industries/README.md) does not represent a common tradable asset. Start with filings and versioned consensus expectations, first usable receipt, security membership and corporate actions known on that date. Test a new source against the same baseline and event windows. Only then compare options, credit, transcripts, flows or supply-chain data.
