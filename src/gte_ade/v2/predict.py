"""Fixed V2 fold estimators. Targets and forecasts use basis points.

One row per second, in receipt order. Feature builders must themselves be
causal. The interface uses positional, half-open bounds and an outcome purge.
"""

import hashlib
import pickle
from dataclasses import dataclass
from numbers import Integral

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

MODELS = (
    "linear",
    "geometry",
    "tensor",
    "gte",
    "boost",
    "boost_gte",
    "var",
    "lead_lag",
    "imbalance",
)
RETURNS = [f"r{venue}_{lag}" for lag in range(5) for venue in range(3)]
IMBALANCE = [f"imb{venue}" for venue in range(3)]
ALPHA = 10.0
RCOND = 1e-10
MIN_RMS = 1e-7


def _independent_columns(residual, cutoff):
    # Preserve the first independent representatives in input order. Repeating
    # a column must not alter the effective ridge penalty or tree coordinates.
    upper = np.linalg.qr(residual, mode="r")
    basis = np.empty_like(upper)
    selected = []
    for j, column in enumerate(upper.T):
        q = basis[:, : len(selected)]
        diff = column - q @ (q.T @ column)
        diff -= q @ (q.T @ diff)
        norm = np.linalg.norm(diff)
        if norm > cutoff:
            basis[:, len(selected)] = diff / norm
            selected.append(j)
    return selected


def _intercept(x):
    return np.column_stack((np.ones(len(x)), x))


@dataclass(frozen=True)
class _Innovation:
    scaler: StandardScaler
    selected: tuple[int, ...]
    coef: np.ndarray

    def transform(self, prior, extra):
        z = (
            self.scaler.transform(extra)[:, self.selected]
            if len(extra)
            else extra[:, self.selected]
        )
        return z - _intercept(prior) @ self.coef


def _fit_innovation(prior, extra):
    """Fit the affine projection, preserving residual scale. Return training scores and map."""
    if not extra.shape[1]:
        return extra, None
    scaler = StandardScaler().fit(extra)
    z = scaler.transform(extra)
    x = _intercept(prior)
    coef = np.linalg.lstsq(x, z, rcond=RCOND)[0]
    residual = z - x @ coef
    cutoff = MIN_RMS * np.sqrt(len(x))
    selected = _independent_columns(residual, cutoff)
    if not selected:
        return extra[:, :0], None
    train = residual[:, selected]
    # Deliberately do not scale by inverse residual singular values.
    # Ridge should shrink weak directions even after residualization.
    return train, _Innovation(scaler, tuple(selected), coef[:, selected])


def innovations(prior_train, added_train, prior_test, added_test):
    """Return residualized (training, test) arrays. Width gives retained rank.

    The four inputs must be finite two-dimensional matrices. An exact
    duplicate of the prior affine span returns two zero-width matrices.
    """
    x, z, a, b = [
        np.asarray(v, dtype=float)
        for v in (prior_train, added_train, prior_test, added_test)
    ]
    if (
        any(v.ndim != 2 or not np.isfinite(v).all() for v in (x, z, a, b))
        or len(x) == 0
        or len(x) != len(z)
        or len(a) != len(b)
        or x.shape[1] != a.shape[1]
        or z.shape[1] != b.shape[1]
    ):
        raise ValueError("Expected aligned, finite training and test matrices")
    with threadpool_limits(limits=1):
        if x.shape[1]:
            scaler = StandardScaler().fit(x)
            x = scaler.transform(x)
            if len(a):
                a = scaler.transform(a)
        train, fitted = _fit_innovation(x, z)
        test = fitted.transform(a, b) if fitted else b[:, :0]
    return train, test


def _extend(x, extra):
    return np.column_stack((x, extra)) if extra.shape[1] else x


@dataclass(frozen=True)
class _Transform:
    scaler: StandardScaler
    geometry: _Innovation | None
    tensor: _Innovation | None
    joint: _Innovation | None

    def apply(self, base, geometry, tensor):
        linear = self.scaler.transform(base)
        geo = (
            _extend(linear, self.geometry.transform(linear, geometry))
            if self.geometry
            else linear
        )
        tensor_only = (
            _extend(linear, self.tensor.transform(linear, tensor))
            if self.tensor
            else linear
        )
        full = _extend(geo, self.joint.transform(geo, tensor)) if self.joint else geo
        return dict(linear=linear, geometry=geo, tensor=tensor_only, gte=full)


def _validate_features(base, geometry, tensor):
    if any(
        not isinstance(f, pd.DataFrame) or not f.index.equals(base.index)
        for f in (base, geometry, tensor)
    ):
        raise ValueError("Feature frames must have identical indexes")
    index = base.index
    if isinstance(index, pd.DatetimeIndex):
        contiguous = (index[1:] - index[:-1] == pd.Timedelta(seconds=1)).all()
    else:
        contiguous = index.equals(pd.RangeIndex(len(index)))
    if not contiguous:
        raise ValueError("Keep the full one-second calendar, including gaps")
    if not base.columns.is_unique or not set(RETURNS + IMBALANCE) <= set(base):
        raise ValueError(
            "Expected unique base features including returns and imbalances"
        )


def _validate(frames, y, train_end, horizon, bounds=None):
    for t in (train_end, horizon, *(bounds or ())):
        if not isinstance(t, Integral) or isinstance(t, bool):
            raise ValueError("Fold bounds and horizon must be integers")
    _validate_features(*frames)
    base = frames[0]
    if not 0 < horizon < train_end <= len(base):
        raise ValueError("Invalid fold bounds or horizon")
    if bounds is not None and not train_end <= bounds[0] < bounds[1] <= len(base):
        raise ValueError("Invalid fold bounds or horizon")
    if isinstance(y, pd.Series) and not y.index.equals(base.index):
        raise ValueError("Target index differs from the features")
    if np.shape(y) != (len(base),):
        raise ValueError("Expected one target per second")


def _raw(frames, interval):
    arrays = [f.iloc[interval].to_numpy(dtype=float, na_value=np.nan) for f in frames]
    eligible = np.logical_and.reduce([np.isfinite(a).all(axis=1) for a in arrays])
    return arrays, eligible


def _train_design(frames, y, stop):
    # Slice before converting. Even a missing target in the test period must
    # have no effect on prediction-time coverage or model selection.
    observed = (
        y.iloc[:stop].to_numpy(dtype=float, na_value=np.nan)
        if isinstance(y, pd.Series)
        else np.asarray(y[:stop], dtype=float)
    )
    arrays, fit = _raw(frames, slice(stop))
    fit &= np.isfinite(observed)
    if not fit.any():
        raise ValueError("No eligible, mature training observations")
    ordinary, geom, interaction = (a[fit] for a in arrays)
    scaler = StandardScaler().fit(ordinary)
    linear = scaler.transform(ordinary)
    g, gm = _fit_innovation(linear, geom)
    geo = _extend(linear, g)
    t, tm = _fit_innovation(linear, interaction)
    gt, jm = _fit_innovation(geo, interaction)
    designs = dict(
        linear=linear, geometry=geo, tensor=_extend(linear, t), gte=_extend(geo, gt)
    )
    return designs, observed[fit], _Transform(scaler, gm, tm, jm)


def rank_report(base, geometry, tensor, y, train_end, test_begin, test_end, horizon):
    """Counts and training innovation ranks using exactly the prediction mask."""
    frames = base, geometry, tensor
    _validate(frames, y, train_end, horizon, (test_begin, test_end))
    with threadpool_limits(limits=1):
        designs, observed, _ = _train_design(frames, y, train_end - horizon)
        _, eligible = _raw(frames, slice(test_begin, test_end))
    widths = {name: x.shape[1] for name, x in designs.items()}
    return {
        "n_train": len(observed),
        "n_test": int(eligible.sum()),
        "base_columns": widths["linear"],
        "geometry_given_base": widths["geometry"] - widths["linear"],
        "tensor_given_base": widths["tensor"] - widths["linear"],
        "tensor_given_geometry_and_base": widths["gte"] - widths["geometry"],
    }


def _ridge(x, observed):
    return Ridge(alpha=ALPHA, solver="cholesky").fit(x, observed)


def _boost(x, observed):
    return HistGradientBoostingRegressor(
        max_iter=80,
        max_leaf_nodes=9,
        min_samples_leaf=30,
        learning_rate=0.05,
        early_stopping=False,
        random_state=1729,
    ).fit(x, observed)


def _schema(frames):
    return tuple(tuple(f.columns) for f in frames)


@dataclass(frozen=True, slots=True, eq=False)
class FrozenForecast:
    """One fitted family. Only inference on matching feature blocks is exposed."""

    _schema: tuple
    _horizon: int
    _transform: _Transform
    _ridge_models: tuple[tuple[str, Ridge], ...]
    _boost: HistGradientBoostingRegressor
    _boost_gte: HistGradientBoostingRegressor
    _var: np.ndarray
    _lag_columns: np.ndarray
    _imb_columns: np.ndarray

    def fingerprint(self) -> str:
        """SHA-256 of the fitted state under the locked runtime, with no file I/O."""
        return hashlib.sha256(pickle.dumps(self, protocol=5)).hexdigest()

    def forecast(
        self, base: pd.DataFrame, geometry: pd.DataFrame, tensor: pd.DataFrame
    ) -> dict[str, np.ndarray]:
        """Predict a fresh segment with no target input and no fitting."""
        frames = base, geometry, tensor
        _validate_features(*frames)
        if _schema(frames) != self._schema:
            raise ValueError("Feature schema or column order differs from frozen fit")
        with threadpool_limits(limits=1):
            return self._forecast(frames, slice(0, len(base)))

    def _forecast(self, frames, interval):
        result = {name: np.full(len(frames[0]), np.nan) for name in MODELS}
        arrays, eligible = _raw(frames, interval)
        rows = np.flatnonzero(eligible) + interval.start
        if not len(rows):
            return result
        designs = self._transform.apply(*(a[eligible] for a in arrays))
        linear = designs["linear"]
        lags = linear[:, self._lag_columns]
        designs["lead_lag"] = lags[:, :3]
        designs["imbalance"] = linear[:, self._imb_columns]
        for name, model in self._ridge_models:
            result[name][rows] = model.predict(designs[name])
        result["boost"][rows] = self._boost.predict(linear)
        result["boost_gte"][rows] = (
            result["boost"][rows]
            if self._boost_gte is self._boost
            else self._boost_gte.predict(designs["gte"])
        )
        result["var"][rows] = self._var[0] + lags @ self._var[1:]
        if any(not np.isfinite(v[rows]).all() for v in result.values()):
            raise FloatingPointError("Nonfinite model output on eligible rows")
        return result


def _fit(frames, y, train_end, horizon):
    designs, observed, transform = _train_design(frames, y, train_end - horizon)
    linear, full = designs["linear"], designs["gte"]
    lag_columns = frames[0].columns.get_indexer(RETURNS)
    imb_columns = frames[0].columns.get_indexer(IMBALANCE)
    lags = linear[:, lag_columns]
    designs["lead_lag"] = lags[:, :3]
    designs["imbalance"] = linear[:, imb_columns]
    ridge = tuple((key, _ridge(x, observed)) for key, x in designs.items())
    boost = _boost(linear, observed)
    boost_gte = boost if full is linear else _boost(full, observed)
    # Direct h-step projection onto a vector history, without recursion.
    var = np.linalg.lstsq(_intercept(lags), observed, rcond=RCOND)[0]
    return FrozenForecast(
        _schema(frames),
        int(horizon),
        transform,
        ridge,
        boost,
        boost_gte,
        var,
        lag_columns,
        imb_columns,
    )


def freeze(
    base: pd.DataFrame,
    geometry: pd.DataFrame,
    tensor: pd.DataFrame,
    y: np.ndarray,
    horizon: int,
) -> FrozenForecast:
    """Fit once using only development rows with t + horizon < len(base)."""
    frames = base, geometry, tensor
    _validate(frames, y, len(base), horizon)
    if not geometry.columns.is_unique or not tensor.columns.is_unique:
        raise ValueError("Frozen feature blocks must have unique column names")
    with threadpool_limits(limits=1):
        return _fit(frames, y, len(base), horizon)


def predict(
    base: pd.DataFrame,
    geometry: pd.DataFrame,
    tensor: pd.DataFrame,
    y: np.ndarray,
    train_end: int,
    test_begin: int,
    test_end: int,
    horizon: int,
) -> dict[str, np.ndarray]:
    """Estimate one fixed family on a purged fold with a common feature mask.

    Training decisions t must satisfy t + horizon < train_end. Each returned
    vector has len(base) entries. Outside the test interval and on incomplete
    test rows all nine predictions are NaN.
    """
    frames = base, geometry, tensor
    _validate(frames, y, train_end, horizon, (test_begin, test_end))
    with threadpool_limits(limits=1):
        fitted = _fit(frames, y, train_end, horizon)
        return fitted._forecast(frames, slice(test_begin, test_end))
