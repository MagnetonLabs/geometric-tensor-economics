"""Finite placement test, anchored dealer clearing and risk-limited allocations."""

from dataclasses import dataclass
from itertools import combinations

import numpy as np
from scipy.spatial.distance import pdist, squareform


@dataclass(frozen=True)
class Placement:
    pair_error: float
    spectrum: np.ndarray
    coordinates: np.ndarray | None


def recover(shares, tolerance=1e-9):
    """shares[i,j,k] with j<k gives i's outside share (distinct indices only).
    Null coordinates indicate a failed consistency test. Units absorb lambda.
    """
    x = np.asarray(shares, dtype=float)
    if (
        x.ndim != 3
        or len(set(x.shape)) != 1
        or len(x) < 3
        or not np.isfinite(tolerance)
        or tolerance < 0
    ):
        raise ValueError("Need n by n by n shares, n>=3, and a nonnegative tolerance")
    n = len(x)

    def odds(i, j, k):
        a = x[i, min(j, k), max(j, k)]
        if not 0 < a <= 0.5:
            raise ValueError("Outside share must lie in (0, 0.5]")
        return np.log1p(-a) - np.log(a)

    d = np.zeros((n, n))
    mismatch = 0.0
    for i, j in combinations(range(n), 2):
        lengths = [odds(i, j, k) + odds(j, i, k) for k in range(n) if k not in (i, j)]
        mismatch = max(mismatch, float(np.ptp(lengths)))
        d[i, j] = d[j, i] = np.mean(lengths)
    center = np.eye(n) - np.ones((n, n)) / n
    gram = -0.5 * center @ (d * d) @ center
    values, vectors = np.linalg.eigh(gram)
    if mismatch > tolerance or values.min() < -tolerance:
        return Placement(mismatch, values, None)
    keep = values > max(tolerance**2, n * np.finfo(float).eps * values.max())
    z = vectors[:, keep] * np.sqrt(values[keep])
    if np.max(np.abs(squareform(pdist(z)) - d)) > tolerance:
        return Placement(mismatch, values, None)
    return Placement(mismatch, values, z)


def clear(anchors, weights, shares):
    """Solve the fixed-placement simultaneous equilibrium."""
    v, m, a = (np.asarray(x, float) for x in (anchors, weights, shares))
    if v.ndim != 1 or not v.size or m.shape != (v.size, v.size) or a.shape != v.shape:
        raise ValueError("Unaligned anchors, weights or shares")
    if (
        not all(np.isfinite(x).all() for x in (v, m, a))
        or (m < 0).any()
        or (a < 0).any()
        or (a >= 1).any()
        or not np.allclose(m.sum(1), 1, rtol=0, atol=1e-12)
    ):
        raise ValueError("Expected stochastic weights and shares in [0,1)")
    m = m / m.sum(1, keepdims=True)
    return np.linalg.solve(np.eye(len(v)) - a[:, None] * m, (1 - a) * v)


def allocate(scores, volatility, *, gross=0.5, single=0.2):
    """Inverse-volatility signal weights with caps in units of initial capital."""
    s, v = (np.asarray(x, float) for x in (scores, volatility))
    if (
        s.ndim != 1
        or not s.size
        or s.shape != v.shape
        or not np.isfinite(s).all()
        or not np.isfinite(v).all()
        or (v <= 0).any()
        or not (0 < gross <= 1 and 0 < single <= 0.5)
    ):
        raise ValueError("Check limits, scores and strictly positive volatility")
    w = s / v
    norm = np.abs(w).sum()
    if not np.isfinite(norm):
        raise ValueError("Nonfinite positions")
    return np.clip(w / norm * gross, -single, single) if norm else np.zeros_like(w)
