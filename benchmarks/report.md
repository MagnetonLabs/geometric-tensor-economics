# BTC/USD pilot

Shared minus pair MSE was -0.22454 squared basis points. The descriptive 24-hour block interval was [-5.10847, 4.64635]. Lower values favor shared pricing.

Hourly spot closes, Dec 1–28 2026 UTC. Forecasts begin Dec 15. Returns and drawdowns are fractions of starting capital. Costs are 10 bp each way per unit traded. Empty sign and risk statistics are undefined.

Model | MSE (bp²) | Hit | Net | Drawdown | Turnover | Sharpe | Sortino
---|---:|---:|---:|---:|---:|---:|---:
shared | 4517.506 | 0.544 | 0.0328 | 0.0435 | 54.67 | 3.01 | 6.36
pair | 4517.731 | 0.529 | 0.0314 | 0.0436 | 54.60 | 2.89 | 6.01
plain | 4413.201 | 0.500 | 0.0011 | 0.0502 | 63.21 | 0.09 | 0.17
full | 4516.690 | 0.540 | 0.0327 | 0.0436 | 54.69 | 3.01 | 6.37
pricing | 4123.007 | 0.445 | -0.0074 | 0.0079 | 7.34 | -12.66 | -11.40
factor | 4149.585 | 0.496 | -0.0329 | 0.0433 | 19.90 | -12.27 | -11.17
momentum | 8254.113 | 0.474 | -0.1204 | 0.1420 | 132.63 | -11.40 | -10.73
reversal | 8379.627 | 0.526 | -0.1448 | 0.1536 | 132.63 | -17.29 | -13.25
spread | 4124.021 | 0.445 | -0.0153 | 0.0163 | 15.25 | -12.50 | -11.32
trees | 4170.558 | 0.540 | -0.0061 | 0.0536 | 90.14 | -0.58 | -1.15
zero | 4122.687 | — | 0.0000 | 0.0000 | 0.00 | — | —

Annualized ratios rely on only fourteen calendar days. Exposure uses a hypothetical short facility and last-trade marks. This pilot cannot establish executable alpha. See [protocol](../experiments/protocol.md) and [diagnostics](diagnostics.json).
