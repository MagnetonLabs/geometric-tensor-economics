# Measuring incremental forecast value

[`gte_ade.v2.statistics`](../src/gte_ade/v2/statistics.py) operates on one slot per scheduled second. Supply a one-dimensional vector on the **same receipt-time grid** for each forecast, outcome and control. Keep unavailable slots as `NaN` or masked values. Removing a feed outage would turn observations minutes apart into adjacent observations. The caller must enforce clock quality, target maturity, chronological splits, purges and common eligibility. These routines only see positions in an array.

## Paired loss tests

For each prespecified horizon and comparison, define the difference

$$
d_t=(y_t-\hat y_{\rm control,t})^2-(y_t-\hat y_{\rm candidate,t})^2 .
$$

Here the outcome and forecasts are in basis points, so a positive average difference means lower candidate MSE in squared basis points. The estimand is the expected difference **conditional on both forecasts and the outcome being observable**. Compare like observations within each contrast. Use a common eligibility mask across comparisons if ranking several models. Missingness during volatile periods can change this estimand.

```python
from gte_ade.v2.statistics import paired

# Each input array spans the entire evaluation clock, including missing slots.
panel = {
    key: (y - baseline) ** 2 - (y - candidate) ** 2
    for key, (y, baseline, candidate) in planned_comparisons.items()
}
tests = paired(panel, block=120, draws=4999, seed=1729, family_alpha=0.05)
```

Pass **every** planned comparison together, including unavailable and redundant contrasts. For each named vector the output reports `scheduled`, valid pair count `n`, `coverage`, `mean`, uncertainty and configuration. Unavailable statistics are JSON `null`.

* Following [Politis and Romano's circular block procedure](https://statistics.stanford.edu/technical-reports/circular-block-resampling-procedure-stationary-data), sample consecutive blocks of length $b$ with replacement, wrapping at the end of the $T$-second timeline. Draw starts uniformly and truncate the final block to retain exactly $T$ scheduled slots. Use identical starts for all contrasts. Prefix sums of centered differences and separate counts keep gaps in place and give each replicate its own observed denominator.
* For replicate $r$ let $R_r=\bar d_r^*-\bar d$. The pointwise 95% percentile interval (`lower`, `upper`) takes the 2.5th and 97.5th percentiles of $\bar d_r^*$. The approximate two-sided centered test of zero mean reports `p_raw` equal to $(1+\#\{r:|R_r|\ge |\bar d|\})/(B+1)$ for $B$ draws. Near ties within $64\epsilon\sqrt{T}\max_t|d_t|$ count as extreme to guard against floating-point loss of exact ties. The smallest possible raw p-value is $1/(B+1)$.
* [Holm's step-down correction](https://www.jstor.org/stable/4615733) gives `p_holm`. For ordered p-values and family size $m$, the adjusted value at rank $i$ is $\min(1,\max_{j\le i}(m+1-j)p_{(j)})$. Untestable rows retain a place in $m$ and have no reported p-value. `significant` means adjusted p-value at most `family_alpha` in either direction. `improved` also requires a positive mean. The intervals remain pointwise 95% even when the family threshold changes. A positive result concerns the chosen loss, with profitability requiring separate evidence.

The function withholds inference on empty pairs (`no_pairs`), constant contrasts (`constant`), fewer than ten complete disjoint blocks containing at least one finite nonzero difference (`insufficient_blocks`), or a replicate with no observations or numerically degenerate variation across blocks or replicates (`unusable_resamples`). `full_blocks` excludes a trailing partial block and `active_blocks` counts the qualifying subset. Ten blocks serve as a minimal resolution check. They do not establish independence, adequate power or trustworthy tails.

A 120-second block spans the 1, 5 and 30 second overlapping outcomes. Long-lived dependence, intraday changes, clustered outages or distribution shifts can still invalidate the approximation. Check block sensitivity in development. Freeze block length, family, models, masks, loss and evaluation duration before opening a holdout. Repeated examination or selecting horizons after seeing results undermines the interpretation of the adjusted tests.

## Development-only power calculation

`power_plan(development, effect, *, block=120, family=18, alpha=0.05, power=0.8)` takes an out-of-sample **development** vector of paired differences. For a prespecified 1% baseline MSE reduction set `effect` to 0.01 times the corresponding development control MSE on matched pairs, in squared basis points. Require a positive effect and set `family` to the full planned test count.

Let $M_t$ indicate a finite difference, $n=\sum_t M_t$, and $\pi=n/T$. Use the influence of the observed-pair mean, $Z_t=(d_t-\bar d)/\pi$ on valid pairs and zero otherwise. This accounts for the observed availability rate on the original schedule. With a [Newey–West Bartlett kernel](https://www.nber.org/papers/t0055), define

$$
\gamma_k=T^{-1}\sum_{t=k+1}^T Z_t Z_{t-k},\qquad
L=\gamma_0+2\sum_{k=1}^{b-1}(1-k/b)\gamma_k,\qquad
V=\max(\gamma_0,L).
$$

Zero-padded rolling sums compute $L$ without wrapping across endpoints. The report includes `iid_variance` ($\gamma_0$), `long_run_variance` ($L$), `planning_variance` ($V$) and `effective_n` ($n\gamma_0/V$). The floor at $\gamma_0$ avoids reducing the budget for observed negative dependence.

Under a Gaussian approximation with a two-sided Bonferroni cutoff, use $q=\Phi^{-1}(\mathrm{power})-\Phi^{-1}(\alpha/(2m))$. The estimated detectable effect at the development duration is $q\sqrt{V/T}$. For effect $\delta$, `required_seconds` rounds $V(q/\delta)^2$ up to full blocks with a lower bound of $b\lceil 10\,\mathrm{full\_blocks}/\mathrm{active\_blocks}\rceil$ based on observed activity. Empty, constant, undersupported or singular pilot data yield no duration. The estimate assumes similar variability, dependence and data availability in the future. It describes scheduled seconds for a single comparison at the adjusted cutoff. It guarantees neither joint power nor an executable trade count.

## Forecasts and paper P&L

`score(y, prediction, *, p_up=None, lower=None, upper=None)` returns MSE, RMSE, MAE and signed bias (forecast minus outcome) on finite point pairs. `hit` excludes a tie in either vector and records `hit_n` and `ties`. Optional scores use the subset with the required extra values.

* A probability forecasts $y>0$, so zero returns count as non-events. The binary [Brier score](https://journals.ametsoc.org/view/journals/mwre/78/1/1520-0493_1950_078_0001_vofeit_2_0_co_2.xml) is mean squared probability error. Ten equal-width bins include their lower edge and the last includes 1. Each reports its count, mean probability and event frequency. `ece` is the count-weighted mean absolute gap between the two, a descriptive statistic sensitive to binning.
* Supply both interval bounds in basis points to measure inclusive `interval_coverage` and mean `interval_width_bp`. These concern outcome forecasts. The paired bootstrap intervals above concern mean loss differences.

`net_summary(returns, cadence_seconds, *, turnover=None)` expects equally spaced **nonoverlapping**, fixed-notional net P&L increments as fractions of the same reference capital after all execution costs. Pass zero for each idle period. Any missing outcome makes the path unresolved and withholds P&L and risk statistics. Optional turnover is a nonnegative scalar total or a vector of per-period traded notionals in common units.

`net` adds these increments without reinvestment. `drawdown` is the largest decline in cumulative P&L from a running peak including the initial zero. `sharpe` divides the period mean by sample standard deviation. `sortino` divides it by the root mean square of negative parts over **all** periods. Both use zero as the reference return, have no annualization and are undefined for a zero denominator.

Run `uv run python -m pytest -q tests/test_v2_statistics.py` for deterministic checks against direct index resampling, explicit lag covariances, exact discrete tails, missing observations, accounting and calibration. These tests use constructed series exclusively.
