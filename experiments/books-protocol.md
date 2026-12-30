# Does the spread survive?

Exploratory, prospective engineering check, specified before collecting the study. It is separate from the paper and the second hourly BTC/USD study. No trading credentials, paid feeds or order submission.

## Observation and decision

Observe one bounded run of 360 concurrent BTC/USD spot depth requests, ten seconds between starts, from Coinbase Exchange, Bitstamp and Bitfinex. Keep receipt times and source times. These clocks do not certify a simultaneous trade. Never retry to replace a failed observation. Require valid ordered positive levels, an uncrossed book per venue, a source timestamp within five seconds of the decision and at most one second ahead of receipt, round trip under or equal to five seconds, and at most two seconds between the two source timestamps and between the receipts. Keep gaps. The decision uses the current books only.

Measure all six directed routes at 0.01 BTC. Walk the asks and bids in price priority for the full quantity. Compute proceeds less outlay, taker costs of 10 basis points of each leg's notional, a 2 bp reserve on buy notional for rebalancing, and 1 bp per leg for adverse fills. These are scenarios, not account rates. Report gross and net screens and break-even equal fees. Assume USD 5,000 cash and 0.05 BTC already on each venue, no borrowing or in-flight transfer. Each comparison is an alternative stand-alone quote. Do not add their P&Ls. Recheck positive routes at the next scheduled sample with the same size, fees and direction. A second positive quote is still not evidence of fills, capacity or risk-free profit.

## What does the geometry add?

Use the same 0.01 BTC depth-weighted midquote for forecasting. When all three venues qualify and each side has at least five levels, form the share of bid size in total displayed size over the first 1, 3 and 5 price levels. Embed the three pairs of square-root probabilities (bid and ask) in Euclidean space, scaled by 1/√6. Use Euclidean distances. This is an order-book proxy for information state. There are no common news identifiers.

Rotate the target over the three venues. Predict its log midquote change to the next scheduled sample using the paper's fixed shared adjustment with slope parameter 8. Compare with the independent-source formula, half the log gap, and no change. Record these forecasts when the books arrive. Score only adjacent valid triples whose decision timestamps differ by 7–13 seconds, with strictly newer source timestamps at each venue. For the recheck apply that time rule to the two involved venues. Report MSE in squared basis points and coverage. No fitting or selection. The three outcomes per instant overlap economically. This short observation is a system check, not evidence of generalization.
