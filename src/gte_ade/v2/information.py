"""Earlier, matured outcomes define the directed laws. Prices remain in basis points."""

import hashlib
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.special import rel_entr


def center(log_law):
    """Remove every term missing one of the last three axes."""
    r = np.asarray(log_law, dtype=float)
    if r.ndim < 3 or not np.isfinite(r).all():
        raise ValueError("Expected three finite trailing axes")
    for axis in (-3, -2, -1):
        r = r - r.mean(axis=axis, keepdims=True)
    return r


@dataclass(frozen=True)
class Laws:
    prior: np.ndarray
    a: np.ndarray
    b: np.ndarray
    joint: np.ndarray
    interaction: np.ndarray
    visits: np.ndarray

    def directed(self):
        """Pointwise KL from source-conditioned to own-history law, in nats."""
        return tuple(rel_entr(p, self.prior).sum(axis=1) for p in (self.a, self.b))


def _norm(x):
    return x / x.sum(axis=-1, keepdims=True)


def _levels(v, levels):
    return np.isfinite(v) & (v >= 0) & (v < levels) & (np.floor(v) == v)


def laws(z, a, b, matured, train_end, horizon):
    """z (0..5), a, b (0..2) are discrete histories, NaN signals missing.

    matured contains ternary outcomes ONLY for rows 0 through train_end-h-1.
    Row t can use outcomes for s satisfying s+h < min(t,train_end).
    The half count is on the joint cell and survives all marginalizations.
    """
    z, a, b, y = [np.asarray(x, float) for x in (z, a, b, matured)]
    n = len(z)
    if (
        any(
            not isinstance(q, (int, np.integer)) or isinstance(q, bool)
            for q in (train_end, horizon)
        )
        or not 0 < horizon < train_end <= n
    ):
        raise ValueError("Invalid estimation window")
    stop = train_end - horizon
    if any(v.shape != (n,) for v in (z, a, b)) or y.shape != (stop,):
        raise ValueError("Need aligned inputs and only purged training outcomes")
    for v, k in zip((z, a, b, y), (6, 3, 3, 3), strict=True):
        if not (_levels(v, k) | np.isnan(v)).all():
            raise ValueError("Symbol outside the declared alphabet")
    valid = np.isfinite(z) & np.isfinite(a) & np.isfinite(b)
    obs = np.flatnonzero(valid[:stop] & np.isfinite(y))
    iz, ia, ib = (np.nan_to_num(v).astype(int) for v in (z, a, b))
    # A single cumulative count array for the training segment. No repeated
    # history scan, no lookups at the future target for the current feature.
    history = np.zeros((stop + 1, 6, 3, 3, 3), dtype=np.int32)
    history[obs + 1, iz[obs], ia[obs], ib[obs], y[obs].astype(int)] = 1
    np.cumsum(history, axis=0, out=history)
    count = history[np.clip(np.arange(n) - horizon, 0, stop), iz].astype(float)
    return _decode_counts(count, ia, ib, valid)


def _decode_counts(count, ia, ib, valid):
    n = len(count)
    visits = count.sum((1, 2, 3))
    count += 0.5
    row = np.arange(n)
    prior = _norm(count.sum(axis=(1, 2)))
    one = _norm(count[row, ia, :, :].sum(axis=1))
    two = _norm(count[row, :, ib, :].sum(axis=1))
    joint = _norm(count[row, ia, ib, :])
    gamma = center(np.log(count))[row, ia, ib, :]
    for x in (visits, prior, one, two, joint, gamma):
        x[~valid] = np.nan
    return Laws(prior, one, two, joint, gamma, visits)


def symbols(base):
    """Use only quantities available in the ordinary control matrix."""
    return (
        base[[f"context{j}" for j in range(3)]].to_numpy(float),
        base[[f"symbol{j}" for j in range(3)]].to_numpy(float),
    )


def blocks(base, distances, training_changes, train_end, horizon):
    """Build directed G, third-order T and probabilities for ex-post scoring.

    training_changes is an (train_end-h,3) array of matured venue-specific
    changes. Columns are Coinbase, Kraken, Bitstamp in that order.
    """
    z, source = symbols(base)
    if not distances.index.equals(base.index) or np.shape(training_changes) != (
        train_end - horizon,
        3,
    ):
        raise ValueError("Misaligned distances or training changes")
    edges = {}
    for j in range(3):
        a, b = [i for i in range(3) if i != j]
        law = laws(
            z[:, j],
            source[:, a],
            source[:, b],
            np.sign(training_changes[:, j]) + 1,
            train_end,
            horizon,
        )
        edges[j] = law
    return _edge_features(edges, distances)


def _edge_features(edges, distances):
    g, t = {}, {}
    for j, law in edges.items():
        a, b = [i for i in range(3) if i != j]
        for i, p, d in zip((a, b), (law.a, law.b), law.directed(), strict=True):
            shock = p - law.prior
            g[f"kl{i}_{j}"] = d
            g[f"pressure{i}_{j}"] = shock[:, 2] - shock[:, 0]
            g[f"flat{i}_{j}"] = shock[:, 1]
        g[f"hellinger{j}"] = np.linalg.norm(
            np.sqrt(law.a) - np.sqrt(law.b), axis=1
        ) / np.sqrt(2)
        t[f"direction{j}"] = law.interaction[:, 2] - law.interaction[:, 0]
        t[f"flat{j}"] = law.interaction[:, 1]
    directed = pd.DataFrame(g, index=distances.index)
    return (
        pd.concat([distances, directed], axis=1),
        pd.DataFrame(t, index=distances.index),
        edges,
    )


def diagnostics(edges, observed, score_mask):
    """Realized sign log-score gains conditional on the common marked sample."""
    result = {}
    for j, law in edges.items():
        idx = np.flatnonzero(
            score_mask & np.isfinite(observed[:, j]) & np.isfinite(law.visits)
        )
        y = np.sign(observed[idx, j]).astype(int) + 1
        baseline = law.prior[idx, y]

        def average(x):
            return float(np.mean(x)) if len(x) else None

        result[str(j)] = {
            "n": len(idx),
            "joint_gain_nats": average(np.log(law.joint[idx, y] / baseline)),
        }
        for i, p, d in zip(
            [i for i in range(3) if i != j], (law.a, law.b), law.directed(), strict=True
        ):
            result[str(j)][str(i)] = {
                "avg_conditional_kl_nats": average(d[idx]),
                "observed_gain_nats": average(np.log(p[idx, y] / baseline)),
            }
    return result


@dataclass(frozen=True)
class FrozenLaws:
    """Sufficient statistics fitted using a single training segment only."""

    counts: np.ndarray
    horizon: int

    def __post_init__(self):
        value = np.asarray(self.counts)
        if (
            value.shape != (3, 6, 3, 3, 3)
            or value.dtype.kind not in "iu"
            or (value < 0).any()
            or not isinstance(self.horizon, int)
            or self.horizon <= 0
        ):
            raise ValueError("Invalid frozen count table")
        # Back by immutable bytes so test callers cannot update a view.
        object.__setattr__(
            self,
            "counts",
            np.frombuffer(value.astype("<i8").tobytes(), dtype="<i8").reshape(
                value.shape
            ),
        )

    def fingerprint(self):
        return hashlib.sha256(
            str(self.horizon).encode("ascii") + b"/" + self.counts.tobytes()
        ).hexdigest()

    def occupancy(self):
        result = {}
        for j, c in enumerate(self.counts):
            n = c.sum(axis=-1)
            result[str(j)] = dict(
                observations=int(n.sum()),
                contexts=54,
                empty=int((n == 0).sum()),
                under_five=int((n < 5).sum()),
                minimum=int(n.min()),
                median=float(np.median(n)),
                maximum=int(n.max()),
                empty_outcome_cells=int((c == 0).sum()),
                outcome_counts=c.sum(axis=(0, 1, 2)).tolist(),
            )
        return result

    def apply(self, base, distances):
        z, source = symbols(base)
        if not distances.index.equals(base.index):
            raise ValueError("Misaligned final features")
        for x, k in [(z, 6), (source, 3)]:
            if not (_levels(x, k) | np.isnan(x)).all():
                raise ValueError("Invalid final symbols")
        edges = {}
        for j in range(3):
            a, b = [i for i in range(3) if i != j]
            valid = (
                np.isfinite(z[:, j])
                & np.isfinite(source[:, a])
                & np.isfinite(source[:, b])
            )
            iz, ia, ib = (
                np.nan_to_num(v).astype(int)
                for v in (z[:, j], source[:, a], source[:, b])
            )
            edges[j] = _decode_counts(self.counts[j, iz].astype(float), ia, ib, valid)
        return _edge_features(edges, distances)


def freeze_laws(base, training_changes, horizon):
    """Fit counts using only outcomes that mature strictly before the split."""
    n = len(base) - horizon
    if n <= 0 or np.shape(training_changes) != (n, 3):
        raise ValueError("Expected exactly the purged training outcomes")
    z, source = symbols(base.iloc[:n])
    for x, k in [(z, 6), (source, 3)]:
        if not (_levels(x, k) | np.isnan(x)).all():
            raise ValueError("Invalid training symbols")
    counts = np.zeros((3, 6, 3, 3, 3), dtype=np.int64)
    for j in range(3):
        a, b = [i for i in range(3) if i != j]
        y = np.asarray(training_changes[:, j], float)
        cells = np.column_stack([z[:, j], source[:, a], source[:, b], np.sign(y) + 1])
        good = np.isfinite(cells).all(axis=1) & np.isfinite(y)
        np.add.at(counts[j], tuple(cells[good].astype(int).T), 1)
    return FrozenLaws(counts, horizon)
