# Finite GTE proofs

From this directory, run the following commands. Lake uses Lean 4.35.0 and
Mathlib revision `56a005855ea17e0b0958f73ec801ae140b0a1679`.

```bash
set -e -o pipefail
lake exe cache get
lake build
for audit in *Audit.lean; do lake env lean "$audit" || exit 1; done | python3 check_axioms.py
```

The first command retrieves precompiled dependencies for a fresh checkout.
The six audits check 94 public declarations. The original study has 17 core results and three rotation results. The extension adds 25 on [directed information](V2.md), 24 on [the value of information](InformationValue.md), 14 on [support and smoothing](Support.md) and 11 on [partially observed medians](MedianBounds.md). The dependency checker rejects undeclared, missing and repeated results and any unexpected axiom dependency.

The original [GTE.lean](GTE.lean) file defines the finite cost and price model.
All 17 core theorems are machine-checked and use only `propext`, `Classical.choice`
and `Quot.sound`. Names below are in namespace `GTE`.

## Finite graph costs

An edge identifier can distinguish parallel edges. A finite set counts each
identifier once. The model assigns cost $C=\sum_e d_e I_e$.

| Theorem | Statement and hypotheses |
| --- | --- |
| `cost_nonneg` | Nonnegative distances and loads imply nonnegative cost. |
| `cost_mono` | Increasing both inputs from nonnegative values weakly increases cost. |
| `cost_subset` | Adding edges with nonnegative data throughout weakly increases cost. |
| `cost_union` | Disjoint edge sets have additive costs. |
| `cost_add` | Adding load vectors at fixed distances adds their costs. |
| `cost_bounds` | If distances lie in $[a,b]$ and loads are nonnegative, then $a\sum I_e\le C\le b\sum I_e$. |
| `resource_bound` | For nonnegative loads, $d_e\ge a>0$ and $C\le B$ imply $\sum I_e\le B/a$. |

## Three-site extension

Set $a=d_{01}$, $b=d_{02}$ and $c=d_{12}$. The definition of `shared`
adopts the half-perimeter price from the external tensor result. The proof
scope begins with this formula. Its use for observed economic data is a
modeling assumption.

| Theorem | Statement and hypotheses |
| --- | --- |
| `shared_extension` | The shared price equals $a+\Delta$ for $\Delta=(b+c-a)/2$. |
| `increment_bounds` | The three triangle inequalities imply $0\le\Delta\le\min(b,c)$. |
| `extension_bounds` | Under those inequalities, a shared load $q\ge0$ costs between $aq$ and $(a+\min(b,c))q$. |

## Quadratic price

Let $W=\sum_i w_i>0$, $m=\sum_i w_i x_i/W$, and
$L(p)=\sum_i w_i(p-x_i)^2$. The first three results allow signed individual
weights. The next two require nonnegative individual weights.

| Theorem | Statement and hypotheses |
| --- | --- |
| `clears` | The weighted sum of residuals at $m$ vanishes. |
| `loss_gap` | $L(p)-L(m)=W(p-m)^2$, by expansion and `clears`. |
| `unique_minimizer` | By `loss_gap`, a global minimizer is exactly $m$. |
| `price_interval` | Any closed interval containing all inputs contains $m$. |
| `price_stability` | By `price_interval` on differences, moving each input by at most $ε$ moves the price by at most $ε$ with fixed weights. |
| `update_error` | Iterating $p\mapsto(1-α)p+αm$ gives error $(1-α)^n(p_0-m)$ at step $n$. |
| `update_tendsto` | For constant $0<α\le1$ and fixed target $m$, the error formula and geometric decay give convergence to $m$. |

The last two results allow any real target, including the weighted price.
Time-varying targets and empirical predictive performance fall outside these proofs.

## Target rotation

`lake env lean RotationAudit.lean` prints the dependencies of three more
theorems in [Rotation.lean](Rotation.lean). The two marginal costs add to
the fixed edge length. The segment invariance assumption and nonnegative
log odds vanishing at zero imply linearity on the nonnegative half-line.
Linear odds on the log scale give the rotation sum. The reduction of
Hilbert triples to segments and inversion of the log odds are analytic
arguments in the paper. No general spectral existence theorem is assumed
as a Lean axiom or proved here.
