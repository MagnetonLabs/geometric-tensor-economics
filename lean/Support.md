# When uniform centering creates an interaction

[Support.lean](Support.lean) proves two properties of the estimator in the [synthetic study](../docs/v2-synthetic.md). Both examples fix one target context. The first shows that an impossible symbol can create a fitted interaction even when the second message provides no additional conditional information. The second shows how half-count smoothing can improve a fitted score when every outcome is flat.

## A balanced leader with an impossible neutral message

Each source has three declared symbols. Lean uses `some false`, `none` and `some true` for down, neutral and up. Only the two signs can occur. In each of four occupied pairs, take $9n$ outcomes agreeing with the first source, $n$ disagreeing, and zero neutral outcomes. The second source has no effect on these counts. For $n>0$ the observed conditional law gives agreement probability $9/10$ at every occupied pair.

After adding a half-count to every cell, write

$$
c_n=\log\frac{9n+1/2}{n+1/2}.
$$

In down, neutral, up order, the up-minus-down log odds form the matrix

$$
\begin{pmatrix}
-c_n & 0 & -c_n\\
0 & 0 & 0\\
c_n & 0 & c_n
\end{pmatrix}.
$$

Uniform column means are zero. The positive row mean is $2c_n/3$. The positive corner therefore retains $c_n/3$, strictly positive at every positive replication count. Its limit is $(\log 9)/3>0$. More observations with the same support cannot remove this term. Restricting the two source alphabets to the occupied signs **before** centering makes the entire three-outcome interaction zero in this example.

The [diagnostic](../experiments/support_check.py) takes the first and last source indices before centering the restricted table. The [estimator](../src/gte_ade/v2/information.py) subtracts the uniform mean along each source and then along the outcome axis. The formalization uses exactly this axis order in real arithmetic. Subtracting the outcome mean has no effect on the directional contrast. Normalizing half-counts within each pair before taking logs has no effect on the fully centered tensor.

## The flat score threshold

Here $n$ denotes **all** observations in a context and $k$ counts the observations of one source pair. All outcomes are flat. The proof starts from arbitrary natural counts on a three-by-three source table. Marginalization over all nine pairs after adding half-counts gives

$$
p_{\mathrm{own}}=\frac{n+9/2}{n+27/2},
\qquad
p_{\mathrm{pair}}=\frac{k+1/2}{k+3/2}.
$$

The fitted log ratio $\log(p_{\mathrm{pair}}/p_{\mathrm{own}})$ is positive exactly when $9k>n$. This holds pointwise even though a constant outcome carries no uncertainty. A gain on a common pair can reflect different prior masses.

## Audited declarations

All names are in `GTE.Support`. The [audit](SupportAudit.lean) checks the dependencies of the following 14 declarations.

| Name | Statement |
|---|---|
| `direction_centered` | Taking the up-minus-down contrast removes centering on the outcome axis. |
| `centered_logLaw` | Centering the log of the half-count law gives the same tensor as centering the log of its unnormalized counts. |
| `uniform_corner` | On the three-level alphabet, a directional contrast at an occupied sign pair retains one third of its size. |
| `restricted_corner` | Centering over the two occupied signs removes the same contrast. |
| `leader_conditional` | With positive replication counts the observed conditional law at each occupied pair depends only on the first source. |
| `leader_direction` | The smoothed up-minus-down log odds are zero on the impossible row and column and have the specified values on occupied pairs. |
| `leader_full` | At each occupied corner, the finite directional interaction is one third of the signed log odds. |
| `leader_supported` | On the two occupied levels of each source, every outcome coordinate of the centered table is zero. |
| `leader_positive` | With positive replication counts, the directional interaction at the positive corner is strictly positive. |
| `leader_limit` | Replication of the exact count table leaves a positive limit of $\log(9)/3$ at the positive corner. |
| `flat_pair` | The half-count probability of a flat outcome conditional on one pair is $(k+1/2)/(k+3/2)$. |
| `flat_prior` | Marginalizing all nine pairs gives the flat probability $(n+9/2)/(n+27/2)$. |
| `flat_probability_iff` | For nonnegative counts the pair probability exceeds the marginal probability exactly when $9k>n$. |
| `flat_log_gain_iff` | For nonnegative counts the pointwise log-score gain on the flat outcome is positive exactly when $9k>n$. |

From the `lean` directory with the pinned dependencies available, run the full build and all audit files.

~~~bash
set -e -o pipefail
export LEAN_NUM_THREADS=1
nice -n 15 lake build
for audit in *Audit.lean; do
  nice -n 15 lake env lean -j 1 "$audit" || exit 1
done | nice -n 15 python3 check_axioms.py
~~~

The deterministic limit follows the specified sequence of exact count tables. These statements do not prove convergence along random samples, certify the NumPy implementation or show that any market state is impossible. A rare but possible state can be absent from training. The results alone do not justify deleting unseen states or drawing conclusions about forecasting or trading performance.
