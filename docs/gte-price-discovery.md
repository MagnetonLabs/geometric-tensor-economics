# Can Information Geometry Explain Bitcoin Price Discovery?

*Matthew Long · YonedaAI Research · Magneton Labs*

A forecast improved when we added a measure of how information might travel between exchanges. Then we tried something much simpler. We copied a column that was already in the model. The copy improved the forecast more.

That result changed what we could say about our first test of **Geometric Tensor Economics**. The signal appeared to help, but the improvement could come from how we fit the model.

## One report, three markets

Imagine a dealer sees the same report on two news feeds. The second copy offers no independent confirmation. It might still make the report cheaper to deliver to a third market. How much should that change the price a dealer quotes there?

In [our paper](https://www.alphaxiv.org/abs/2612.geometric-tensor-economics), we represent three markets as points on a triangle. The distances measure differences in recent return patterns. Picture two sources that are each one unit from the dealer. If the sources almost coincide, the model assigns a cost close to one unit to extend their shared report to the dealer. Move the sources to opposite sides of the dealer, keeping both distances fixed, and that cost falls to zero.

Here’s the calculation. Add the two distances from the dealer to the sources, subtract the distance between the sources, then divide by two. For a dealer directly between the sources, the calculation gives (1 + 1 − 2) / 2 = 0.

The subtraction credits the connection the two sources already share. In our model, a smaller extra cost makes the dealer put more weight on the outside quote. Whether traders do that in practice is the question. Exchange fees still apply.

## Why Bitcoin?

Coinbase, Bitstamp and Kraken all quote Bitcoin in US dollars. That let us study one asset in one currency and ask whether a gap between Kraken and the other two exchanges predicted a later price adjustment on Kraken. We used the last recorded trade in each hour as the closing price. We could not see when each exchange learned a particular piece of news.

The baseline already used a signal based on the two distances to Kraken. We added the signal that credits the connection between Coinbase and Bitstamp. Across 274 eligible forecasts in December 2026, mean squared forecast error fell by 0.225 squared basis points. A descriptive interval for the change in error ran from −5.108 to +4.646 squared basis points, spanning both improvement and deterioration.

![Forecast error fell in the windows starting December 15 and 21 and rose in the other five. The largest reduction was 11.52 squared basis points in the first window.](forecast-windows.png)

The largest gain came in the first 48 hours. A missing Coinbase observation kept the model out of part of the windows starting December 19 and 21. The overall comparison counts each eligible forecast once, which gives those two windows less weight. [See the seven windows](https://github.com/MagnetonLabs/geometric-tensor-economics/blob/main/benchmarks/folds.csv).

## Why the duplicate mattered

Our forecasting method, ridge regression, penalizes large coefficients. Suppose a predictor gets a weight of one. Its contribution to the penalty is one squared. Give two identical copies half the weight each and the forecast stays the same. The penalty falls to ½² + ½² = ½. The model can now afford to lean harder on information it already had.

In a [follow-up test](https://github.com/MagnetonLabs/geometric-tensor-economics/blob/main/benchmarks/posthoc.json), duplicating the existing pairwise signal reduced error by **1.131 squared basis points**. That makes it hard to credit the smaller gain to geometry.

A forecast of zero return had the lowest error in the main comparison. Trading the geometric quote directly lost 0.74% of starting capital in simulation with a charge of ten basis points each way.

## A test that could distinguish the explanations

We would like to track the same identifiable report across at least four venues, record when each receives it and measure how prices respond. That would let us test the proposed relationship between distance and price adjustment before asking whether anyone could trade on it.

*AI disclosure. AI drafted this article and the accompanying paper under Matthew Long’s research direction.*

[Read the paper](https://www.alphaxiv.org/abs/2612.geometric-tensor-economics) · [Explore the code, Lean proofs and results](https://github.com/MagnetonLabs/geometric-tensor-economics)
