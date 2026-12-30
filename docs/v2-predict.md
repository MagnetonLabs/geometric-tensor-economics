# V2 forecast estimators

The experiment asks whether directed geometry and tensor terms improve forecasts
once the model already sees ordinary market features. An improvement would
measure predictive value for a given estimator and target. A deterministic
interaction of observed inputs can help a linear model even when it conveys
no new information to a sufficiently flexible estimator.

## One fold, one target

Call the same function separately for each target and horizon. The following illustration assumes a fully observed, uninterrupted calendar. In the study, Panel.outcome rejects paths spanning any invalid second. The first 300 development seconds supply earlier counts only. For example,
if `log_mid` is an aligned three-column frame of log midquotes in receipt
time, the following constructs the future change in the median and, separately,
the change at Coinbase. Columns and labels must use the same observation clock.

```python
from gte_ade.v2.predict import predict, rank_report

targets = {
    "median": log_mid.median(axis=1, skipna=False),
    "coinbase": log_mid["coinbase"],
}
forecasts, ranks = {}, {}
for h in (1, 5, 30):
    for name, current in targets.items():
        y = (10_000 * (current.shift(-h) - current)).to_numpy()
        args = (base, geometry, tensor, y, train_end, test_begin, test_end, h)
        forecasts[name, h] = predict(*args)
        ranks[name, h] = rank_report(*args)
```

Supply three numeric feature frames of the same length and index. Keep one row
per second, including missing seconds, using positions starting at zero or a
contiguous one-second datetime index. Each feature at decision time $t$ must be
available by $t$. The caller handles causal synchronization, stale quotes and
the construction of each horizon's features. The estimator cannot detect a
future observation already embedded in a feature. The median is an observable
proxy for a common valuation. Its forecast error cannot identify a latent
fundamental price by itself.

Training uses the common rows where `t + horizon < train_end`, the label is
finite, and all features are finite. Prediction uses the common finite feature
rows in `[test_begin, test_end)` with `test_begin >= train_end`. A missing test
target never suppresses a forecast. Each prediction array has the input length
and contains NaN elsewhere. Only the separate scoring step may consult the
future label to determine whether a forecast can be evaluated. An empty
training sample raises an error. An empty test sample yields all NaNs.

## Freeze before the final session

Fit one family per development target and horizon. Record the fingerprint
before obtaining the final segment. The fold API and the frozen API use the
same training and inference functions.

```python
from gte_ade.v2.predict import freeze

fitted = freeze(dev_base, dev_geometry, dev_tensor, dev_y, horizon=5)
development_fingerprint = fitted.fingerprint()

# Later, on a separate one-second calendar starting at row zero
predictions = fitted.forecast(final_base, final_geometry, final_tensor)
assert fitted.fingerprint() == development_fingerprint
```

All development inputs must have the same length. Only rows satisfying
`t + horizon < len(dev_base)` enter fitting. The object retains the trained
scalers, projection and selection maps, regression parameters, tree ensembles
and ordered feature schema. The caller builds the next segment independently
and supplies the same uniquely named columns in the same order within each block. Keep
missing seconds and use a fresh zero-based index. The forecast method takes
no target and returns one array per estimator with the length of that segment.
Rows missing any feature receive NaN in every array. Evaluate these forecasts
only after their outcomes arrive.

The fingerprint is the SHA-256 digest of the fitted object's in-memory Python
serialization using pickle protocol 5. No pickle is loaded or written. Compare
digests under a consistent runtime and numerical environment. Separate records
of source revision, input provenance and collection time remain necessary
because a digest alone cannot establish when a forecast was issued.

## Fixed comparisons

Let $X$ denote the training-standardized ordinary columns, $G$ the geometry
block and $T$ the tensor block. Write $U(Z \mid P)$ for the training residual
coordinates of block $Z$ given predictors $P$, as defined below. Write
$A = [X, U(G \mid X)]$ and $B = [A, U(T \mid A)]$.

| Prediction key | Estimator | Regressors |
| --- | --- | --- |
| `linear` | Ridge | $X$ |
| `geometry` | Ridge | $A$ |
| `tensor` | Ridge | $[X,U(T \mid X)]$ |
| `gte` | Ridge | $B$ |
| `boost` | Histogram gradient boosting | $X$ |
| `boost_gte` | Histogram gradient boosting | $B$ |
| `lead_lag` | Ridge | `r0_0`, `r1_0`, `r2_0` |
| `imbalance` | Ridge | `imb0`, `imb1`, `imb2` |
| `var` | Direct least squares | `r{venue}_{lag}` for venues 0–2 and lags 0–4 |

Lag zero means the latest completed one-second return. The VAR comparator
projects one response directly on five lags of the vector of venue returns,
including the latest. There is no recursive path simulation. Ridge minimizes
the **sum** of squared errors plus $10\|\beta\|_2^2$ with an unpenalized
intercept. Both boosted fits use scikit-learn's squared-error histogram trees,
80 iterations, up to nine leaves, at least 30 samples per leaf, learning rate
0.05, seed 1729 and no early stopping. Numerical libraries are limited to one
thread during each call.

## How much of a block survives?

1. Fit column means and population standard deviations on eligible training
   rows. Apply those constants to both training and test rows. Constant
   training columns use a scale of one.
2. For each standardized added block $Z$, fit least squares
   $C = [1,P]^+ Z$ using a relative singular-value cutoff of $10^{-10}$.
   Subtract $[1,P]C$ from $Z$ on both sides of the split.
3. In input column order, keep the first linearly independent residuals with
   root mean square above $10^{-7}$ after removing previously retained
   directions. This step prevents an appended duplicate from rotating the
   basis used by the axis-aligned trees.
4. Keep the residuals on this scale. There is no inverse singular value
   scaling after the [numerical correction](../experiments/v2-amendment.md).
   A zero-rank addition gives the same model as its predecessor. The tolerance
   can remove tiny genuine directions. Test data cannot restore a discarded
   direction. The regression preserves shrinkage along weak residual directions.

`rank_report` returns `n_train`, `n_test`, `base_columns`, `geometry_given_base`,
`tensor_given_base` and `tensor_given_geometry_and_base`. The first two count
eligible rows. The third counts ordinary input columns. The final three count
retained innovation directions. `innovations(prior_train, added_train,
prior_test, added_test)` exposes the transform on four aligned, finite matrices
and returns the training and test coordinates.

The ordinary design is held fixed across ablations. An ordinary feature copied
into an added block cannot receive a second ridge coefficient. Duplicates
inside the ordinary design should still be removed upstream. Orthogonality in
the training sample guarantees neither statistical independence nor predictive
gain. Compare paired losses on held-out observations, including the two tree
fits, before drawing a conclusion. None of these functions places orders.

Run `uv run --locked python -m pytest -q tests/test_v2_predict.py` for the
synthetic checks, including a planted interaction and a no-change test when
an added feature is an affine copy of a control.
