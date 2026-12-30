# Information first · decision plan

**Which observations justify collecting, processing or paying for them?** Keep acquisition, extraction and monetization separate. Freeze the current forecasting algorithms. Do not add learners or optimize against the holdout.

1. **Inventory.** Map each observation to its producer, distributor, version, receipt time, release rules, rights, costs and evidence. Keep unknowns. Two deliveries may be one underlying event.
2. **Qualify.** Check provenance, sequence, clock offsets, gaps, freshness, repetitions and joint coverage before modeling. Reject corrupt or misaligned inputs. Keep missed seconds. One observer cannot establish when all traders knew something.
3. **Measure.** Compare prices, liquidity, order flow and trades with the same simple estimator. Record incremental loss and uncertainty for fixed groups. Estimate separately how often each source is usable.
4. **Separate data from representation.** Use the [four matched cells](../experiments/information-protocol.md). Require a fair contrast with flexible ordinary methods and negative controls. Report adverse findings and uncertainty.
5. **Value decisions.** Simulate delayed fills, fixed fees, liquidity, inventory and missed trades under an identical policy. A lower squared error cannot be converted mechanically to a feed subscription budget. If a policy changes, compare net cash flows over the same elapsed period and subtract operating and license costs. With unknown expenses or unmatched exits the business case is unresolved.
6. **Replicate.** A single session can screen an idea. A second time period or an asset with its own publication clock is needed before a claim of robust value. Preserve every run and the original paper.

## The next decision

**Keep the learner fixed. Test whether buying or collecting one more observation changes what a desk can know before its deadline.** The [current two-window study](../experiments/v2-repeat.md) measures the value of the whole bundle to specific fitted procedures. It cannot isolate the price of a vendor contract. The [quality report](information-quality.md) motivates the next narrower question. Do *liquidity fields alone* improve the price forecast often enough to justify operating the feed, including the time it is missing?

### Read the four results together

Let $L$ denote mean squared error on exactly the same held-out seconds. A and B use price histories. C and D add book state, quote activity, trades and timing. B and D append the existing directed and tensor summaries. The comparison changes inputs once and representation once. Prices are coarsened from the same recording to keep time, resolution and the future target fixed.

| Question | Compare | What a favorable estimate could support |
|---|---|---|
| Does recording more help? | $L_A-L_C$ and $L_B-L_D$ | Value of the bundle to the two fitted procedures |
| Does encoding help on unchanged inputs? | $L_A-L_B$ and $L_C-L_D$ | An extraction benefit for these regressions |
| Does the effect depend on what is observed? | $(L_C-L_D)-(L_A-L_B)$ | A change in representation benefit, even if both benefits are negative |
| Does the tensor add something specifically? | Geometry-only ridge versus Full GTE, alongside all promotion criteria in the [amendment](../experiments/v2-amendment.md) | A conditional contribution beyond the geometry block |
| Is there a business case? | Simulated net cash, unresolved fills, operating expense and inventory risk under prespecified policies | A sample-specific estimate under assumptions on achievable fills and costs |

Keep the signs and intervals of both conditional effects. Averaging opposite effects can conceal dependence on the learner. A failure of one comparison need not eliminate every use of a feed. A benefit against A also has to be read beside no change, five-level imbalance and the ordinary forecasting controls. Cell D and full GTE are different procedures. A positive interaction, a high mutual information estimate or a nonzero tensor entry is insufficient to promote either.

The first evaluation fixes the primary assessment. A later stress test can reveal instability. It cannot reverse the primary conclusion. Report intervals, grouped error-rate adjustments, checks at other block lengths and missing outcomes, including for adverse results. A statistically unresolved small gain stays unresolved. Do not use either window for tuning, then present it as untouched evidence.

### Next study after both windows

These steps are a proposal for a separate study. They do not modify the sealed experiment.

1. **Separate a new event from faster delivery.** Record two independently operated paths for the same original venue with documented clock uncertainty. For a duplicate, keep one quantity and both receipts. Compare first usability, not just the time the producer wrote on a message. A global event ID needs an origin, instrument, session where appropriate and revision. Disclose unknown IDs, corrections and conflicts. A faster copy can improve availability while contributing no new trade.
2. **Identify who could act.** Use one decision location. Record local arrival there after forwarding from each capture site and again after normalization, feature computation and scoring. Do not let a remote receipt advance a local decision. Clock intervals that overlap cannot establish an ordering across sites. Keep network, provider and local processing delays separate when measurable. Use an independent outcome reference for outages.
3. **Change one group.** Start with price history plus the existing liquidity group against price history alone. The group includes the spread, depth, imbalance, distribution summaries and the local context. Development motivated this choice, so a new untouched sample is essential. Keep the same learner, training window, horizon and common reference. Keep no change and three-venue imbalance as low-dimensional checks. The fixed ridge penalty may allow the noise of estimating a larger model to outweigh the value of the fields. Record freshness and availability using only what the desk already knows at the deadline. If the fields help, schedule a separate study of quote activity and executed trades with acquisition order and conditional omissions fixed in advance.
4. **Keep two denominators.** On matched inputs and outcomes estimate the loss reduction from the contents. On every scheduled decision with an independently observable outcome compare the baseline service with a service that falls back to the baseline when the extra input misses the deadline. Record rejected attempts, delays and fallback usage. Do not give a hypothetical baseline a faster clock than it could achieve. Report the fraction of missing outcomes independently and a sensitivity calculation for their unknown losses. Freeze two fitted rules and log which one ran. For a decision missing even the baseline input, require both policies to abstain and record the lost service time separately. A test of whether one vendor can replace a failed baseline would need a different design.
5. **Plan across days.** Fit and calibrate on earlier sessions, then freeze the intervention, target, minimum useful difference, controls, costs and multiplicity adjustment. Use pilot variance for *this* paired loss and estimate dependence across sessions as well as within a session. Reserve disjoint market days covering the intended operating hours. Stop at the assigned duration even if estimates disappoint. Under the present pilot variance, detecting a 1% effect of the whole bundle would take roughly 5.30 to 5.51 days per window at the conservative 23-test threshold. This is no power calculation for depth alone or a fixed number of profitable trades.
6. **Set an economic test.** Specify the action, time allowed, latency, fee tier, initial inventory, fallback, cost of capital and closing rule before looking at the outcomes. Keep a common execution book for settlement even when a forecaster sees only prices. For a risk-neutral desk with the same starting endowment, debit fees and financing exactly once and value closing inventory at executable depth, including spread and impact. The difference in final wealth less incremental operating costs gives a sample break-even amount before licensing. Record negative amounts and unresolved exits. Zero attempts cannot identify the value of fills. Require a fresh test against actual costs and uncertainty before assigning a commercial value. No orders are submitted.

The [liquidity delivery exercise](liquidity-service.md) gives a first estimate for the proposed content comparison. On the one-hour development validation sample, the approximate scheduled duration for one comparison is 12 hours 44 minutes at the 120-second bandwidth. That estimate assumes comparable dependence and coverage. For the service test, timing matters as well. Ten adverse misses out of 3,073 common forecasts could remove the development benefit, while every single 60-second interruption kept it positive. Collect both forecasts, including late arrivals, before sizing that test.

### How to count late and missing observations

Consider decisions with baseline service and a known reference outcome. Suppose the enriched service uses exactly the same baseline forecast whenever the extra record is late. On a fraction $p$ of these decisions both services run on time and the enriched service uses the extra record. Let $g$ be its average loss reduction on that subset. If fallback causes no delay or other change, the mean reduction over all these decisions is $p g$ for $p>0$, or zero if the enriched forecast is never used. A benefit shrinks but cannot change sign under this rule. For example, halving uptime halves a given matched benefit. Delaying either decision, paying a fixed cost or changing available inventory can change the conclusion. Measure each of those consequences separately.

Outcomes can disappear even when the enriched forecast ran. Freeze both predictions before knowing that. Let $N$ be the number of paired attempts, $S$ the sum of their known loss differences and $m$ the number with missing outcomes and different forecasts. On a missing outcome with identical forecasts the loss difference is exactly zero. For a proposed gain of $\delta$ per attempt and $m>0$, report the mean gain on the unknown pairs required to attain it,

$$
u_\star = \frac{N\delta-S}{m}.
$$

If $m=0$, use $S/N$ when $N>0$. If there were no attempts the effect is undefined. This arithmetic shows the sensitivity of the decision to missing outcomes. Without restrictions on unobserved price changes, squared loss differences for distinct predictions have no finite worst-case bound. A fallback that predicts the same value can still lose money relative to the baseline if it delays an order.

### What would change the priority?

* If measurements disagree or the apparent lead changes with receiver location, fix provenance, synchronization or delivery first.
* If the added content helps across receivers and days but the encoding adds no credible benefit, retain the simpler procedure for that task.
* If only the representation helps, verify the same signal against ordinary interactions and a flexible estimator using precisely the same information on new data before developing another model.
* If neither comparison shows a meaningful gain at adequate precision, stop treating that bundle as a solution for this target. Investigate a different original event or economic decision. If precision is inadequate, report the range still consistent with the data.
* If a procedure predicts a later receipt but no useful action is still available at the venue, classify the result as receiver forecasting. Do not infer executable alpha.

## What to collect next

* For the same-instrument test, prioritize a second independent receiver, better clock bounds, order identifiers, full event sequences, exact fee schedules, fill and rejection evidence. A second vendor of the same trade tests reliability, without adding an independent shock.
* For equities, build an event study around accession-stamped corporate releases and observed first receipt, versioned consensus expectations, point-in-time membership and corporate actions. Include appropriate contemporaneous sector and market controls. Only then test incremental options, credit, flows and supply-chain measurements. Do not reuse future revisions or infer an unobserved release surprise.
* Evaluate greater coverage before adding a feed that is expensive or difficult to align. Intraday macro, transcript, institutional and alternative-data claims require source-specific release timestamps, redistribution rights and vintage validation. Record unverified entitlements as unavailable.

## Limits of information processing

Write $X$ for the observations and $W$ for the model state learned strictly before the test. For deterministic $R=f(X,W)$ and outcome $Y$, the chain rule gives

$$
I(Y;X\mid W)=I(Y;X,R\mid W)=I(Y;R\mid W)+I(Y;X\mid R,W).
$$

The last term is a conditional mutual information and is nonnegative by the nonnegativity of KL divergence ([Cover and Thomas](https://doi.org/10.1002/047174882X)). With finite mutual information the difference on the two sides of the compression comparison is well defined. Appending the summary to its inputs gives $I(Y;R\mid X,W)=0$. Both comparisons hold the same learned state fixed. A gain from a representation can arise through finite samples, approximation error or regularization. Repeating an observation or encoding it more flexibly creates no independent observation.

An additional measurement $S$ can change what is knowable. At a **shared** background state $W$, observing $S$ at test time reduces optimal expected log loss by $I(Y;S\mid X,W)$. This statement assumes the true predictive laws, a common dominating measure for conditional densities and integrable log scores with finite conditional entropies. Under squared loss and finite second moments the reduction equals $\mathbb E[(\mathbb E[Y\mid X,S,W]-\mathbb E[Y\mid X,W])^2]$ by orthogonality. The [finite proofs](../lean/InformationValue.md) also give an example where the first reduction is positive and the second is zero.

The price regression A and the enriched regression C use different training records, so their states $W_A$ and $W_C$ can differ. For an oracle comparison that includes the training period, take the baseline history and its current observations as the conditioning information and add **both** historical and current measurements of the source. With independent training and test draws from a common fixed law, past records can help estimation without changing an oracle that knows the law. Under serial dependence the oracle must condition on the appropriate history. The fitted models retain only parts of these histories. Their paired losses measure what these particular systems extracted and can favor the poorer input set. Even a significant advantage cannot establish the full information content of a source.

## From predictive value to a budget

Following [Blackwell](https://doi.org/10.1214/aoms/1177729032) and [Marschak and Miyasawa](https://doi.org/10.2307/2525472), compare a single decision maker facing a fixed environment. Let $\Pi_i$ be nonempty sets of feasible policies measurable with respect to observations available before action, including inaction. Assume integrable utilities and finite suprema. Define $V_i=\sup_{\pi\in\Pi_i}\mathbb E[U(\pi)]$. When $\Pi_0\subseteq\Pi_1$ and the same actions have the same consequences, $V_1-V_0\ge0$ by inclusion. A maximizer need not exist. This monotonicity follows from inclusion. It allows the agent to ignore the source **without delay**. Substituting a faster, noisy feed for a slower, more accurate feed need not preserve this inclusion. Compulsory processing, new constraints or a strategic response from other agents can invalidate that comparison.

Include policy-dependent charges such as exchange fees and financing in utility before optimization. For expected dollars over a fixed elapsed interval or quasilinear utility in dollars, subtract any additional fixed monetary costs such as subscriptions once. Model processing delays in action times and fills. For nonlinear preferences, put costs inside utility or solve for a compensating payment. A fixed policy that ignores a free optional signal gains zero from it even if its forecast improves. Realized differences between two fitted policies can have either sign. Unknown charges, unobserved fills or a missing counterfactual prevent a defensible subscription price.
