# Cross-industry extension

We used all twelve [Kenneth French US industry portfolios](https://mba.tuck.dartmouth.edu/pages/faculty/ken.French/Data_Library/det_12_ind_port.html). They are value-weighted equity research portfolios. A spread across industries carries economic risk. The experiment measures relative returns, not simultaneous arbitrage.

From 6,539 sessions in 2000–2025, the [fixed design](../../experiments/industries-protocol.md) produced 4,022 decision dates during 2010–2025. Each model generated 48,264 industry forecasts. The geometric ridge lost 1.15 bp per day before costs and 21.16 bp after the 10 bp charge on entry and exit. This is a daily fixed-notional long/short diagnostic with full daily liquidation. The arithmetic sum is not a compounded investment return.

| Model | Relative-return MSE in bp² | Mean daily gross in bp | Mean daily net in bp | Mean rank correlation |
|---|---:|---:|---:|---:|
| No change | 6055.67 | 0.000 | 0.00 | Undefined |
| Reversal | 12076.51 | −0.462 | −20.47 | 0.001604 |
| Direct signal | 6229.22 | −0.704 | −20.71 | −0.000841 |
| Ridge control | 6070.02 | −0.858 | −20.86 | −0.000145 |
| Residualized GTE | 6068.76 | −1.153 | −21.16 | 0.000640 |

No change had the smallest error. Every active rule lost before fees. Exit notionals use each industry's raw return. Closing and reopening all six legs costs about 20.01 bp per day at the 10 bp fee. This is a conservative liquidation diagnostic. A turnover-aware portfolio could incur very different costs.

This distance is half [Mantegna's correlation distance](https://doi.org/10.1007/s100510050929). The training projection left [2.27% to 3.81%](../audit/residuals.json) of the shared signal's variance. For related questions about industry information and returns see [Hou](https://doi.org/10.1093/revfin/hhm003) and [Moskowitz and Grinblatt](https://doi.org/10.1111/0022-1082.00146). The independent hourly reconstruction in `experiments/reconcile.py` covers BTC only.

The increment in daily net was −0.295 bp with a descriptive 20-session block interval [−0.860, +0.274] bp. Mean GTE rank correlation was 0.00064. The 95% daily net interval for GTE was [−22.50, −19.86] bp. At a 25 bp fee, GTE lost 51.17 bp per day. All three criteria failed. Returns come from a revised historical archive. This exercise establishes neither a point-in-time investable universe nor short availability, executable depth, or the arrival of common information. It tests the price-history proxy, separately from the V2 event study.

The [aggregate report](report.json) includes source digest, training folds, costs and intervals. A current download may be a different vintage. Restore the matching ZIP for exact replay. Do not redistribute the underlying observations.

```sh
uv run --locked python -m gte_ade.industries_data
uv run --locked python experiments/industries.py
```
