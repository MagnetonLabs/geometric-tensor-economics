# When does additional information lower forecast error?

[InformationValue.lean](InformationValue.lean) compares a rich observation $X$ with a deterministic summary $C=g(X)$. It proves separate results for predicting the whole distribution of a future outcome and for predicting a scalar quantity such as a signed price change.

## Assumptions and notation

Fix a target, horizon and any background information. The history set $X$, coarse history set $C$ and outcome set $Y$ are finite. The map $g$ is surjective onto the declared coarse support, so each group $F_c=\{x:g(x)=c\}$ is nonempty. Group sizes may differ. Lean uses decidable equality on $C$ to form these groups. Each history has probability $w_x>0$ with $\sum_x w_x=1$. At history $x$, the conditional law $p_x$ assigns positive probability to every outcome in the common support $Y$ and sums to one. These are the positive finite laws from [Directed.lean](Directed.lean).

The joint law is $w_x p_x(y)$. The implementation derives the following quantities from it.

| Lean name | Definition |
|---|---|
| `mass` | $m_c=\sum_{x\in F_c} w_x$ |
| `inside` | $u_{x\mid c}=w_x/m_c$ for $x\in F_c$ |
| `reduced` | $q_c(y)=\sum_{x\in F_c}u_{x\mid c}p_x(y)$ |
| `residualInfo` | $\sum_c m_c\sum_{x\in F_c}u_{x\mid c}D_{\rm KL}(p_x\Vert q_c)$ |

The first five theorems prove normalization, the finite expectation identity over groups and preservation of the outcome marginal $\bar p=\sum_x w_xp_x=\sum_c m_c q_c$.

## Distributional value

`information_chain` applies the KL mixture decomposition separately within each group. With natural logarithms it gives

$$
\underbrace{\sum_x w_x D_{\rm KL}(p_x\Vert\bar p)}_{I(Y;X)}
=
\underbrace{\sum_c m_c D_{\rm KL}(q_c\Vert\bar p)}_{I(Y;C)}
+
\underbrace{\sum_x w_x D_{\rm KL}(p_x\Vert q_{g(x)})}_{I(Y;X\mid C)}.
$$

`residual_nonneg` and `data_processing` prove that the coarse history can retain at most the rich history's mutual information. By `information_eq_iff` and `information_eq_iff_constant`, equality holds exactly when $p_x=q_{g(x)}$ at every history, or equivalently when two histories with the same summary always have the same conditional outcome law.

## Squared-error value

For a numeric payoff $v:Y\to\mathbb R$, let $\mu_x=\sum_y p_x(y)v(y)$ and $\nu_c=\sum_y q_c(y)v(y)$. Then $\nu_c=\sum_{x\in F_c} u_{x\mid c}\mu_x$. `excess_quadratic`, `prediction_optimal` and `prediction_unique` establish that each conditional mean uniquely minimizes population squared loss on its history space. Strictly positive history weights ensure pointwise uniqueness.

Let $R_X(r)=\sum_{x,y}w_xp_x(y)(v(y)-r(x))^2$, with $R_C$ defined using $m_c,q_c$. Write $R_X^*=R_X(\mu)$ and $R_C^*=R_C(\nu)$. `lift_quadratic` shows that $R_C(f)=R_X(f\circ g)$. The four refinement theorems give

$$
R_C^*-R_X^*=\sum_x w_x(\mu_x-\nu_{g(x)})^2\ge 0 .
$$

A strict oracle improvement for this payoff requires a difference in at least one conditional mean and is guaranteed by such a difference. The units are squared payoff units. If the payoff is in basis points, the risk improvement is in squared basis points. The KL gain above has units of nats.

`fitted_quadratic_gain` separates the oracle value and two total excess risks for **arbitrary fixed** coarse and rich forecasts $f,r$. Each excess risk can include approximation, misspecification and estimation error.

$$
R_C(f)-R_X(r)
=(R_C^*-R_X^*)+
\sum_c m_c(\nu_c-f(c))^2-
\sum_x w_x(\mu_x-r(x))^2 .
$$

A poor rich forecast can lose despite positive oracle value. A poor coarse forecast can also exaggerate the apparent value of new information.

## Why a source can be informative without improving the mean

`information_eq_iff_all_payoffs` proves that equality of the two mutual informations is equivalent to equality of the oracle squared risks **for every payoff**. One direction follows by comparing means. For the other direction, indicator payoffs recover each outcome probability.

`information_without_mean_gain` gives a concrete separation for one nonconstant payoff. Two equiprobable histories map to one coarse history. Conditional probabilities for moves $(-1,0,+1)$ are $(1/4,1/2,1/4)$ and $(1/3,1/3,1/3)$. Observing the history changes the probability of a flat price, so the distributional information gain is strictly positive. The conditional mean of the signed move is zero in both histories. Learning which history occurred gives exactly zero oracle MSE improvement for that target.

## Scope and verification

This module formalizes classical results on [information and sufficiency](https://doi.org/10.1214/aoms/1177729694), the [chain rule and data processing](https://doi.org/10.1002/047174882X), and [optimal prediction under a scoring rule](https://sites.stat.washington.edu/raftery/Research/PDF/Gneiting2007jasa.pdf). The squared-loss identity is also a special case of the [Bregman centroid decomposition](https://www.jmlr.org/papers/v6/banerjee05b.html).

`IsLaw (p x)` requires strictly positive conditional probabilities. It excludes impossible outcomes in any cell and hence deterministic transitions on a nontrivial common alphabet, including a perfect predictor of the whole outcome. The main quadratic theorems keep that same hypothesis to share the comparison with KL. The elementary squared-loss expansion itself needs only normalization and nonnegative probabilities. We have not checked a separate extension to boundary laws.

These are finite population identities. The results do not assume independence across successive market observations, supply a sampling model for errors, or prove that any fitted encoding is correctly specified. The distributional result concerns a finite outcome alphabet. For example, entropy of a three-way sign code and MSE of a continuous price change are distinct empirical quantities. Treating the sign code alone as the outcome discards change magnitude. The proofs do not establish that real feeds reveal new information, that the observed consensus measures fundamental value, that an exchange led another, or that a simulated spread could be filled.

From `lean/` run

~~~bash
set -e -o pipefail
lake exe cache get
lake build InformationValue
lake env lean InformationValueAudit.lean
~~~

The audit lists the dependencies of all 24 public theorems in this module. To apply the project-wide dependency check, build the full project and pass all audit outputs together.

~~~bash
set -e -o pipefail
lake build
for audit in *Audit.lean; do lake env lean "$audit" || exit 1; done | python3 check_axioms.py
~~~

## Index of checked statements

The assumptions at the top of this page apply unless a result takes weaker hypotheses. Each result concerns a fixed population law.

| Lean name | Claim |
|---|---|
| `mass_law` | Positive probabilities on fine histories induce a positive normalized distribution on the image. |
| `inside_law` | The weights inside each nonempty group form a probability law. |
| `reduced_law` | Averaging the outcome laws within a group gives a positive probability law. |
| `disintegrate` | Taking expectations within groups and then across groups recovers the original expectation. |
| `same_marginal` | Grouping changes the available history while preserving the unconditional distribution of outcomes. |
| `information_chain` | Information in the full history equals information retained by its summary plus the information discarded within groups. |
| `residual_nonneg` | The average information discarded inside groups is nonnegative. |
| `data_processing` | A deterministic summary of the recorded history cannot increase mutual information about the outcome. |
| `information_eq_iff` | A summary preserves all information exactly when each original conditional law equals its group law. |
| `information_eq_iff_constant` | Equivalently, the conditional outcome distribution is constant across histories with the same summary. |
| `coarse_prediction` | The group payoff mean is the weighted average of the fine payoff means within the group. |
| `lift_quadratic` | Computing the same forecast from the summary or applying it after grouping gives identical squared risk. |
| `excess_quadratic` | Expected squared loss separates into the conditional mean risk and squared error relative to that mean. |
| `risk_nonneg` | A probability-weighted sum of squared deviations is nonnegative. |
| `risk_zero_iff` | With positive weights, zero weighted squared deviation requires agreement on every history. |
| `prediction_optimal` | Conditional payoff means minimize population squared loss. |
| `prediction_unique` | With positive history probabilities, the squared-loss minimizer is unique. |
| `refinement_value` | The oracle reduction in squared risk equals the weighted squared shift of conditional means. |
| `refinement_le` | The optimal squared risk with richer observations cannot exceed the optimal coarse risk. |
| `refinement_eq_iff` | Optimal squared risks coincide exactly when the conditional payoff means agree at every history. |
| `strict_refinement_iff` | Richer information strictly lowers optimal squared risk exactly when at least one conditional payoff mean changes. |
| `fitted_quadratic_gain` | The gain of fitted forecasts equals the oracle gain plus coarse model error minus rich model error. |
| `information_eq_iff_all_payoffs` | A summary preserves mutual information exactly when it preserves optimal squared risks for every scalar payoff. |
| `information_without_mean_gain` | Two different three-outcome laws show that a signal may reveal the probability of no move while leaving the conditional mean at zero. |
