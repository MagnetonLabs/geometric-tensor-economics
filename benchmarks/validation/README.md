# Six-hour BTC/USD follow-up

**The geometric term did not pass the trading or forecasting test.** The pair model made five trades that also appear in the seven GTE trades. The two extra trades contributed +1.052% and −0.869% of initial capital. Their sum accounts for the entire 0.182 percentage point improvement. The paired interval includes zero. The original article does not report this later study.

The [protocol](../../experiments/validation-protocol.md) was set before fitting this historical panel. Bitstamp and Bitfinex are sources, Coinbase is the target. Out of 16,776 UTC hours in January 2025 through November 2026, 16,764 have all three venues. No interpolation. A 2025 initial fit expands monthly. January through May 2026 provided 603 validation decisions after the split purge, 582 with complete features. June through November provided 731 matched reporting decisions. The final ineligible exit was excluded by calendar. A one-hour delay precedes a six-hour holding.

| Forecast | MSE (bp²) | Trades | Gross | Fees | Net | Net at 25 bp |
|---|---:|---:|---:|---:|---:|---:|
| No change | 11655.46 | 0 | 0 | 0 | 0 | 0 |
| Momentum | 22090.34 | 104 | +0.32% | 10.40% | −10.08% | −25.68% |
| Ordinary ridge | 11811.16 | 6 | −0.63% | 0.60% | −1.23% | −2.13% |
| Pair ridge | 11818.97 | 5 | −0.31% | 0.50% | −0.81% | −1.56% |
| Residualized GTE ridge | 11817.62 | 7 | +0.07% | 0.70% | −0.63% | −1.68% |
| Calibrated geometric | 11662.61 | 0 | 0 | 0 | 0 | 0 |
| Direct geometric | 11659.35 | 0 | 0 | 0 | 0 | 0 |

No change had lower error than every ridge here and in validation. In validation even the selected margins lost money. GTE lost 1.259% on 37 trades, pair ridge 1.765% on 34 and ordinary ridge 2.113% on 31, all at zero extra margin. Momentum lost 12.802% on 98 trades at a 60 bp margin. Eligibility required at least ten trades, irrespective of profit. Neither direct nor calibrated geometry ever exceeded the 20.02 bp hurdle in validation even at zero extra margin, so both sat out reporting. A null net for zero-margin momentum at 25 bp flags a funding violation under that repricing. No borrowing was allowed.

The training projection left only 0.0693% to 0.0728% of the shared adjustment's variance across monthly fits. See the [audit](../../docs/defects.md) for the scale, projection and [fold results](../audit/residuals.json). A distinct feature can still be mostly redundant.

## Why seven round trips cost 70 basis points

The fee is 10 bp per dollar traded, per side. Each entry uses **half** of starting capital. If the simple holding return is r, exit notional is 0.5 × (1+r). The fee on the two legs is 0.001 × (1+r/2) in starting capital units. Over seven positions entry notional sums to 3.5, exit notional to 3.5007084663. The total cost is 0.0070007085 or **70.0071 bp of initial capital**. Seven full-capital round trips at unchanged prices would cost 140 bp.

For a hypothetical $10,000 account that means $35,000 bought, $35,007.08 sold, $7.08 gross profit, $70.01 in costs and **−$62.92** net, rounding independently. The gross average per trade is 1.0121 bp of starting capital or 2.0242 bp of entry notional. The algebraic break-even one-way fee is 1.0120 bp, distinct from both quantities.

The 95% circular seven-day block interval for GTE net is [−3.808%, +1.867%]. Against the pair control it is [−1.739, +2.286] percentage points. That resampling distribution consists of integer combinations of just the two different trades. Passive exposure matched to trade frequency returned −0.100%. The interval against passive was [−3.564, +1.940] percentage points. Signal selection, the number of trades and last-trade marks limit inference. The [full results](report.json) include risk, turnover, fees, hit counts, margin choices, all comparisons and failed criteria. These simulations do not establish obtainable fills.

## Replay

The 84 saved HTTP responses and per-decision outputs stay private. If you already have the matching archive, skip the download. A revised download can change the panel and the pinned digest check will refuse an exact-replication claim.

```sh
uv run --locked python -m gte_ade.validation_data
uv run --locked python -m gte_ade.validation_data --verify
uv run --locked python experiments/validation.py
```
