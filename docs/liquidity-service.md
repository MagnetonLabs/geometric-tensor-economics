# Does uptime tell us how much the liquidity data are worth?

**Development sensitivity only.** On the original 3,073 paths, using the liquidity forecast reduced five-second mean squared error by 0.02732 bp² relative to price history alone. Having to use the price forecast for just ten particular decisions would erase that gain. The worst single 60-second interruption left a gain of 0.00881 bp² on common paths. Including all in-range endpoints, that floor fell to 0.00060 bp². Missing a few unusually bad forecasts could also make the service look much better. The gain is small compared with its sampling uncertainty.

This exercise changes which of two already formed forecasts reaches a decision maker. It measures no actual forecast delivery failure. A break in raw book collection could change future inputs and affect both forecasts for much longer. Nothing here estimates a fee a desk could afford to pay.

## Fixed comparison

We selected the liquidity step after seeing the development results. A predicts the change in the three-venue median log midquote using price histories. The additional group in the [existing regression](../src/gte_ade/v2/value.py) includes spreads, top and deeper imbalance, quantities, depth distribution summaries and a local context category. Hold the [four development fits](../benchmarks/v2/first/development.json) and both series of predictions fixed. The price-only result is always ready on the included decisions. The desk uses the enriched forecast whenever it arrives on time. Otherwise it uses the same price-only forecast as the control, with no delay.

Let $d_i$ denote squared error with A less squared error with the added group. Positive gain favors the enriched service. For a fixed evaluation set of $n$ decisions and a set $S$ of on-time enriched forecasts, gain per decision is

$$
g(S)=\frac1n\sum_{i\in S}d_i.
$$

Fallback contributes zero to the numerator and **stays in the denominator**. Under a uniform draw of $k$ on-time decisions without replacement, independent of the gains, the expected gain is $k/n$ times the gain with complete delivery. That assumption is strong. Traffic peaks could coincide with large forecast differences in either direction.

For $d_i$ in the [endpoint interval](median-bounds.md) $[l_i,u_i]$, the least possible gain with $k$ on-time forecasts is the sum of the $k$ smallest lower limits divided by $n$. The largest is the sum of the $k$ largest upper limits divided by $n$. Any exchange of a selected larger term for an omitted smaller one can only decrease the sum. Under the unrestricted endpoint model all row-wise extremes are attainable for this fixed horizon. For a **single** on-time set that performs no better than A under **every** completion, use the $k$ smallest upper limits and check whether their sum is nonpositive. This last calculation keeps the set fixed as the missing quotes vary. The extrema allow selection with hindsight. They describe what the delivery rate leaves unknown, without proposing a trading rule.

This use of trimming is related to the broader work on [contamination](https://doi.org/10.2307/2951627) and [sample selection](https://doi.org/10.1111/j.1467-937X.2009.00536.x). Our exercise places misses among a fixed set of predictions. It estimates no causal effect.

## Which misses could change the sign?

Each row below uses the same five-second forecasts. The 3,073 common paths require uninterrupted observations. The larger set restores an additional 151 known and 48 partially observed endpoints. Only the middle column assumes uniform allocation of the misses. The last column gives the **extremes** over all possible assignments of exactly that many misses. Intervening numbers need not all be attainable. The counts 30 and 32 truncate 1% of each denominator to whole decisions. The counts 153 and 163 use 5%. Values in bp² use nearest rounding to five decimals and can be slightly inside the exact extrema. JSON limits are rounded outwards.

| Decision set and missed forecasts | Expected gain for uniform misses | Extremes for arbitrary misses |
|---|---:|---:|
| 3,073, none | 0.02732 | 0.02732 |
| 3,073, one | 0.02731 | 0.02319 to 0.03215 |
| 3,073, 30 | 0.02705 | −0.03161 to 0.08514 |
| 3,073, 153 | 0.02596 | −0.14451 to 0.19352 |
| 3,272, none | 0.01799 to 0.02121 | 0.01799 to 0.02121 |
| 3,272, one | 0.01798 to 0.02120 | 0.01411 to 0.02575 |
| 3,272, 32 | 0.01781 to 0.02100 | −0.03999 to 0.07799 |
| 3,272, 163 | 0.01709 to 0.02015 | −0.15062 to 0.18302 |

* On the common paths, **at least ten** misses are needed to permit any allocation with nonpositive gain. Ten suitably placed misses suffice. The enriched forecast would still reach 99.67% of decisions. Many allocations of ten misses leave a positive gain.
* With 3,272 in-range endpoints, **seven** misses can erase the gain under at least one completion. **Eight** suffice for a single missed set to do so under every completion. These are counts of forecast decisions, not independent price moves. Five-second outcomes from neighboring seconds overlap.
* For a single minute of fallback we tried all 3,541 placements fully inside the 3,600 scheduled seconds, retaining holes in the grid. The minute covered 21 to 60 common decisions and 32 to 60 in-range decisions. The extremes of the overall gain were **0.00881 to 0.04624** and **0.00060 to 0.03897** bp² respectively. The two samples exclude the 323 unavailable input histories and the five endpoints beyond the grid. The windows may cross a fold boundary and include the five tail seconds. Even this illustrative minute can remove 96.6% of the full-delivery lower limit on in-range endpoints.
* We then checked every duration from zero until at least one fully contained interruption erased the gain. The shortest such interruption was **590 scheduled seconds** on common paths. On the extended sample, 81 seconds sufficed for some completion. A single placement of 233 seconds sufficed for every completion and no shorter placement did so. A longer interval need not produce a larger loss. The next forecast can have a negative contribution.

### How large are the extremes relative to a typical miss?

On common paths the best single contribution was +12.70 bp² and the worst was −14.85 bp². These are individual $d_i$ values, before division by $n$. Omitting the 30 best contributions reduces the mean gain by 0.05893 bp². Omitting the 30 worst increases it by 0.05782. Even the one-minute changes are similar in size at −0.01851 and +0.01892. These extremes can arise from a small mean and large realized shocks without the desk being able to predict which decisions will matter.

Let $s_d$ be the population standard deviation of these $n$ differences using divisor $n$. From the uncorrelated planning variance below, $s_d=\sqrt{2.12920\,(3073/3600)}\simeq 1.34815$ bp². For exactly $m$ uniform misses without replacement, the standard deviation of gain over assignments conditional on these outcomes is

$$
\frac{s_d}{n}\sqrt{\frac{m(n-m)}{n-1}}.
$$

It is 0.00239 bp² for 30 misses and 0.00529 for 153. This measures the randomness of a hypothetical allocation on a fixed sample. Variation from collecting a new sample is a different question.

The [processing check](decision-time.md) found no local computation overrun of 250 ms. It began with a prepared frame. We do not know actual end-to-end readiness or how it covaries with these losses. A future service trial should retain both predictions even when one misses the deadline, record first usability and the action taken at the desk, and use a separate outcome observer. Without a shadow prediction recorded after a miss, the full-delivery comparison may itself be missing.

## How long to study this step?

For a future **content** study we applied the existing [planning approximation](v2-statistics.md) to the A minus liquidity loss series on the original 3,600-second clock. It uses only the 3,073 common outcomes. The target reduction is 1% of A's MSE, or 0.025925 bp². The following are scheduled seconds for 80% power at a two-sided 5% error rate divided by the indicated number of comparisons. Durations include the estimated loss of usable paths. One comparison stands for a single prespecified primary question. Five and 23 illustrate the sizes of the information and combined families in the [original experiment](../experiments/v2-amendment.md). Dividing by the family size uses the Bonferroni threshold, equal to the first Holm cutoff. These examples do not add a sixth or twenty-fourth test to those families.

| Bartlett block, seconds | One comparison | Five comparisons | 23 comparisons |
|---|---:|---:|---:|
| 60 | 45,900 | 68,280 | 89,220 |
| 120 | 45,840 | 68,160 | 89,160 |
| 300 | 47,400 | 70,500 | 92,400 |

At 120 seconds the coverage-adjusted [Bartlett long-run variance](https://doi.org/10.2307/1913610) of the influence series was 3.92134 bp⁴, compared with 2.12920 bp⁴ ignoring serial dependence. The approximate standard error was $\sqrt{3.92134/3600}=0.03300$ bp². The observed gain amounts to only 0.83 of these standard errors. The single-comparison minimum detectable effect for this hour was 0.09246 bp². See [Diebold and Mariano](https://doi.org/10.1080/07350015.1995.10524599) and [Giacomini and White](https://doi.org/10.1111/j.1468-0262.2006.00718.x) for related forecast comparisons. The effective count was about 1,669. For a single comparison, 45,840 seconds is **12 hours 44 minutes**. The 23-comparison scenario gives **24 hours 46 minutes**. The earlier estimate of roughly five days concerned a much larger bundle with higher variance. These sensitivity calculations change none of the preassigned windows or test families. They use one hour of validation, cannot estimate across-day variability and do not size the service, execution or profitability tests. A new study needs an independent pilot across the intended operating hours and a fresh commitment before collection.

The 1% target exceeds even the upper full-delivery estimate for the in-range endpoint sample. At the same variance, scaling an unrounded duration by the inverse square of the effect would take roughly 1.49 to 2.08 times as long for effects at the extremes of that range. This is only a scale illustration. The 199 interrupted paths could change both variance and mean. Selection of the step on the same data, large positive and negative contributions and just 30 full two-minute blocks make the estimated precision fragile. A Gaussian approximation can be poor for these losses.

## Verification

The [aggregate](../benchmarks/v2/first/development-service.json) contains all scenarios and the planning inputs. The first two commands need the sealed private development tape. Neither opens a prospective evaluation recording. The public test enumerates all subsets and endpoint extremes on small examples and challenges the checker with changed results.

~~~sh
uv run --locked python -m experiments.liquidity_service --run first --check
uv run --locked python -m experiments.service_check --run first
uv run --locked python -m pytest -q tests/test_liquidity_service.py
~~~

The [main calculation](../experiments/liquidity_service.py) uses rational paired gains, sorted retained sums and running totals. The [second calculation](../experiments/service_check.py) uses a separate receipt calendar, direct squared losses, deletion of missed contributions and explicit outage windows. It evaluates the variance via lag covariances. Both use the same forecasting code. They agreed on the thresholds, extremes, shortest interruptions and all nine durations.
