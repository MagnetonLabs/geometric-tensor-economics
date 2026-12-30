"""Causal market tensors, directional dependence, and shared-copy valuation."""

import numpy as np
import pandas as pd
from scipy.spatial.distance import pdist
from scipy.special import expit

from .history import VENUES, validate

HORIZONS = (1, 4, 12)


def tensor(prices, horizons=HORIZONS):
    """Positive prices [asset,source,time] -> log returns [asset,source,time,horizon]."""
    x = np.asarray(prices, float)
    if x.ndim != 3 or 0 in x.shape or (x <= 0).any() or np.isinf(x).any():
        raise ValueError("Expect positive prices or NaN")
    log = np.log(x)
    out = np.full((*x.shape, len(horizons)), np.nan)
    for i, h in enumerate(horizons):
        if not isinstance(h, (int, np.integer)) or isinstance(h, bool) or h <= 0:
            raise ValueError("Positive horizons required")
        out[:, :, h:, i] = log[:, :, h:] - log[:, :, :-h]
    return out


def transfer(x, y):
    """Plug-in I(X_prev; Y_next | Y_prev), in bits, for binary directions."""
    x, y = np.asarray(x), np.asarray(y)
    if x.ndim != 1 or x.shape != y.shape or len(x) < 2:
        raise ValueError("Need matching one-dimensional sequences with a transition")
    if not all(np.all((v == 0) | (v == 1)) for v in (x, y)):
        raise ValueError("Need binary directions")
    i, j, k = (np.asarray(v, dtype=int) for v in (x[:-1], y[1:], y[:-1]))
    p = np.bincount(4 * i + 2 * j + k, minlength=8).reshape(2, 2, 2) / len(i)
    numer = p * p.sum((0, 1))
    denom = p.sum(0, keepdims=True) * p.sum(1, keepdims=True)
    keep = p > 0
    return float((p[keep] * np.log2(numer[keep] / denom[keep])).sum())


def graph(window):
    """Rows are sources. Distances use uncentered truncated venue-mode SVD."""
    window = np.asarray(window, dtype=float)
    if (
        window.ndim != 3
        or window.shape[0] != 3
        or window.shape[1] < 2
        or window.shape[2] != len(HORIZONS)
        or not np.isfinite(window).all()
    ):
        raise ValueError("Expected finite returns by 3 venues, time and 3 horizons")
    bins = np.digitize(window, [-0.0005, 0.0005])
    counts = np.eye(3)[bins].sum(axis=1)
    z = np.sqrt((counts + 0.5) / (window.shape[1] + 1.5) / 6).reshape(3, -1)
    u, s, _ = np.linalg.svd(z, full_matrices=False)
    d = pdist(u[:, :2] * s[:2])
    directions = window[:, :, 0] > 0
    flow = np.array(
        [
            [transfer(x, y) if i != j else 0.0 for j, y in enumerate(directions)]
            for i, x in enumerate(directions)
        ]
    )
    return d, pdist(z), flow, s[-1]


def quote(log_prices, distances, lam=8.0):
    """Returns three-site copy cost, fitted quote and independent proxy quote."""
    if (
        np.shape(log_prices) != (3,)
        or np.shape(distances) != (3,)
        or not np.isscalar(lam)
        or not np.isfinite([*log_prices, *distances, lam]).all()
    ):
        raise ValueError("Need finite log prices, distances and penalty")
    x, y, target = log_prices
    a, b, c = distances
    if min(distances) < 0 or 2 * max(distances) > sum(distances) + 1e-12 or lam < 0:
        raise ValueError("Require a metric triangle and nonnegative penalty")
    independent = (b + c) / 2
    marginal = max(0.0, independent - a / 2)
    gap = (x + y) / 2 - target
    return (
        marginal,
        target + expit(-lam * marginal) * gap,
        target + expit(-lam * independent) * gap,
    )


def features(frame):
    validate(frame)
    prices = frame[VENUES].to_numpy()
    volumes = frame[[v + "_volume" for v in VENUES]].to_numpy()
    returns = tensor(prices.T[None])[0]
    rows = []
    for t in range(59, len(frame)):
        window = returns[:, t - 47 : t + 1]
        if not np.isfinite(window).all():
            continue
        d, raw, flow, residual = graph(window)
        logs = np.log(prices[t])
        cost, shared, pair = quote(logs, d)
        _, full, _ = quote(logs, raw)
        row = dict(
            time=frame.index[t],
            gap=logs[:2].mean() - logs[2],
            d01=d[0],
            d02=d[1],
            d12=d[2],
            cost=cost,
            shared=shared - logs[2],
            pair=pair - logs[2],
            full=full - logs[2],
            svd_residual=residual,
            valuation=np.exp(shared),
        )
        for i in range(3):
            for k, h in enumerate(HORIZONS):
                row[f"r{i}_{h}"] = window[i, -1, k]
            row[f"vol{i}"] = np.log1p(volumes[t, i])
            for j in range(3):
                if i != j:
                    row[f"te{i}{j}"] = flow[i, j]
        row["transport"] = sum(
            dist * (flow[i, j] + flow[j, i])
            for dist, (i, j) in zip(d, [(0, 1), (0, 2), (1, 2)])
        )
        rows.append(row)
    if not rows:
        raise ValueError("No complete windows")
    return pd.DataFrame(rows).set_index("time").reindex(frame.index)
