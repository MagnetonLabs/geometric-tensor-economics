# Does information travel between US equity industries?

Exploratory extension specified before computing this sample's performance. Test whether the geometry adds a useful signal for relative returns across sectors. Different industries are not fungible. There is no identity equating their price levels. A profitable relative portfolio would bear market and industry risks.

## Universe and timing

Use the public Kenneth R. French Data Library 12 Industry Portfolios, value-weighted daily simple returns including dividends, from 2000 through 2025. Use all twelve, without selecting winners or persistent tickers. Report the vintage digest. This is a revised historical research series, not a live tape. Require complete panels in this period. Subtract the daily equal-industry mean to obtain relative returns. Use 2000–2009 for initial fitting. Evaluate decision years 2010–2025, refitting each January on expanding past data for which both subsequent days precede the new year. The decision uses information through session t. Allow a full session before entry at t+1 close. The outcome is relative return at t+2. Use the next observed market session, including across holidays.

## Which industries carry the same signal?

For each target, estimate pairwise correlations of raw returns over 126 sessions ending at t−1. Select the two most correlated other industries, with stable ties by column order. Regress the target's relative return separately on each source's relative return with an intercept, on the same lagged window. Today's outside reference is the average of the two implied returns. Subtract today's target relative return to obtain a gap. This is a deliberately testable proxy for a common shock. No identity of cash flows or contract prices is assumed.

Place each industry at its centered, unit-norm vector of raw returns on the lagged window divided by two. The Euclidean distance is √((1−correlation)/2). With source separation a and target distances b and c, use the gap divided by 1+exp(8 × (b+c−a)/2). The independent control omits a from this exponent. Use the original fixed 8 without searching.

## Tests

Compare forecasts of zero, a one-day reversal, the direct formula and two pooled ridge regressions (penalty 10, centered and scaled on training observations only). The control has the current relative return, sums of relative returns over 5 and 20 sessions, gap, all three distances and the independent signal. Add only the shared signal residual after least-squares projection onto those controls and a constant in the training sample. Drop a residual with standard deviation below 1e−10. Evaluate MSE in bp², daily rank correlation when defined and simulated net performance.

As a fixed diagnostic, equally long the three highest ranked industries with half the initial capital and short the three lowest with half, stable ties in column order. A constant forecast stays flat. Open and close each one-day portfolio separately and charge 10 bp on both actual entry and exit notionals, with 0 and 25 bp stress cases. Report arithmetic sums per unit of fixed starting notional, not compounded investment returns or a funded ledger. No assumed reinvestment. Do not assert feasibility of shorting or of trading the index portfolios. Report 95% paired circular moving-block intervals for average daily GTE net and differences against the control, 20-session blocks, 5,000 draws, seed 1729. Require lower bounds above zero for both net comparisons and positive 25 bp performance for any claim worth following up. No live claim or revision to the paper.
