# Can the estimator recover a known delayed interaction?

The [synthetic experiment](../experiments/v2_synthetic.py) checks the forecasting code against five known processes. The tensor recovered the planted joint effect. It also produced nonzero coordinates in processes with **no true joint effect**. Those coordinates failed to improve mean forecast error when a single source determined the conditional response or when the response was independent of both sources.

## Versions

The [initial report](../benchmarks/v2/synthetic-initial.json) preserves the original three scenarios and the estimator that whitened added features after residualizing them. Its SHA-256 digest is `8b9afdf278e9169839171679ebb36ed494bf9a9af5823eafb72feff54b7da407`. Whitening scaled weak residual directions by inverse singular values and prevented ridge from applying stronger shrinkage to those directions.

All tables below use the [revised report](../benchmarks/v2/synthetic.json). It reruns the original three scenarios on the same random paths with unwhitened residuals, then adds two stress tests. For example, the joint-sign MSE of the augmented trees changed from 0.3773 to 0.3812 bp². The estimator change follows the regularization argument in [the prediction specification](v2-predict.md). All simulations are separate from the market study.

## Construction

Three artificial venues operate on a one-second clock. The first decision falls at second 6. Decisions repeat every six seconds. This spacing keeps the five-second responses disjoint. The simulation preserves the intervening rows as unavailable for estimation. Let $A,B$ be the current messages from venues 1 and 2. Venue 0 has its own independent fair sign. A separate sign $E$ is negative with probability 0.1.

At each decision, each venue's current log price changes independently by $-1,0$ or $+1$ basis point with equal probabilities. Its quote imbalance is independently uniform on $[-1,1]$. Each venue then stays flat through the next four seconds. At second five venues 1 and 2 make independent fair signed moves of one basis point. Venue 0 moves by $Y$ basis points.

For the three original scenarios, $A$ and $B$ are independent fair signs. For the two stress tests, $A$ takes values $-1,0,+1$ with probabilities $(0.1,0.8,0.1)$. With probability 0.95, $B$ copies $A$. Otherwise it draws independently from the same ternary law. The population correlation is 0.95, and all nine message pairs have positive probability. Each pair of opposite signs has probability 0.0005. All pulses are independent across time.

| Mechanism | Five-second response of venue 0 | Conditional mean | Oracle MSE (bp²) |
|---|---|---:|---:|
| Independent | Fair sign independent of all messages | $0$ | 1 |
| Leader | $A E$ | $0.8 A$ | 0.36 |
| Joint sign (XOR) | $A B E$ | $0.8 A B$ | 0.36 |
| Correlated main effect | Flat with probability 0.1. Otherwise $A E$ for active $A$, and a fair sign when $A=0$. | $0.72 A$ | 0.79632 |
| Rare flat | Flat with probability 0.005. Otherwise a fair sign. The response is independent of both messages. | $0$ | 0.995 |

The probability of a flat response in each stress test is independent of the inputs. The oracle MSE equals $E[Y^2]-E[E[Y\mid A,B]^2]$. For example, the correlated main effect gives $0.9-0.2(0.72)^2$. Under XOR, both $P(Y=1\mid A)$ and $P(Y=1\mid B)$ equal $1/2$. The product alone tells the observer which sign has probability 0.9. The associated information gain is $\log 2+0.9\log 0.9+0.1\log 0.1\approx0.3681$ nats. Under the correlated main effect, $B$ is informative in isolation but adds no information once $A$ is known. Both stress tests have a positive conditional law with zero population three-way log-linear interaction.

## What the models see

* All estimators receive the same schedule. The ordinary regression features include the three message codes (sign plus one), imbalances, six-state contexts formed by the current return sign and the sign of imbalance, and five one-second returns up to and including each decision for each venue.
* [The conditional estimator](../src/gte_ade/v2/information.py) fits the same smoothed laws and centered interaction tensor as in V2. G contains each source's conditional KL divergence, the change in up-minus-down probability and the change in flat probability relative to the target's own law. For each of the three targets it also contains a Hellinger distance between the two single-source laws. The distributional distance matrix has zero columns because there are no books. T contains the contractions of the three-way log-count interaction.
* [The forecasting module](../src/gte_ade/v2/predict.py) uses fixed settings and training-only transformations. The simulation slices the path at the training cutoff before computing training changes. All models forecast the same later pulses, with no refitting on the test sample.
* Each synthetic run uses 2,400 training and 1,200 subsequent test pulses. This retains the initial simulation schedule, including early law estimates. The market study separately excludes the first 300 elapsed seconds from second-stage training. Seeds 1729 through 1736 align the draws within the three original scenarios and within the two stress tests. Each scenario receives its own fit. A separate exploratory comparator gives ordinary ridge the product $A B$ as one more column. That comparator uses knowledge of the simulated mechanism.

The forecast target here is the change at venue 0. Future consensus, quotes, trading costs and fill rules are outside this exercise. Recovering a strong simulated signal cannot determine the market experiment's statistical power or establish trading alpha.

## Revised forecast errors

The table gives the mean of the eight test MSEs in bp². The report includes the per-seed results, paired loss changes, remaining baseline errors and sample standard deviations across seeds.

| Forecast | Independent | Leader | Joint sign | Correlated main | Rare flat |
|---|---:|---:|---:|---:|---:|
| No change | 1.0000 | 1.0000 | 1.0000 | 0.9035 | 0.9947 |
| Ordinary ridge | 1.0045 | 0.3746 | 1.0057 | 0.8092 | 0.9992 |
| Ridge + G | 1.0059 | 0.3751 | 1.0176 | 0.8117 | 1.0019 |
| Ridge + T | 1.0060 | 0.3751 | 0.3791 | 0.8110 | 1.0022 |
| Ridge + G + T | 1.0066 | 0.3754 | 0.3790 | 0.8136 | 1.0038 |
| Ordinary trees | 1.0169 | 0.3792 | 0.7841 | 0.8186 | 1.0115 |
| Trees + G + T | 1.0145 | 0.3810 | 0.3812 | 0.8218 | 1.0091 |
| Ridge + explicit product | 1.0049 | 0.3746 | 0.3736 | 0.8093 | 0.9999 |

On the planted joint sign, adding G alone increased ridge MSE by 0.0120 bp² after removing whitening. We followed up with [input deletions](../experiments/support_check.py) on the **same** test paths, after inspecting these synthetic results. Positive entries below mean an increase in MSE. Each number is the eight-seed mean for ridge with G minus ordinary ridge. No market model changed.

| Regression rows excluded | Hellinger features | Independent | Joint sign |
|---|---|---:|---:|
| None | All three | 0.00146 | 0.01195 |
| None | Omitted | 0.00186 | 0.00252 |
| First 300 seconds | All three | 0.00199 | 0.01350 |
| First 300 seconds | Omitted | 0.00226 | 0.00284 |

The exclusion removes 49 pulses at seconds 6 through 294 from downstream fitting. Their counts remain available as history. Overall, removing the Hellinger columns mattered more than delaying regression in the joint-sign example. This comparison cannot isolate an effect of scaling. With T already present the mean change from G on all joint-sign rows was −0.00009 bp². The [per-seed diagnostic](../benchmarks/v2/synthetic-support.json) reports all four fits. The planted interaction was balanced and strong, without flats or main effects. Recovery of weak interactions mixed with dominant main effects remains untested.

~~~sh
uv run --locked python -m experiments.support_check
~~~

For independent outcomes, no change had lower mean error than every fitted forecast. Ordinary ridge could already extract the leader. When the interaction was planted, giving ridge the known product directly achieved slightly lower mean error than the learned tensor. In all 40 runs, substituting exact copies of ordinary columns for G and T produced zero added rank and a maximum forecast change of 0 bp.

| Contribution of T given G | Independent | Leader | Joint sign | Correlated main | Rare flat |
|---|---:|---:|---:|---:|---:|
| Mean decrease in MSE (bp²) | −0.00073 | −0.00034 | 0.63866 | −0.00193 | −0.00185 |
| Sample SD (bp²) | 0.00103 | 0.00091 | 0.02136 | 0.00173 | 0.00413 |
| Seeds with lower MSE after adding T | 2/8 | 3/8 | 8/8 | 1/8 | 3/8 |

The difference equals the loss of ridge + G minus the loss of ridge + G + T on each seed before averaging. A single favorable seed can give a misleading impression. Eight seeds provide a descriptive check and cannot establish a false-positive rate for the market test.

## Sparse observations and apparent interactions

Training occupancy is counted before adding half-counts. Target 0 has 54 context and message-pair combinations $(z,a,b)$ and 162 cells $(z,a,b,y)$. The rows below average the per-seed occupancy statistics and the root mean square of the frozen interaction coordinates over 1,200 test inputs.

| Diagnostic | Correlated main | Rare flat |
|---|---:|---:|
| Minimum training count per combination in every run | 0 | 0 |
| Combinations with zero training observations | 14.125 | 14.125 |
| Combinations with one training observation | 10.375 | 10.375 |
| Empty cells including the outcome | 80.875 | 90.000 |
| Flat training outcomes | 241.000 | 12.125 |
| Occupied combinations with no flat outcome | 18.375 | 32.250 |
| Test rows with an unseen combination | 4.250 | 4.250 |
| Test rows with fewer than five training observations for the combination | 20.625 | 20.625 |
| RMS flat coordinate | 0.392 | 1.452 |
| RMS directional coordinate | 0.413 | 0.366 |

Both stress tests produced substantial fitted interaction coordinates even though the true conditional distribution has none. The three original binary scenarios also have 30 empty combinations per run. Those correspond to impossible neutral source messages and account for zero test rows. In the ternary scenarios, genuinely possible pairs can go unseen.

Empty combinations can still change the value at **observed** combinations. Mean test root mean squares across the eight runs were as follows.

| Coordinate | Independent | Leader | Joint sign | Correlated main | Rare flat |
|---|---:|---:|---:|---:|---:|
| Flat | 0.343 | 0.310 | 0.310 | 0.392 | 1.452 |
| Direction | 0.111 | 0.759 | 2.201 | 0.413 | 0.366 |

For the leader, conditional up versus down log odds approach $a\log 9$ for the four observed sign pairs. The half-count gives zero log odds to the empty neutral row and column. Uniform centering over all three values of $B$ subtracts $(2/3)a\log 9$. The average over $A$ is zero. The remaining directional coordinate approaches $a(\log 9)/3$ even though $B$ adds no information. This artifact survives arbitrary increases in data volume with the same support. The deterministic check with precisely 9 correct signs per error gives 0.6153 at the positive corner with ten observations per occupied pair, and 0.7324 with ten million. Centering the same table over the two possible values per message gives zero to numerical precision. Excluding impossible levels requires knowledge of the support. An unobserved market state could still be possible.

Two deterministic examples in the report isolate the effect of smoothing. Let $C$ subtract the uniform mean along each of the two message axes and the outcome axis, and write $\widehat\Gamma=C\log(N+0.5)$. The flat coordinate is the middle outcome and the directional coordinate is the up value minus the down value.

1. Give one context the message-pair counts $[[40,2,0],[2,800,2],[0,2,40]]$. Split every observed count equally between down and up with no flat outcomes. Uniform centering along the outcome axis gives the flat value $-(2/3)\log(n_{ab}+1)$ before centering along the message axes, where $n_{ab}$ is the message-pair count. After centering, the neutral-pair flat coordinate is −1.8801 even though all observed pairs have the same sign distribution. All directional coordinates are zero. Adding just one up observation at an empty opposite-sign corner shifts the neutral directional coordinate by $\log(3)/9=0.1221$. The two message-axis means each give the opposite corner a factor of $-1/3$.
2. Give the pairs counts $[[100,10,10],[10,800,10],[10,10,100]]$. Within every ten observations the counts of down, flat and up are $(8,1,1)$, $(4,2,4)$ or $(1,1,8)$ according to $A$ alone. Every cell is positive and $\log N$ separates into a pair count term and a response term depending on $A$ alone. Its centered three-way component vanishes up to roundoff. Adding half-counts increases the maximum absolute entry of the centered three-way array to 0.0822 before contracting the response axis. Differential smoothing can convert a single-source effect into an apparent joint one.

## Direction, timing and a second smoothing pitfall

The log score measures the mean log likelihood ratio of the fitted source-conditioned sign law to the fitted own-context law, evaluated on future test outcomes. A negative value is possible. The following values are means in nats.

| Messages and response | Independent | Leader | Joint sign | Correlated main | Rare flat |
|---|---:|---:|---:|---:|---:|
| 1 → 0, five seconds | 0.0017 | 0.3613 | 0.0017 | 0.0590 | −0.0026 |
| 2 → 0, five seconds | 0.0033 | 0.0023 | 0.0029 | 0.0504 | −0.0024 |
| 0 → 1, five seconds | 0.0025 | 0.0025 | 0.0025 | 0.0025 | 0.0025 |
| (1, 2) → 0, five seconds | 0.0030 | 0.3611 | 0.3618 | 0.0527 | −0.0043 |
| Previous pulse's pair → 0, five seconds | 0.0018 | 0.0023 | 0.0020 | −0.0054 | −0.0056 |
| (1, 2) → 0, one second | 0.0121 | 0.0121 | 0.0121 | 0.0052 | 0.0052 |
| Previous pulse's pair → 0, one second | 0.0121 | 0.0121 | 0.0121 | 0.0044 | 0.0044 |

The strong gain appears in the planted direction at five seconds. Pairing previous messages with the current response removes that gain. The one-second rows show why **a small positive log-score gain alone does not establish information propagation**. All one-second outcomes are flat. Both the current and the previous message pair yield a positive score even though neither can improve on knowing the outcome is always flat.

To see why, fix one context with $n$ training pulses and a given message pair with $k$ occurrences. Each joint cell gets a half-count. There are three levels per source and three outcomes. The fitted probabilities of a flat move are

$$
\widehat p_{\rm own} = \frac{n+4.5}{n+13.5}, \qquad
\widehat p_{\rm pair} = \frac{k+0.5}{k+1.5}.
$$

The second exceeds the first when $9k>n$. Only four of the nine pairs occur in the binary scenarios, and the ternary pair distribution concentrates on the most frequent cells. Common pairs receive less relative smoothing. A score gain can arise from this difference in regularization. It would be incorrect to interpret the fitted score as an unbiased estimate of conditional mutual information.

## Reproduce

Run from the repository root. The commands generate artificial paths, overwrite only the revised simulation report and make no market requests.

~~~sh
uv run --locked python -m experiments.v2_synthetic
uv run --locked python -m pytest -q tests/test_v2_synthetic.py
~~~

The tests perturb withheld outcomes and future messages independently, check delay, occupancy and smoothing identities, and exercise all five mechanisms with an additional seed. Aggregate checks recompute means and sample standard deviations from every recorded trial. Across platforms, compare numerical results with tolerances because fitted tree splits and floating-point linear algebra can differ.
