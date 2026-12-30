# How much can one missing quote change a forecast comparison?

**Development data only.** When we required three uninterrupted books, adding liquidity to price history reduced five-second mean squared error by 0.02732 bp². Restoring the 151 paths with known endpoints cut that gain to 0.02276 bp². Including all 48 remaining in-range paths cuts it further, to **0.01799–0.02121 bp²**. The gain shrinks by at least 0.00611 bp² under every completion. Only the width of the last range, 0.00322 bp², depends on how much the missing quotes could vary. A simple imbalance model has lower error throughout at five seconds. The forecasts and original evaluation remain unchanged.

## What is observed

The [design](../experiments/information-protocol.md) predicts changes in the median of three log midquotes on the receiver’s clock. At each decision we need six valid marks on all venues. For the original score we also require three valid books at each subsequent second through the outcome. An outage partway through the path removes a forecast from that score even if all three venues return by the endpoint. An endpoint comparison asks a narrower question. How well did we forecast the **net change**? It cannot reconstruct an intra-period crossing, event order, arbitrage opportunity or fill.

In the 3,600 scheduled seconds across four development validation folds, 323 lacked eligible input history. The remaining 3,277 forecasts decompose as follows. Each row sums to 3,277.

| Horizon | End past grid | Common path | Gap then three end quotes | Two end quotes | Fewer than two |
|---|---:|---:|---:|---:|---:|
| 1 second | 1 | 3,233 | 0 | 43 | 0 |
| 5 seconds | 5 | 3,073 | 151 | 48 | 0 |
| 30 seconds | 30 | 2,338 | 846 | 63 | 0 |

The 199 interrupted five-second paths comprise 151 with a known endpoint and 48 with one missing end quote. Of the 48, Kraken failed the mark screen 46 times and Bitstamp twice. Coinbase remained observable. The collector logged 5,384 Kraken heartbeats and no Kraken transport gap. Quiet books can fail the age screen even on a live connection. Missing marks alone cannot identify the reason for a pause. Every usable end mark has passed that venue's part of the same timing, completeness and integrity rule. We do not fill an empty second from a later quote.

## What the missing quote could change

Fix one horizon, the fitted forecasts, decision times, surviving marks and all eligibility masks. Allow an arbitrary real log midquote at each missing endpoint, with no cross-time restrictions. This defines a partial identification exercise in the sense of [Manski (2005)](https://doi.org/10.1016/j.ijar.2004.10.006).

With two observed values $l\le u$ the median of $l,u,z$ is $\max(l,\min(u,z))$. It lies between $l$ and $u$ whatever the missing $z$ is. Every point between them is feasible. Subtract the known starting median to get an interval for the outcome $y$. A fully observed endpoint gives a point. With one survivor the change is unrestricted under this model. Any conclusion depends on the surviving marks being the chosen measurements. Agreement of remote clocks and a true efficient price are outside this calculation.

For fixed forecasts $p,q$, subtract the two losses **on the same outcome**.

$$
D(y)=(y-p)^2-(y-q)^2=2(q-p)y+p^2-q^2 .
$$

Thus the extreme gains occur at the two endpoint changes. For the interaction add the slopes and intercepts before taking extrema. Bounding each squared error separately would permit different missing prices for the two methods. At a fixed horizon every decision has a different endpoint. Minimize each row then average, and repeat for the maximum. Under the stated unrestricted completions the two extrema are attainable. They may require different missing quotes from one comparison to the next.

The width for the average of $n$ paired losses equals the sum of $2|q-p|(u-l)/n$ over partially observed endpoints in real arithmetic. The formula gives a practical way to prioritize **verification**. Where the forecasts agree or the two survivors agree, a third measurement cannot change the difference. For liquidity versus A at five seconds, missing Kraken endpoints account for 96.45% of the width and 95.83% of the partial endpoints. That is the share of this evaluation uncertainty removable by verifying those particular quotes. It says nothing about the effect of buying a Kraken feed before a trading decision. The [Lean proofs](../lean/MedianBounds.md) cover the real-valued identities and sharpness.

## Five-second paired losses

All entries are in squared log basis points, rounded to five decimals. Positive values favor the second procedure, except that the interaction measures the change in the representation benefit. The common column uses the original 3,073 paths. The next column also includes the 151 interrupted paths with all three endpoint quotes. The final range includes the remaining 48 and uses 3,272 decisions. **These are ranges over missing outcomes, without sampling confidence levels.** The two samples have different denominators, so the range need not contain the common estimate.

| First procedure → second | Common | All observed ends | All in range |
|---|---:|---:|---:|
| A → A plus liquidity | +0.02732 | +0.02276 | [+0.01799, +0.02121] |
| No change → A plus liquidity | +0.03921 | +0.03260 | [+0.02741, +0.03300] |
| Imbalance → A plus liquidity | −0.06143 | −0.06445 | [−0.06808, −0.06444] |
| A → C | −0.11166 | −0.11487 | [−0.12025, −0.11576] |
| B → D | −0.13845 | −0.13925 | [−0.14446, −0.14000] |
| A → B | −0.05666 | −0.05646 | [−0.05772, −0.05548] |
| C → D | −0.08345 | −0.08084 | [−0.08225, −0.07940] |
| Interaction, (C − D) − (A − B) in MSE | −0.02679 | −0.02438 | [−0.02499, −0.02345] |
| Ordinary ridge → Full GTE | −0.08800 | −0.08615 | [−0.08770, −0.08592] |
| Geometry-only ridge → Full GTE | −0.00977 | −0.00915 | [−0.00982, −0.00905] |
| Tensor-only ridge → Full GTE | −0.07732 | −0.07565 | [−0.07693, −0.07528] |
| Ordinary trees → augmented trees | −0.00070 | +0.00135 | [+0.00032, +0.00251] |
| No change → Full GTE | −0.16583 | −0.17108 | [−0.17801, −0.17026] |
| Imbalance → Full GTE | −0.26647 | −0.26813 | [−0.27316, −0.26804] |

The excluded paths matter in two ways.

* **The gain from liquidity shrinks by about 22–34%.** On the additional 151 outcomes alone it was −0.06992 bp². On the remaining 48 it must lie between about −0.30291 and −0.08346 bp². Restoring these observations never explains away the greater development error of B relative to A or of D relative to C.
* **One small sign reverses.** The tree augmentation looks slightly worse on the common paths and slightly better across the in-range endpoints. It already changes sign after the 151 known outcomes are restored. The tree features also contain book-distribution distances and projected combinations of ordinary predictors. This result cannot isolate tensor value. It gives no reason to change the sealed scoring rule or select a learner.

At one and thirty seconds all 14 comparisons keep their original signs under every completion. Their sizes can still change substantially. At one second the gain of A plus liquidity over no change is 0.04140 bp² on common paths and 0.03984–0.04289 across in-range endpoints. It beats imbalance by 0.01187–0.01440 at that horizon. At thirty seconds A plus liquidity loses to no change by 1.33035 on common paths and 1.40267–1.42245 across in-range endpoints. Full GTE's loss to ordinary ridge falls from 0.77813 to 0.47132–0.48155. The gain from augmenting trees grows from 0.09951 to 0.30586–0.31464.

The 323 input failures and all extrapolations past the end remain outside the calculation. Treating quotes as freely completable gives a conservative range if further joint restrictions are justified. If a missing venue has no meaningful price during an outage, even that interpretation requires a hypothetical quote. Applying a price recorded later, conditioning a live signal on future availability or modifying the original fits would answer different questions.

## Reproduction

The [aggregate](../benchmarks/v2/first/development-bounds.json) contains comparisons for all three horizons and five groups. Each row uses the binary64 starting mark, price scale and rounded differences of the original implementation. The code treats those values and forecast bits as exact rationals for the paired losses, and rounds interval limits outwards to binary64 for JSON. Displayed decimal endpoints above use ordinary nearest rounding. The calculation does not certify a floating-point implementation of the log function.

The two commands below need the original private development tape. They never read an evaluation recording.

~~~sh
uv run --locked python -m experiments.median_bounds --run first --check
uv run --locked python -m experiments.median_check --run first
~~~

The [first implementation](../experiments/median_bounds.py) reproduces the sealed development fit and checks its retained losses. The [second](../experiments/median_check.py) uses a separate receipt calendar and the same fitted rules. It directly substitutes the two extreme candidates in the three-quote median and evaluates the squared losses. The two calculations agreed on all 210 group intervals, including empty groups (14 comparisons, three horizons and five groups). The second calculation requires two surviving marks at every eligible endpoint. It checks the specified loss pairs, without refitting an independent forecasting model. Neither can authenticate the original messages. The [tests](../tests/test_median_bounds.py) work without the private tape.
