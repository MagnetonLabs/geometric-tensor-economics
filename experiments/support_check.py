"""Diagnostic deletions on existing artificial paths. No market inputs or model selection."""

from __future__ import annotations

import json
from math import isclose, log
from statistics import mean, stdev

import numpy as np
import pandas as pd

from experiments import v2_synthetic as controls
from gte_ade.v2.information import blocks, center
from gte_ade.v2.predict import predict

PROCEDURES = ("linear", "geometry", "tensor", "gte")
OMIT = (False, True)
EXCLUDE = (0, 300)


def off_support(n: int):
    """Exact 9:1 leader observations in each occupied pair, n copies of ten."""
    if type(n) is not int or n <= 0:
        raise ValueError("Positive integral replications required")
    counts = np.zeros((3, 3, 3))
    counts[0, [0, 2], :] = np.array([9.0, 0, 1]) * n
    counts[2, [0, 2], :] = np.array([1.0, 0, 9]) * n
    log_counts = np.log(counts + 0.5)
    full = center(log_counts)
    # Independently center the two occupied source levels and all three outcomes.
    supported = log_counts[::2, ::2, :].copy()
    for axis in range(3):
        supported -= supported.mean(axis=axis, keepdims=True)
    corner = float(full[2, 2, 2] - full[2, 2, 0])
    exact = log((9 * n + 0.5) / (n + 0.5)) / 3
    if not isclose(corner, exact, abs_tol=1e-12):
        raise ArithmeticError("Unexpected centered contrast")
    return dict(
        per_occupied_pair=10 * n,
        direction_at_positive_corner=corner,
        maximum_on_restricted_table=float(np.max(np.abs(supported))),
    )


def training(path):
    cut = path.train_end
    base = path.base
    changes = path.changes(training_only=True)
    g, t, _ = blocks(base, pd.DataFrame(index=base.index), changes, cut, controls.DELAY)
    target = np.full(len(base), np.nan)
    target[: len(changes)] = changes[:, 0]
    return g, t, target


def forecasts(path, design, exclude, omit):
    """Omit a feature group or early response rows. Keep count histories unchanged."""
    g, t, target = design
    if omit:
        g = g.drop(columns=[f"hellinger{j}" for j in range(3)])
    y = target.copy()
    y[:exclude] = np.nan
    cut = path.train_end
    out = predict(path.base, g, t, y, cut, cut, len(y), controls.DELAY)
    if not all(np.array_equal(np.isfinite(out[k]), path.test) for k in PROCEDURES):
        raise ArithmeticError("Test mask changed")
    return {k: out[k][path.test] for k in PROCEDURES}, int(np.isfinite(y).sum())


def pairs(name, seed):
    path = controls.simulate(name, seed)
    design = training(path)
    runs = {}
    for exclude in EXCLUDE:
        for omit in OMIT:
            q, n = forecasts(path, design, exclude, omit)
            y = path.changes()[path.test, 0]
            losses = {
                k: float(np.mean((forecast - y) ** 2)) for k, forecast in q.items()
            }
            label = f"start_{exclude}_" + ("omit" if omit else "all")
            runs[label] = dict(
                train=n,
                test=len(y),
                mse_bp2=losses,
                added_error_g_bp2=losses["geometry"] - losses["linear"],
                added_error_g_given_t_bp2=losses["gte"] - losses["tensor"],
            )
    return runs


def run():
    standard = json.loads(controls.REPORT.read_text())
    rows = {}
    for name in ("independent", "xor"):
        trials = {str(s): pairs(name, s) for s in controls.SEEDS}
        aggregate = {}
        for label in next(iter(trials.values())):
            values = [v[label]["added_error_g_bp2"] for v in trials.values()]
            aggregate[label] = dict(
                mean_bp2=mean(values),
                sd_bp2=stdev(values),
                mean_g_given_t_bp2=mean(
                    v[label]["added_error_g_given_t_bp2"] for v in trials.values()
                ),
            )
        for model in PROCEDURES:
            actual = mean(v["start_0_all"]["mse_bp2"][model] for v in trials.values())
            old = standard["scenarios"][name]["mse_bp2"][model]["mean"]
            if not isclose(actual, old, rel_tol=1e-10, abs_tol=1e-12):
                raise ArithmeticError("Original synthetic comparison did not replicate")
        rows[name] = dict(trials=trials, summary=aggregate)
    return dict(
        scope="Post hoc synthetic input deletions only. Original market rules are unchanged.",
        leader=[off_support(n) for n in (1, 10, 1000, 10**6)],
        scenarios=rows,
    )


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, sort_keys=True, allow_nan=False))
