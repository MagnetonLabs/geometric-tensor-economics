"""Recompute the V2 forecast comparisons independently from private forecasts.

Only the published decision protocol, the statistics specification and supplied
predictions are inputs. This module does not load models, tape data or GTE code.
"""

import argparse
import csv
import json
import math
from pathlib import Path

import numpy as np

TARGETS = ("consensus", "coinbase")
HORIZONS = ("1", "5", "30")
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
MODELS = ORDINARY + ("geometry", "tensor", "gte", "boost_gte")
INFORMATION = (
    "A",
    "B",
    "C",
    "D",
    "prices_depth",
    "prices_depth_quotes",
    "without_depth",
    "without_quotes",
    "without_trades",
    "without_coinbase",
    "without_kraken",
    "without_bitstamp",
    "product",
)
DRAWS = 4999
SEED = 1729
EPS64 = 64 * np.finfo(float).eps


def _number(field):
    if field == "":
        return math.nan
    result = float(field)
    if not math.isfinite(result):
        raise ValueError("Only empty cells may indicate missing numbers")
    return result


def _clock(path, models):
    groups = {(target, h): {} for target in TARGETS for h in HORIZONS}
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        rows = csv.DictReader(f, strict=True)
        header = rows.fieldnames or []
        required = {"target", "horizon", "second", "y", *models}
        if len(header) != len(set(header)) or not required.issubset(header):
            raise ValueError("Missing or duplicated forecast columns")
        for row in rows:
            try:
                if None in row or None in row.values():
                    raise ValueError("Malformed forecast row")
                key = row["target"], row["horizon"]
                if (
                    key not in groups
                    or not row["second"].isascii()
                    or not row["second"].isdecimal()
                ):
                    raise ValueError(
                        "Expected a valid target, horizon and integer second"
                    )
                second = int(row["second"])
                if second in groups[key]:
                    raise ValueError("Duplicate target, horizon and second")
                if row["zero"] and _number(row["zero"]) != 0:
                    raise ValueError("Nonzero no-change forecast")
                groups[key][second] = [_number(row[name]) for name in ("y", *models)]
            except ValueError as exc:
                raise ValueError(f"Forecast line {rows.line_num}: {exc}") from exc
    t = len(groups["consensus", "1"])
    output = {}
    for key, entries in groups.items():
        if not t or len(entries) != t or max(entries) != t - 1:
            raise ValueError("All six series need the entire same zero-based calendar")
        matrix = np.array([entries[i] for i in range(t)])
        if np.isfinite(matrix[-int(key[1]) :, 0]).any():
            raise ValueError("Outcome outside the end of the final session")
        output[key] = matrix
        entries.clear()
    return t, output


def _losses(matrix, models):
    complete = np.isfinite(matrix[:, 1:]).all(axis=1)
    marked = np.isfinite(matrix[:, 0])
    matched = marked & complete
    counts = {
        "scheduled": len(matrix),
        "marked": int(marked.sum()),
        "predicted": int(complete.sum()),
        "partial": int((np.isfinite(matrix[:, 1:]).any(axis=1) & ~complete).sum()),
        "n": int(matched.sum()),
    }
    losses = {}
    for j, name in enumerate(models, start=1):
        path = np.full(len(matrix), np.nan)
        path[matched] = np.square(matrix[matched, 0] - matrix[matched, j])
        losses[name] = path
    return counts, losses


def _mean(values):
    return math.fsum(values) / len(values) if len(values) else None


def _rolling(values, length):
    """Explicit circular convolution, one sum for every possible start."""
    wrapped = np.r_[values, values[: length - 1]]
    return np.convolve(wrapped, np.ones(length, dtype=values.dtype), mode="valid")


def _resample(values, block, starts):
    sums = _rolling(values, block)
    if tail := len(values) % block:
        sampled = sums[starts[:, :-1]].sum(axis=1)
        sampled += _rolling(values, tail)[starts[:, -1]]
    else:
        sampled = sums[starts].sum(axis=1)
    return sums, sampled


def _test(x, block, starts):
    t = len(x)
    present = np.isfinite(x)
    d = x[present]
    n = len(d)
    full = t // block
    active = int(
        np.count_nonzero(
            (present & (x != 0))[: full * block].reshape(full, block).any(axis=1)
        )
    )
    mean = _mean(d)
    result = dict(
        scheduled=t,
        n=n,
        coverage=n / t,
        mean=mean,
        full_blocks=full,
        active_blocks=active,
        p_raw=None,
        p_holm=None,
        lower=None,
        upper=None,
        significant=False,
        improved=False,
    )
    if not n:
        return dict(result, status="no_pairs")
    if d.min() == d.max():
        return dict(result, status="constant")
    if active < 10:
        return dict(result, status="insufficient_blocks")

    centered = np.where(present, x - mean, 0.0)
    tol = EPS64 * np.abs(centered).max()
    rolls, totals = _resample(centered, block, starts)
    _, counts = _resample(present.astype(np.int64), block, starts)
    if np.ptp(rolls) <= tol * block or counts.min() == 0:
        return dict(result, status="unusable_resamples")
    shifts = totals / counts
    if np.ptp(shifts) <= tol:
        return dict(result, status="unusable_resamples")
    low, high = np.quantile(mean + shifts, [0.025, 0.975])
    threshold = abs(mean) - EPS64 * math.sqrt(t) * np.abs(d).max()
    extreme = int(np.count_nonzero(np.abs(shifts) >= threshold))
    return dict(
        result,
        status="ok",
        lower=float(low),
        upper=float(high),
        p_raw=(1 + extreme) / (1 + len(starts)),
    )


def _holm(contrasts):
    ordered = sorted(
        (entry for entry in contrasts.values() if entry["p_raw"] is not None),
        key=lambda item: item["p_raw"],
    )
    adjusted = 0
    for rank, item in enumerate(ordered):
        adjusted = max(adjusted, (len(contrasts) - rank) * item["p_raw"])
        item["p_holm"] = min(adjusted, 1.0)
        item["significant"] = adjusted <= 0.05
        item["improved"] = item["significant"] and item["mean"] > 0


def _comparisons(winner):
    return {
        "combined": ("linear", "gte"),
        "tensor": ("geometry", "gte"),
        "geometry": ("tensor", "gte"),
        "trees": ("boost", "boost_gte"),
        "zero": ("zero", "gte"),
        "winner": (winner, "gte"),
    }


def reconstruct(path, development_winners, *, block=120):
    """Return JSON-safe common-mask scores and the full prespecified family."""
    return _rebuild(path, development_winners, block, information=False)


def reconstruct_information(path, development_winners, *, block=120):
    """Score the extra columns, with separate five- and 23-test corrections."""
    return _rebuild(path, development_winners, block, information=True)


def _effects(loss):
    a, b, c, d = (loss[name] for name in "ABCD")
    return {
        "data_simple": a - c,
        "data_advanced": b - d,
        "representation_prices": a - b,
        "representation_rich": c - d,
        "interaction": (c - d) - (a - b),
    }


def _rebuild(path, development_winners, block, *, information):
    if (
        not isinstance(development_winners, dict)
        or development_winners.keys() != set(HORIZONS)
        or any(name not in ORDINARY for name in development_winners.values())
    ):
        raise ValueError("Supply an ordinary development winner for each horizon")
    if type(block) is not int or block not in (60, 120, 300):
        raise ValueError("Choose block 120 or sensitivity block 60 or 300")

    models = MODELS + INFORMATION if information else MODELS
    t, panels = _clock(path, models)
    starts = np.random.default_rng(SEED).integers(t, size=(DRAWS, math.ceil(t / block)))
    scores, clock, contrasts, extra = {}, {}, {}, {}
    with np.errstate(invalid="raise", over="raise"):
        for (target, h), panel in panels.items():
            counts, losses = _losses(panel, models)
            clock.setdefault(target, {})[h] = counts
            scores.setdefault(target, {})[h] = {
                model: {"n": counts["n"], "mse_bp2": _mean(loss[np.isfinite(loss)])}
                for model, loss in losses.items()
                if not information or model in INFORMATION
            }
            if target == "consensus":
                for name, (left, right) in _comparisons(development_winners[h]).items():
                    row = _test(losses[left] - losses[right], block, starts)
                    contrasts[f"{h}_{name}"] = dict(row, control=left, candidate=right)
                if information and h == "5":
                    extra = {
                        name: _test(effect, block, starts)
                        for name, effect in _effects(losses).items()
                    }
    if information:
        # Do not overwrite the five-test adjustment with the joint one.
        joint = contrasts | {name: row.copy() for name, row in extra.items()}
        _holm(extra)
        _holm(joint)
        return dict(
            scores=scores,
            clock=clock,
            contrasts=extra,
            joint=joint,
            block=block,
            draws=DRAWS,
            seed=SEED,
        )
    _holm(contrasts)
    return dict(
        scores=scores,
        clock=clock,
        contrasts=contrasts,
        block=block,
        draws=DRAWS,
        seed=SEED,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="Private full-grid prediction CSV")
    parser.add_argument(
        "--winners",
        required=True,
        type=json.loads,
        help="Fixed development winners as a JSON object keyed by horizon",
    )
    parser.add_argument("--block", type=int, choices=(60, 120, 300), default=120)
    parser.add_argument(
        "--information",
        action="store_true",
        help="Score the four cells and ablations with both Holm families",
    )
    args = parser.parse_args()
    run = reconstruct_information if args.information else reconstruct
    print(
        json.dumps(
            run(args.path, args.winners, block=args.block),
            allow_nan=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
