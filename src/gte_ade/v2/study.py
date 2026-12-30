"""Locked holdout design. New recordings share no rolling history with development."""

from dataclasses import dataclass
from math import ceil

import numpy as np
import pandas as pd

from .information import diagnostics
from .panel import HORIZONS, TARGETS, VENUES
from .predict import MODELS, freeze
from .statistics import power_plan
from .value import SIMPLE, contrasts, fit_views, training_inputs

ORDINARY = (
    "zero",
    "raw_spread",
    "volume",
    "kalman",
    "imbalance",
    "lead_lag",
    "var",
    "linear",
    "boost",
)
MAIN = (*MODELS, "zero", "raw_spread", "volume", "kalman")
INFORMATION = (*SIMPLE, "B", "D")
ALL = (*MAIN, *INFORMATION)
INITIAL = 1800
FOLD = 900
DEVELOPMENT = INITIAL + 4 * FOLD
MINIMUM = 7200
MAXIMUM = 43200


def duration(required):
    if required is None:
        return MAXIMUM
    if not isinstance(required, int) or isinstance(required, bool) or required < 1:
        raise ValueError("Expected a positive integer planning duration")
    return min(MAXIMUM, max(MINIMUM, (ceil(required / 1800) + 1) * 1800))


def losses(frame):
    """Matched scoring is impossible if even one forecast uses a different mask."""
    present = np.isfinite(frame[list(ALL)].to_numpy())
    if (present.any(axis=1) != present.all(axis=1)).any():
        raise ValueError("Unmatched predictions")
    y = frame.y.to_numpy()
    return {name: (y - frame[name].to_numpy()) ** 2 for name in ALL}


def mean(x):
    valid = np.isfinite(x)
    return float(np.mean(x[valid])) if valid.any() else None


def _mse(frame):
    loss = losses(frame)
    return dict(
        scheduled=len(frame),
        predicted=int(np.isfinite(frame.linear).sum()),
        n=int(np.isfinite(loss["linear"]).sum()),
        mse_bp2={k: mean(v) for k, v in loss.items()},
    )


def pooled_winners(folds):
    winners = {}
    for h in HORIZONS:
        row = _mse(folds["consensus", h])
        if not row["n"]:
            raise ValueError(f"No comparable development data at horizon {h}")
        winners[str(h)] = min(ORDINARY, key=lambda k: (row["mse_bp2"][k], k))
    return winners


def contrasts_v2(folds, winners):
    result = {}
    for h in HORIZONS:
        loss = losses(folds["consensus", h])
        winner = winners[str(h)]
        if winner not in ORDINARY:
            raise ValueError("Invalid reference model")
        for name, control in (
            ("combined", "linear"),
            ("tensor", "geometry"),
            ("geometry", "tensor"),
            ("trees", "boost"),
            ("zero", "zero"),
            ("winner", winner),
        ):
            result[f"{h}_{name}"] = (
                loss[control] - loss["boost_gte" if name == "trees" else "gte"]
            )
    return result


def planning(folds):
    x = losses(folds["consensus", 5])
    if len(x["linear"]) != DEVELOPMENT - INITIAL:
        raise ValueError("Plan on the 3600 out-of-fold seconds only")

    def plan(d, base, family):
        level = mean(x[base])
        if level is None or level <= 0:
            return dict(status="unavailable_reference", required_seconds=None)
        return power_plan(d, 0.01 * level, family=family)

    primary = plan(x["linear"] - x["gte"], "linear", 18)
    info = {
        k: plan(d, "C" if k == "representation_rich" else "A", 5)
        for k, d in contrasts(x).items()
    }
    return dict(
        primary=primary, information=info, seconds=duration(primary["required_seconds"])
    )


@dataclass(frozen=True)
class Fitted:
    encoder: object
    main: dict
    cells: dict
    horizon: int

    def metadata(self):
        return dict(
            laws=self.encoder.metadata(),
            models={
                k: dict(
                    estimated_on=self.cells[k].n,
                    main_sha256=self.main[k].fingerprint(),
                    views_sha256=self.cells[k].fingerprint(),
                )
                for k in TARGETS
            },
        )

    def forecast(self, base, distances, simple):
        x = self.encoder.apply(base, distances)
        pred = {}
        for k in TARGETS:
            values = self.cells[k].forecast(x)
            values.update(self.main[k].forecast(*x.for_main()))
            valid = np.isfinite(values["linear"])
            for name, p in simple[k].items():
                values[name] = np.where(valid, p, np.nan)
            pred[k] = pd.DataFrame(values, columns=list(ALL))
            if (pred[k].notna().all(axis=1).to_numpy() != valid).any() or pred[k].loc[
                ~valid
            ].notna().any(axis=None):
                raise ValueError("Mismatched eligibility")
        return pred, x.edges


def train(panel, end, h):
    """Input histories and downstream targets are truncated at a strict fold boundary."""
    if not 0 < h < end <= len(panel):
        raise ValueError("Invalid training endpoint")
    mature = panel.changes(h)[: end - h].copy()
    x, code = training_inputs(
        panel.base.iloc[:end], panel.distances.iloc[:end], h, mature
    )
    main, cells = {}, {}
    for target in TARGETS:
        y = panel.outcome(target, h)[:end].copy()
        y[-h:] = np.nan
        cells[target] = fit_views(x, y, h)
        main[target] = freeze(*x.for_main(), y, h)
    return Fitted(code, main, cells, h)


def segment(panel, fitted, start, end):
    """Compute forecasts on inputs first, then join the separate observed labels."""
    if not 0 <= start < end <= len(panel):
        raise ValueError("Invalid segment")
    interval = slice(start, end)
    base = panel.base.iloc[interval].reset_index(drop=True)
    distance = panel.distances.iloc[interval].reset_index(drop=True)
    simple = {
        target: {k: x[interval] for k, x in panel.simple(target).items()}
        for target in TARGETS
    }
    pred, edges = fitted.forecast(base, distance, simple)
    h = fitted.horizon
    for target, frame in pred.items():
        frame["y"] = panel.outcome(target, h)[interval]
        frame["previous"] = panel.moves(target)[interval]
        frame["variation"] = base[["variation0", "variation1", "variation2"]].sum(
            axis=1, min_count=3
        )
        frame["passage"] = panel.first_passage(target)[interval]
        frame["second"] = np.arange(start, end)
        frame["horizon"] = h
        frame["target"] = target
    valid = np.isfinite(losses(pred["consensus"])["linear"])
    if not np.array_equal(valid, np.isfinite(losses(pred["coinbase"])["linear"])):
        raise ValueError("Expected a common three-venue mark")
    return pred, diagnostics(edges, panel.changes(h)[interval], valid)


def development(panel):
    if len(panel) != DEVELOPMENT:
        raise ValueError("Development needs exactly 5400 scheduled decisions")
    series = {(t, h): [] for t in TARGETS for h in HORIZONS}
    folds = []
    for start in range(INITIAL, DEVELOPMENT, FOLD):
        end = start + FOLD
        row = {"start": start, "end_exclusive": end, "horizons": {}}
        for h in HORIZONS:
            fitted = train(panel, start, h)
            pred, edges = segment(panel, fitted, start, end)
            row["horizons"][str(h)] = dict(
                fit=fitted.metadata(),
                edges=edges,
                scores={t: _mse(pred[t]) for t in TARGETS},
            )
            for t in TARGETS:
                series[t, h].append(pred[t])
        folds.append(row)
    out = {k: pd.concat(v, ignore_index=True) for k, v in series.items()}
    models = {h: train(panel, DEVELOPMENT, h) for h in HORIZONS}
    summary = dict(
        quality=panel.quality,
        folds=folds,
        pooled={t: {str(h): _mse(out[t, h]) for h in HORIZONS} for t in TARGETS},
        winners=pooled_winners(out),
        planning=planning(out),
        fitted={str(h): fit.metadata() for h, fit in models.items()},
    )
    return out, models, summary


def evaluate(panel, models):
    paths, edges = {}, {}
    for h in HORIZONS:
        if h != models[h].horizon:
            raise ValueError("Inconsistent fit horizon")
        pred, edges[str(h)] = segment(panel, models[h], 0, len(panel))
        for t in TARGETS:
            paths[t, h] = pred[t]
    return paths, edges


def redundancy(panel):
    """Descriptive, pairwise dependence checks on the same decision rows."""
    from itertools import combinations

    source = panel.base.dropna()
    result = {}
    for col in (
        "r",
        "symbol",
        "ofi",
        "imb",
        "buy_qty",
        "sell_qty",
        "updates",
        "spread",
    ):
        fields = [f"{col}{i}_0" if col == "r" else f"{col}{i}" for i in range(3)]
        data = source[fields]
        result[col] = {}
        for i, j in combinations(range(3), 2):
            x = data.iloc[:, i].to_numpy()
            y = data.iloc[:, j].to_numpy()
            r = None
            if len(x) and np.ptp(x) > 0 and np.ptp(y) > 0:
                r = float(np.corrcoef(x, y)[0, 1])
            result[col][VENUES[i] + "_" + VENUES[j]] = dict(
                n=len(x), pearson=r, identical=int((x == y).sum())
            )
    return result
