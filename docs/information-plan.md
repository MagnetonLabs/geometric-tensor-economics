# Information first · decision plan

**Which observations justify collecting, processing or paying for them?** Keep acquisition, extraction and monetization separate. Freeze the current forecasting algorithms. Do not add learners or optimize against the holdout.

1. **Inventory.** Map each observation to its producer, distributor, version, receipt time, release rules, rights, costs and evidence. Keep unknowns. Two deliveries may be one underlying event.
2. **Qualify.** Check provenance, sequence, clock offsets, gaps, freshness, repetitions and joint coverage before modeling. Reject corrupt or misaligned inputs. Keep missed seconds. One observer cannot establish when all traders knew something.
3. **Measure.** Compare prices, liquidity, order flow and trades with the same simple estimator. Record incremental loss and uncertainty for fixed groups. Estimate separately how often each source is usable.
4. **Separate data from representation.** Use the [four matched cells](../experiments/information-protocol.md). Require a fair contrast with flexible ordinary methods and negative controls. Report adverse findings and uncertainty.
5. **Value decisions.** Simulate delayed fills, fixed fees, liquidity, inventory and missed trades under an identical policy. A lower squared error cannot be converted mechanically to a feed subscription budget. If a policy changes, compare net cash flows over the same elapsed period and subtract operating and license costs. With unknown expenses or unmatched exits the business case is unresolved.
6. **Replicate.** A single session can screen an idea. A second time period or an asset with its own publication clock is needed before a claim of robust value. Preserve every run and the original paper.

## What to collect next

* For the same-instrument test, prioritize a second independent receiver, better clock bounds, order identifiers, full event sequences, exact fee schedules, fill and rejection evidence. A second vendor of the same trade tests reliability, without adding an independent shock.
* For equities, build an event study around accession-stamped corporate releases and observed first receipt, versioned consensus expectations, point-in-time membership and corporate actions. Include appropriate contemporaneous sector and market controls. Only then test incremental options, credit, flows and supply-chain measurements. Do not reuse future revisions or infer an unobserved release surprise.
* Evaluate greater coverage before adding a feed that is expensive or difficult to align. Intraday macro, transcript, institutional and alternative-data claims require source-specific release timestamps, redistribution rights and vintage validation. Record unverified entitlements as unavailable.

## Limits of information processing

Write $X$ for the observations and $W$ for the model state learned strictly before the test. For deterministic $R=f(X,W)$ and outcome $Y$, the chain rule gives

$$
I(Y;X\mid W)=I(Y;X,R\mid W)=I(Y;R\mid W)+I(Y;X\mid R,W).
$$

The last term is a conditional mutual information and is nonnegative by the nonnegativity of KL divergence ([Cover and Thomas](https://doi.org/10.1002/047174882X)). This comparison holds the same learned state fixed. A gain from a representation can arise through finite samples, approximation error or regularization. Repeating an observation or encoding it more flexibly creates no independent observation.

An additional measurement $S$ can change what is knowable. At a **shared** background state $W$, observing $S$ at test time reduces optimal expected log loss by $I(Y;S\mid X,W)$. This statement assumes the true predictive laws, a common dominating measure for conditional densities and integrable log scores with finite conditional entropies. Under squared loss and finite second moments the reduction equals $\mathbb E[(\mathbb E[Y\mid X,S,W]-\mathbb E[Y\mid X,W])^2]$ by orthogonality. The [finite proofs](../lean/InformationValue.md) also give an example where the first reduction is positive and the second is zero.

The price regression A and the enriched regression C use different training records, so their states $W_A$ and $W_C$ can differ. For an oracle comparison that includes the training period, take the baseline history and its current observations as the conditioning information and add **both** historical and current measurements of the source. The fitted models retain only parts of these histories. Their paired losses measure what these particular systems extracted and can favor the poorer input set. Even a significant advantage cannot establish the full information content of a source.

## From predictive value to a budget

Following [Blackwell](https://doi.org/10.1214/aoms/1177729032) and [Marschak and Miyasawa](https://doi.org/10.2307/2525472), compare a single decision maker facing a fixed environment. Let $\Pi_i$ be nonempty sets of feasible policies measurable with respect to observations available before action, including inaction. Assume integrable utilities and finite suprema. Define $V_i=\sup_{\pi\in\Pi_i}\mathbb E[U(\pi)]$. When $\Pi_0\subseteq\Pi_1$ and the same actions have the same consequences, $V_1-V_0\ge0$ by inclusion. A maximizer need not exist. This argument allows the agent to ignore the source **without delay**. Compulsory processing, new constraints or a strategic response from other agents can invalidate that comparison.

For expected dollars over a fixed elapsed interval or quasilinear utility in dollars, subtract the additional monetary costs once. Model processing delays in action times and fills. For nonlinear preferences, put costs inside utility or solve for a compensating payment. A fixed policy that ignores a free optional signal gains zero from it even if its forecast improves. Realized differences between two fitted policies can have either sign. Unknown charges, unobserved fills or a missing counterfactual prevent a defensible subscription price.
