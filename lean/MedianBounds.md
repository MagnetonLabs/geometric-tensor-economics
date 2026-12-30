# What a missing end quote can change

Consider three venues, a forecast from a fixed decision time and one missing end quote. Keep the two surviving log midquotes $a,b$ fixed. Without any restriction on the missing real value $z$, the sample median of $a,b,z$ can be any point from $\min(a,b)$ to $\max(a,b)$. Subtract the known initial median to get an interval $[l,u]$ of possible changes. When all three marks are known, take $l=u$. With only one survivor there is no finite restriction on the median under this model.

For fixed predictions $p,q$ and a common outcome $y$, the improvement in squared loss is

$$
(y-p)^2-(y-q)^2=2(q-p)y+p^2-q^2.
$$

The unknown squared outcome cancels. More generally a sum of such contrasts for the same decision has the form $s y+c$. Combine the slopes and intercepts **before** taking the minimum and maximum. Otherwise different terms can be evaluated at incompatible completions of the same observation. Two improvements can each be unbounded while their difference is constant.

On a fixed horizon with $n>0$ distinct endpoints, write $L_i,U_i$ for the smaller and larger values of the affine contrast on the endpoints of the $i$th interval. The mean is between $\sum_i L_i/n$ and $\sum_i U_i/n$. Its range has width

$$
\frac{1}{n}\sum_i |s_i|(u_i-l_i).
$$

Under unrestricted separate completion of each row both extremes are attainable. Learning the exact missing endpoint would remove that row's contribution to the width. The weight measures uncertainty about **evaluating a particular forecast comparison**. It is zero when predictions agree. It does not measure what an earlier quote would add to a forecast, nor assign a dollar price to a feed.

The calculation fixes which forecasts were produced and all observed marks. It makes no exchange-clock or hidden-state inference. Dependence over time is allowed. A joint constraint on missing values, for example an unchanged latent book during an outage, can make the bounds conservative. The minimizing set of completions can differ across contrasts or horizons. There is no confidence level attached to these intervals. See the [development example](../docs/median-bounds.md).

## Audited declarations

Names are in `GTE.MedianBounds`. [Source](MedianBounds.lean) and [dependency audit](MedianBoundsAudit.lean) use Lean's real numbers. The proofs concern the median, loss identity and finite sums. Assignment of the data to intervals, rounding and the final division by a positive count are separate implementation steps.

| Name | Statement |
|---|---|
| `middle_between` | A median of three real numbers lies between the first two. |
| `middle_range` | With two fixed values every point between them is attainable by choosing the third. |
| `one_quote_free` | A single observation imposes no bound on the median when the other two values are free. |
| `gain_line` | The difference of squared losses is affine in the shared outcome with slope $2(q-p)$. |
| `interaction_line` | Subtracting two gains on the same outcome gives one affine function with the difference of their slopes. |
| `gain_unrestricted` | If the forecasts differ, every real gain is possible with an unrestricted outcome. |
| `line_between` | An affine function on a closed interval lies between its endpoint values. |
| `line_width` | The spread of endpoint values equals the absolute slope times the interval length. |
| `aggregate_bounds` | Finite sums of row contrasts lie between the sums of the individual lower and upper values. |
| `aggregate_sharp` | Choosing endpoints separately in every row attains each extremum of the sum. |
| `aggregate_width` | The width of the aggregate range is the sum of the absolute slopes weighted by interval lengths. |
