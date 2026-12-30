"""Exact-distance, duplicate-controlled forecasts for the follow-up study.

Timestamps identify the start of each hour. The decision at t uses that hour's
close. Its entry and exit marks are the closes at t+1 and t+1+h respectively.
"""

from dataclasses import dataclass
from numbers import Integral

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from .backtest import CONTROLS, PLAIN, _calendar
from .geometry import HORIZONS, graph, quote, tensor

VENUES = ("bitstamp", "bitfinex", "coinbase")
BASE = CONTROLS + ["pair"]
INPUTS = BASE + ["shared"]
MODELS = ["zero", "momentum", "baseline", "gte", "calibrated", "direct", "plain"]


def _hours(index):
    _calendar(index)
    if index.hasnans or not index.floor("h").equals(index):
        raise ValueError("Expected bars on the UTC hour")


def build_features(df: pd.DataFrame, venues=VENUES) -> pd.DataFrame:
    """Use two sources then one target, keeping their actual column names.

    Each histogram uses 48 hourly observations of 1, 4 and 12 hour log returns.
    Any missing price or volume invalidates the entire 60-hour input window.
    """
    _hours(df.index)
    if len(venues) != 3 or len(set(venues)) != 3 or df.columns.has_duplicates:
        raise ValueError("Expected three distinct venues and unique columns")
    prices = df[list(venues)].to_numpy(dtype=float, na_value=np.nan)
    volumes = df[[v + "_volume" for v in venues]].to_numpy(dtype=float, na_value=np.nan)
    if np.isinf(volumes).any() or (volumes < 0).any():
        raise ValueError("Expected nonnegative finite volumes or NaN")
    returns = tensor(prices.T[None, ...])[0]
    complete = np.isfinite(prices).all(axis=1) & np.isfinite(volumes).all(axis=1)
    valid = pd.Series(complete).rolling(60).sum().eq(60)
    positions = np.flatnonzero(valid)
    rows = []
    for t in positions:
        _, d, flow, _ = graph(returns[:, t - 47 : t + 1])
        logp = np.log(prices[t])
        cost, shared, pair = quote(logp, d, lam=8.0)
        row = {
            "gap": logp[:2].mean() - logp[2],
            "pair": pair - logp[2],
            "shared": shared - logp[2],
            "cost": cost,
            "d01": d[0],
            "d02": d[1],
            "d12": d[2],
        }
        for i in range(3):
            row[f"vol{i}"] = np.log1p(volumes[t, i])
            for k, h in enumerate(HORIZONS):
                row[f"r{i}_{h}"] = returns[i, t, k]
            for j in range(3):
                if i != j:
                    row[f"te{i}{j}"] = flow[i, j]
        rows.append(row)
    return pd.DataFrame(
        rows, index=df.index[positions], columns=BASE + ["shared", "cost"], dtype=float
    ).reindex(df.index)


def _samples(features, close, horizon):
    _hours(features.index)
    if not features.index.equals(close.index) or features.columns.has_duplicates:
        raise ValueError("Expected aligned close and unique features")
    if isinstance(horizon, bool) or not isinstance(horizon, Integral) or horizon < 1:
        raise ValueError("Expected a positive integer horizon in hours")
    close = close.astype(float)
    if np.isinf(close).any() or (close <= 0).any():
        raise ValueError("Expected positive finite marks or NaN")
    x = features[INPUTS].astype(float)
    y = close.shift(-horizon - 1) / close.shift(-1) - 1
    momentum = close / close.shift(horizon) - 1
    valid = np.isfinite(x).all(axis=1) & np.isfinite(momentum)
    return x, y, momentum, valid


@dataclass(frozen=True)
class LiveModel:
    """One snapshot. A later fit constructs completely separate estimators."""

    asof: pd.Timestamp
    horizon: int
    n_train: int
    last_exit: pd.Timestamp
    scale: StandardScaler
    baseline: Ridge
    plain: Ridge
    slope: float
    projection: np.ndarray | None
    extra: StandardScaler | None
    gte: Ridge | None

    def _predict(self, test):
        z = self.scale.transform(test[BASE])
        direct = test.shared.to_numpy()
        baseline = self.baseline.predict(z)
        if self.gte is None:
            gte = baseline
        else:
            residual = direct - _design(z) @ self.projection
            extended = np.column_stack([z, self.extra.transform(residual[:, None])])
            gte = self.gte.predict(extended)
        return dict(
            zero=np.zeros(len(test)),
            baseline=baseline,
            gte=gte,
            calibrated=self.slope * direct,
            direct=direct,
            plain=self.plain.predict(z[:, : len(PLAIN)]),
        )


def _design(a):
    return np.column_stack([np.ones(len(a)), a])


def _fit(train, y, asof, horizon):
    """Fit all transforms and weights exclusively on the eligible training set."""
    if train.empty:
        raise ValueError("No mature training observations")
    scale = StandardScaler()
    x = scale.fit_transform(train[BASE])
    baseline = Ridge(alpha=10.0).fit(x, y)
    plain = Ridge(alpha=10.0).fit(x[:, : len(PLAIN)], y)
    shared = train.shared.to_numpy()
    slope = np.linalg.lstsq(shared[:, None], y, rcond=None)[0][0]

    # The additional column can only convey variation outside the affine span
    # of the baseline. Measure its size in raw log units before standardizing.
    design = _design(x)
    weights = np.linalg.lstsq(design, shared, rcond=None)[0]
    residual = shared - design @ weights
    gte = extra = None
    if residual.std() >= 1e-10:
        extra = StandardScaler()
        extended = np.column_stack([x, extra.fit_transform(residual[:, None])])
        gte = Ridge(alpha=10.0).fit(extended, y)
    return LiveModel(
        asof,
        horizon,
        len(train),
        train.index.max() + pd.Timedelta(hours=horizon + 1),
        scale,
        baseline,
        plain,
        float(slope),
        weights if gte is not None else None,
        extra,
        gte,
    )


def fit_live(
    features: pd.DataFrame,
    close: pd.Series,
    asof: pd.Timestamp,
    horizon: int = 6,
    *,
    matured: pd.DataFrame | None = None,
) -> LiveModel:
    """Refit a new snapshot on all outcomes known before the UTC asof hour.

    Append completed hourly observations to the full calendar, or supply a
    separate sparse log of live decisions in matured. Each log row must hold
    the original features and observed simple return y, indexed by UTC decision
    hour. Missing outcomes and rows with exit >= asof are ineligible. Supply
    the entire log on each refit. A repeated eligible decision raises.
    """
    x, y, _, valid = _samples(features, close, horizon)
    asof = pd.to_datetime(asof, utc=True)
    if pd.isna(asof):
        raise ValueError("Expected a valid asof timestamp")
    asof = asof.floor("h")
    delay = pd.Timedelta(hours=horizon + 1)
    keep = valid & np.isfinite(y) & (x.index + delay < asof)
    train = x.loc[keep].assign(y=y.loc[keep])
    if matured is not None and not matured.empty:
        times = matured.index
        if (
            not isinstance(times, pd.DatetimeIndex)
            or str(times.tz) != "UTC"
            or times.hasnans
            or not times.floor("h").equals(times)
            or matured.columns.has_duplicates
        ):
            raise ValueError("Expected UTC decision hours and unique live columns")
        logged = matured.loc[times + delay < asof, INPUTS + ["y"]].astype(float)
        logged = logged.loc[np.isfinite(logged).all(axis=1)]
        if (logged.y <= -1).any():
            raise ValueError("Expected simple returns from positive marks")
        train = pd.concat([train, logged], verify_integrity=True).sort_index()
    with threadpool_limits(limits=1, user_api="blas"):
        return _fit(train[INPUTS], train.y.to_numpy(), asof, horizon)


def predict_live(model: LiveModel, row: pd.Series) -> dict[str, float]:
    """Score a single observed feature row. Missing inputs mean abstention.

    A timestamped row cannot precede a training outcome. Provide the full
    calendar to forecast() for historical predictions with purged monthly fits.
    """
    if row.index.has_duplicates:
        raise ValueError("Expected unique live feature names")
    values = row[INPUTS].astype(float)
    if not np.isfinite(values).all():
        return {k: np.nan for k in MODELS if k != "momentum"}
    if (
        isinstance(row.name, pd.Timestamp)
        and pd.to_datetime(row.name, utc=True) < model.last_exit
    ):
        raise ValueError("Live row precedes a training outcome")
    scores = model._predict(values.to_frame().T)
    return {k: float(v[0]) for k, v in scores.items()}


def forecast(
    features: pd.DataFrame,
    close: pd.Series,
    first: pd.Timestamp,
    horizon: int = 6,
) -> pd.DataFrame:
    """Monthly expanding fits, with hourly training and disjoint test returns.

    Test times lie on a UTC horizon grid anchored at the Unix epoch. Naive
    first timestamps denote UTC. Unavailable inputs or empty training sets
    leave all predictions missing. A missing future mark affects only y for
    that decision and is never used to filter predictions.
    """
    x, y, momentum, valid = _samples(features, close, horizon)
    first = pd.to_datetime(first, utc=True)
    if pd.isna(first):
        raise ValueError("Expected a valid first decision timestamp")
    exits = x.index + pd.Timedelta(hours=horizon + 1)
    times = x.index[: -horizon - 1]
    times = times[(times >= first) & (times == times.floor(f"{horizon}h"))]
    out = pd.DataFrame(index=times, columns=MODELS, dtype=float)
    out.insert(0, "y", y.reindex(times))
    with threadpool_limits(limits=1, user_api="blas"):
        for refit, block in out.groupby(pd.Grouper(freq="MS")):
            train = valid & np.isfinite(y) & (exits < refit)
            test = block.index[valid.loc[block.index]]
            if not train.any() or test.empty:
                continue
            model = _fit(x.loc[train], y.loc[train].to_numpy(), refit, horizon)
            for column, values in model._predict(x.loc[test]).items():
                out.loc[test, column] = values
            out.loc[test, "momentum"] = momentum.loc[test]
    return out
