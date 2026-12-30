# Can Information Geometry Explain Bitcoin Price Discovery?

*Matthew Long · YonedaAI Research · Magneton Labs*

We tried two ways to improve a Bitcoin forecast. One took a theorem about tensors, a model of how dealers divide their attention and hourly prices from three exchanges. For the other, we copied a predictor the model already had.

**The copy helped more.** Why should a forecast improve when you give it the same information twice?

## What a second copy can buy you

Suppose two news services carry the same report. Reading it twice gives you no independent confirmation. But if you want to get that report to a third desk, having it in two places might help.

That’s the starting point for [Geometric Tensor Economics](https://www.alphaxiv.org/abs/2612.geometric-tensor-economics). Picture two desks and a dealer. Each desk is one unit away from the dealer. How much extra work does it take to get the report to the dealer if the desks already share it?

Our model gives different answers depending on where the desks sit. Put them almost on top of each other and the extra cost is close to one unit. Put them on opposite sides of the dealer and it drops to zero.

You can do the arithmetic in your head. Add the dealer’s distances to the two desks, subtract the distance between the desks, then halve the result. In the second case, that gives (1 + 1 − 2) / 2 = 0. The dealer lies along the connection the desks already share.

That’s a mathematical cost. The economic bet is that when this cost falls, a dealer will pay more attention to the outside quote and move the local price further toward it.

## Why Bitcoin?

Coinbase, Bitstamp and Kraken quote the same asset in US dollars. If the first two exchanges agree on a price above Kraken’s, does Kraken catch up? And can the relationship between those first two markets help us predict how far it moves?

We measured distance using differences in recent return patterns. We used the last trade of each hour as the closing price and allowed an extra hour before measuring the next hour’s return on Kraken. Those prices tell us nothing directly about who heard a report first.

Across 274 forecasts, adding the shared signal cut mean squared error by 0.225 squared basis points. The uncertainty around that small improvement was considerable. A descriptive interval for the change in error stretched from −5.108 to +4.646 squared basis points.

![Forecast error fell in the windows starting December 15 and 21 and rose in the other five. The largest reduction was 11.52 squared basis points in the first window.](forecast-windows.png)

Look at December 15. The first 48 forecasts account for more than the entire gain. In a follow-up calculation for this article, we left those forecasts out. Across the remaining 226, the new signal **raised** mean squared error by 2.174 squared basis points. You can check that by weighting each of the [last six rows](https://github.com/MagnetonLabs/geometric-tensor-economics/blob/main/benchmarks/folds.csv) by its forecast count.

There’s no reason to discard those first two days. The point is how much our answer depends on them.

## Why the duplicate mattered

Our baseline model used ridge regression. It adds up the squares of the weights on the predictors and multiplies that sum by a penalty rate. Give one predictor a weight of 1 and it contributes 1 to the sum.

Now copy that predictor. Give each copy a weight of ½. You get the same forecast for half the penalty, since ¼ + ¼ = ½. When the model fits the data again, it can afford to put more weight on that predictor.

After seeing the first result, we [duplicated the existing pairwise signal](https://github.com/MagnetonLabs/geometric-tensor-economics/blob/main/benchmarks/posthoc.json). Error fell by **1.131 squared basis points**, about five times the improvement from adding the geometric signal. That leaves us with a plausible explanation for the gain that requires no new information about markets.

And the simplest forecast we tested, a return of zero, beat both on mean squared error. Trading the geometric quote directly lost 0.74% of starting capital in simulation with a ten-basis-point charge each way.

## What we’d measure next

Give the same news item an identifier. Record when it reaches each of four or more venues. Then watch how much each price moves as the report spreads.

That’s the observation we wanted from the start. An hourly closing price can tell us where the market ended up. It can’t tell us when the news arrived.

*AI disclosure. AI drafted this article and the accompanying paper under Matthew Long’s research direction.*

[Read the paper](https://www.alphaxiv.org/abs/2612.geometric-tensor-economics) · [Explore the code, Lean proofs and results](https://github.com/MagnetonLabs/geometric-tensor-economics)
