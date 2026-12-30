"""Expanding-window BTC/USD pilot and fixed-capital paper results."""

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression, Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .execution import PaperLedger, size

PLAIN = (
    [f"r{i}_{h}" for i in range(3) for h in (1, 4, 12)]
    + ["vol0", "vol1", "vol2", "gap"]
    + [f"te{i}{j}" for i in range(3) for j in range(3) if i != j]
)
CONTROLS = PLAIN + ["d01", "d02", "d12"]
MODELS = [
    "shared",
    "pair",
    "plain",
    "full",
    "pricing",
    "factor",
    "momentum",
    "reversal",
    "spread",
    "trees",
    "zero",
]


def _calendar(index):
    if (
        not isinstance(index, pd.DatetimeIndex)
        or str(index.tz) != "UTC"
        or not len(index)
        or index.hasnans
        or not index.floor("h").equals(index)
        or not (index[1:] - index[:-1] == pd.Timedelta(hours=1)).all()
    ):
        raise ValueError("Expected contiguous UTC hours")


def walk(frame, features, first=336, stride=48):
    """Fit only on labels whose end bar strictly precedes the fold start."""
    _calendar(frame.index)
    if (
        not features.index.equals(frame.index)
        or not 2 < first < len(frame) - 2
        or stride < 1
    ):
        raise ValueError("Need aligned inputs and valid fold bounds")
    price = frame.kraken
    if not np.isfinite(price).all() or (price <= 0).any():
        raise ValueError("Need complete positive Kraken marks")
    y = price.shift(-2) / price.shift(-1) - 1
    x = features.loc[price.index, CONTROLS + ["shared", "pair", "full"]].copy()
    x["market"] = x[["r0_1", "r1_1", "r2_1"]].mean(axis=1)
    valid = np.isfinite(x).all(axis=1)
    stop = len(frame) - 2
    specifications = {
        "shared": CONTROLS + ["pair", "shared"],
        "pair": CONTROLS + ["pair"],
        "plain": PLAIN,
        "full": CONTROLS + ["pair", "full"],
    }
    pred = pd.DataFrame(np.nan, index=x.index[first:stop], columns=MODELS)
    for start in range(first, stop, stride):
        train = x.iloc[: start - 2].loc[valid.iloc[: start - 2]]
        test = x.iloc[start : min(start + stride, stop)]
        test = test.loc[valid.loc[test.index]]
        if test.empty:
            continue
        if train.empty:
            raise ValueError("No eligible training decisions")
        labels = y.loc[train.index]
        for name, cols in specifications.items():
            model = make_pipeline(StandardScaler(), Ridge(alpha=10))
            model.fit(train[cols], labels)
            pred.loc[test.index, name] = model.predict(test[cols])
        factor = LinearRegression().fit(train[["market"]], labels)
        pred.loc[test.index, "factor"] = factor.predict(test[["market"]])
        forest = RandomForestRegressor(
            n_estimators=100, min_samples_leaf=10, random_state=1729
        )
        forest.fit(train[CONTROLS], labels)
        pred.loc[test.index, "trees"] = forest.predict(test[CONTROLS])
        pred.loc[test.index, "pricing"] = test.shared
        pred.loc[test.index, "momentum"] = test.r2_1
        pred.loc[test.index, "reversal"] = -test.r2_1
        pred.loc[test.index, "spread"] = test.gap
        pred.loc[test.index, "zero"] = 0.0
    return pred, y.loc[pred.index]


def score(pred, y, bps=10):
    """Flat on skipped decisions. Attribute each holding to UTC bar t+2."""
    _calendar(pred.index)
    if not pred.index.equals(y.index) or not np.isfinite(y).all():
        raise ValueError("Need aligned, complete realized returns")
    if np.isinf(pred).any().any():
        raise ValueError("Infinite forecast")
    metrics = {}
    curves = pd.DataFrame(index=pred.index)
    days = (pred.index + pd.Timedelta(hours=2)).normalize()
    for name, forecast in pred.items():
        active = forecast.dropna()
        realized = y.loc[active.index]
        signs = np.sign(active) * np.sign(realized)
        counted = signs[signs != 0]
        ledger = PaperLedger(bps)
        path = []
        for f, r in zip(forecast, y, strict=True):
            ledger.mark(0.0 if pd.isna(f) else size(f), r)
            path.append(ledger.net)
        ledger.close()
        path[-1] = ledger.net
        curves[name] = path
        daily = curves[name].diff().fillna(path[0]).groupby(days).sum()
        downside = np.sqrt((daily.clip(upper=0) ** 2).mean())
        scaled = daily.mean() * np.sqrt(365)
        metrics[name] = {
            "n": len(active),
            "hit_n": len(counted),
            "ties": len(active) - len(counted),
            "mse": ((active - realized) ** 2).mean(),
            "hit": (counted > 0).mean(),
            "net": ledger.net,
            "gross": ledger.gross,
            "cost": ledger.cost,
            "turnover": ledger.turnover,
            "sharpe": scaled / daily.std() if daily.std() > 0 else np.nan,
            "sortino": scaled / downside if downside > 0 else np.nan,
            "drawdown": (curves[name].cummax().clip(lower=0) - curves[name]).max(),
            "days": len(daily),
        }
    return pd.DataFrame.from_dict(metrics, orient="index"), curves
