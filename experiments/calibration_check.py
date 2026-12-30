"""Recompute held-out scoring diagnostics from the sealed CSV export and report.

Offline only. Never load a model, open an exchange recording or write a file.
"""

import argparse
import csv
import hashlib
import io
import json
import math
from itertools import product
from pathlib import Path

import numpy as np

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
    "zero",
    "raw_spread",
    "volume",
    "kalman",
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
TARGETS = ("consensus", "coinbase")
HORIZONS = (1, 5, 30)
PANELS = tuple(product(TARGETS, HORIZONS))
FIELDS = ("y", "variation", "previous", "passage", *MODELS)
PROBABILITY = tuple(
    f"{name}_{suffix}"
    for name in MODELS
    for suffix in ("p_up", "p_reversal", "lo", "hi")
)
TIMING = tuple(f"passage_{i}" for i in range(5))
LABELS = ["1s", "2-5s", "6-30s", "no_hit", "unresolved"]
ABS_TOL = 1e-9
REL_TOL = 1e-10


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _number(x):
    _require(type(x) in (int, float) and math.isfinite(x), "expected a finite number")
    return x


def _object(pairs):
    obj = dict(pairs)
    _require(len(obj) == len(pairs), "duplicate JSON key")
    return obj


def _keys(obj, names, where):
    _require(
        type(obj) is dict and obj.keys() == set(names), f"unexpected keys in {where}"
    )


def _report(path):
    obj = json.loads(
        Path(path).read_text(encoding="utf-8"),
        object_pairs_hook=_object,
        parse_float=lambda v: _number(float(v)),
        parse_constant=_number,
    )
    _require(
        type(obj) is dict and type(obj["schema"]) is int and obj["schema"] == 1,
        "unsupported report schema",
    )
    n = obj["quality"]["scheduled"]
    _require(type(n) is int and 7 <= n <= 43200, "invalid schedule")
    _require(
        _number(obj["volatility_threshold_bp"]) >= 0, "negative variation threshold"
    )
    hashes = obj["export_sha256"]
    _keys(
        hashes,
        {"predictions.csv", *(f"uncertainty-{t}-{h}.csv" for t, h in PANELS)},
        "export digests",
    )
    _require(
        hashes["predictions.csv"] == obj["forecast_sha256"],
        "prediction digests disagree",
    )
    return obj


def _rows(directory, name, hashes, fields, *, predictions=False):
    # Parse the exact bytes whose digest was checked. Never use report keys as paths.
    path = directory / name
    _require(not path.is_symlink() and path.is_file(), f"missing or linked {name}")
    data = path.read_bytes()
    _require(
        hashlib.sha256(data).hexdigest() == hashes[name], f"digest mismatch in {name}"
    )
    with io.TextIOWrapper(io.BytesIO(data), encoding="utf-8", newline="") as handle:
        records = csv.reader(handle, strict=True)
        header = next(records, [])
        keys = ("target", "horizon", "second") if predictions else ("second",)
        _require(
            len(header) == len(set(header)) and set(header) == set((*keys, *fields)),
            f"unexpected columns in {name}",
        )
        index = [header.index(k) for k in (*keys, *fields)]
        for row in records:
            _require(
                len(row) == len(header),
                f"bad row width in {name} at line {records.line_num}",
            )
            yield [row[j] for j in index]


def _parse(fields):
    try:
        values = [float(s) if s else math.nan for s in fields]
    except ValueError:
        raise ValueError("malformed numeric CSV cell") from None
    _require(
        all(not s or math.isfinite(x) for x, s in zip(values, fields, strict=True)),
        "only an empty field can represent a missing value",
    )
    return values


def _predictions(directory, hashes, n):
    counts = dict.fromkeys(PANELS, 0)
    matrices = {key: np.empty((n, len(FIELDS))) for key in PANELS}
    panels = {(target, str(h)): (target, h) for target, h in PANELS}
    for target, h, second, *values in _rows(
        directory, "predictions.csv", hashes, FIELDS, predictions=True
    ):
        key = panels.get((target, h))
        _require(key is not None, "unknown target or horizon")
        i = counts[key]
        _require(i < n and second == str(i), f"invalid calendar at {key} row {i}")
        matrices[key][i] = _parse(values)
        counts[key] += 1
    _require(set(counts.values()) == {n}, "incomplete prediction calendar")
    return {
        key: dict(zip(FIELDS, matrix.T, strict=True))
        for key, matrix in matrices.items()
    }


def _uncertainty(directory, hashes, n, target, h):
    name = f"uncertainty-{target}-{h}.csv"
    fields = PROBABILITY + TIMING if h == 5 else PROBABILITY
    matrix = np.empty((n, len(fields)))
    count = 0
    for second, *values in _rows(directory, name, hashes, fields):
        _require(
            count < n and second == str(count), f"invalid calendar in {name} at {count}"
        )
        matrix[count] = _parse(values)
        count += 1
    _require(count == n, f"incomplete calendar in {name}")
    return dict(zip(fields, matrix.T, strict=True))


def _same(actual, expected, field):
    _require(np.array_equal(actual, expected, equal_nan=True), f"inconsistent {field}")


def _paths(tables):
    """Rebuild path eligibility, lagged sign, horizon marks and passage from 1s increments."""
    variation = tables["consensus", 1]["variation"]
    eligible = np.isfinite(variation)
    _require(
        eligible.any() and np.all(variation[eligible] >= 0),
        "missing or negative variation",
    )
    observed = np.isfinite(tables["consensus", 1]["y"])
    # from_frames always marks the very first scheduled interval as partial.
    # The final forward change has no endpoint inside the observation grid.
    _require(not observed[0], "first scheduled mark must be partial")
    _require(not observed[-1], "one-second path outside the session")
    setup = np.zeros(len(observed), bool)
    setup[5:] = np.lib.stride_tricks.sliding_window_view(observed[:-1], 5).all(axis=1)
    _same(eligible, setup, "six-mark setup")
    for target in TARGETS:
        dy = tables[target, 1]["y"]
        _same(np.isfinite(dy), observed, "one-second masks across targets")
        previous = np.zeros(len(dy))
        for i, move in enumerate(dy[:-1], 1):
            if math.isfinite(move):
                previous[i] = np.sign(move) if move else previous[i - 1]
        # Extend the contiguous prefix one second at a time. A gap after
        # the first threshold crossing does not invalidate the crossing.
        change = np.zeros(len(dy))
        passage = np.full(len(dy), np.nan)
        for step in range(1, 31):
            count = max(0, len(dy) - step)
            change[count:] = np.nan
            change[:count] += dy[step - 1 : step - 1 + count]
            hit = np.isnan(passage) & (np.abs(change) >= 1)
            passage[hit] = 0 if step == 1 else 1 if step <= 5 else 2
            if step in HORIZONS:
                y = tables[target, step]["y"]
                _require(
                    np.allclose(y, change, atol=ABS_TOL, rtol=REL_TOL, equal_nan=True),
                    f"inconsistent {target} {step}s changes",
                )
        passage[np.isnan(passage) & np.isfinite(change)] = 3
        for h in HORIZONS:
            row = tables[target, h]
            _same(row["variation"], variation, "variation across panels")
            _same(row["previous"], previous, "previous move")
            _same(row["passage"], passage, "first passage")
            for key in MODELS:
                _same(np.isfinite(row[key]), eligible, f"{key} forecast mask")
            _require(np.all(row["zero"][eligible] == 0), "invalid no-change forecast")
    return eligible


def _mean(x):
    return math.fsum(x) / len(x) if len(x) else None


def _probability(p):
    _require(np.all((p >= 0) & (p <= 1)), "probability outside [0,1]")


def _cdf(q, p):
    # A single residual CDF per model and horizon yields a monotone forecast,
    # constant at equal point predictions. This does not reconstruct the CDF.
    order = np.argsort(q)
    jumps = np.diff(p[order])
    _require(
        np.all(jumps >= 0) and np.all(jumps[np.diff(q[order]) == 0] == 0),
        "inconsistent residual probabilities",
    )


def _score(table, extra, key, eligible):
    previous = table["previous"]
    up, rev, lo, hi = (
        extra[f"{key}_{field}"] for field in ("p_up", "p_reversal", "lo", "hi")
    )
    for a in (up, lo, hi):
        _same(np.isfinite(a), eligible, "uncertainty mask")
    reversal_mask = eligible & (previous != 0)
    _same(np.isfinite(rev), reversal_mask, "reversal mask")
    _probability(up[eligible])
    _probability(rev[reversal_mask])
    after_fall = eligible & (previous < 0)
    after_rise = eligible & (previous > 0)
    _same(rev[after_fall], up[after_fall], "reversal after a decline")
    _require(
        np.all(rev[after_rise] + up[after_rise] <= 1 + 1e-14),
        "incompatible up and down probabilities",
    )
    q = table[key]
    _cdf(q[eligible], up[eligible])
    _cdf(-q[after_rise], rev[after_rise])
    _require(np.all(lo[eligible] <= hi[eligible]), "inverted interval")
    for bound in (lo, hi):
        offset = bound[eligible] - q[eligible]
        _require(
            np.allclose(offset, offset[0], atol=ABS_TOL, rtol=REL_TOL),
            "inconsistent residual interval offsets",
        )
    marked = np.isfinite(table["y"])
    keep = eligible & marked
    y = table["y"][keep]
    estimate = q[keep]
    n = len(y)
    error = estimate - y
    mse = _mean(np.square(error))
    signed = (y != 0) & (estimate != 0)
    hit = _mean(np.signbit(y[signed]) == np.signbit(estimate[signed]))
    p = up[keep]
    positive = y > 0
    bin_id = np.minimum(np.floor(10 * p).astype(int), 9)
    calibration = []
    weighted = []
    for i in range(10):
        mask = bin_id == i
        count = int(mask.sum())
        predicted = _mean(p[mask])
        realized = _mean(positive[mask])
        if count:
            weighted.append(count * abs(predicted - realized))
        calibration.append(
            dict(
                low=i / 10,
                high=(i + 1) / 10,
                n=count,
                predicted=predicted,
                realized=realized,
            )
        )
    reverse = marked & reversal_mask
    yr = table["y"][reverse]
    opposite = (yr != 0) & (np.signbit(yr) != np.signbit(previous[reverse]))
    pr = rev[reverse]
    return dict(
        scheduled=len(q),
        n=n,
        coverage=n / len(q),
        mse_bp2=mse,
        rmse_bp=math.sqrt(mse) if n else None,
        mae_bp=_mean(abs(error)),
        bias_bp=_mean(error),
        hit_n=int(signed.sum()),
        ties=n - int(signed.sum()),
        hit=hit,
        brier_n=n,
        brier=_mean((p - positive) ** 2),
        calibration=calibration,
        ece=math.fsum(weighted) / n if n else None,
        interval_n=n,
        interval_width_bp=_mean(hi[keep] - lo[keep]),
        interval_coverage=_mean((lo[keep] <= y) & (y <= hi[keep])),
        reversal=dict(
            n=len(pr),
            predicted=_mean(pr),
            observed=_mean(opposite),
            brier=_mean((pr - opposite) ** 2),
        ),
    )


def _groups(variation, threshold):
    return {"low": variation <= threshold, "high": variation > threshold}


def _regimes(table, threshold):
    out = {}
    for name, group in _groups(table["variation"], threshold).items():
        valid = group & np.isfinite(table["y"])
        losses = {k: _mean((table[k][valid] - table["y"][valid]) ** 2) for k in MODELS}
        out[name] = dict(n=int(valid.sum()), mse_bp2=losses)
    return out


def _passage(table, extra, eligible, threshold):
    probabilities = np.column_stack([extra[k] for k in TIMING])
    for column in probabilities.T:
        _same(np.isfinite(column), eligible, "passage probability mask")
    _probability(probabilities[eligible])
    _require(
        np.allclose(probabilities[eligible].sum(axis=1), 1, rtol=0, atol=1e-12),
        "passage probabilities do not sum to one",
    )
    codes = np.where(np.isnan(table["passage"]), 4, table["passage"]).astype(int)
    out = {"labels": LABELS}
    for name, mask in _groups(table["variation"], threshold).items():
        values = probabilities[mask]
        observed = np.bincount(codes[mask], minlength=5).tolist()
        predicted, brier = None, None
        if len(values):
            _require(
                np.all(values == values[0]),
                "passage distribution varies within a regime",
            )
            predicted = values[0].tolist()
            # Score the actual outcome against every exported probability,
            # including the fifth category when the path was interrupted.
            terms = [(values[:, i] - (codes[mask] == i)) ** 2 for i in range(5)]
            brier = math.fsum(math.fsum(x) for x in terms) / len(values)
        out[name] = dict(
            n=len(values), observed=observed, predicted=predicted, brier=brier
        )
    return out


def _compare(expected, reported, path, errors):
    """Require the complete field set, including empty bins and null statistics."""
    if isinstance(expected, dict):
        _keys(reported, expected, path)
        for name, value in expected.items():
            _compare(value, reported[name], f"{path}.{name}", errors)
    elif isinstance(expected, list):
        _require(
            type(reported) is list and len(reported) == len(expected),
            f"shape mismatch at {path}",
        )
        for i, (x, y) in enumerate(zip(expected, reported, strict=True)):
            _compare(x, y, f"{path}[{i}]", errors)
    elif type(expected) is float:
        y = _number(reported)
        _require(
            math.isclose(expected, y, abs_tol=ABS_TOL, rel_tol=REL_TOL),
            f"mismatch at {path}",
        )
        errors.append(abs(expected - y))
    else:
        _require(
            type(expected) is type(reported) and reported == expected,
            f"mismatch at {path}",
        )


def _run(report, directory):
    n = report["quality"]["scheduled"]
    cut = report["volatility_threshold_bp"]
    hashes = report["export_sha256"]
    tables = _predictions(directory, hashes, n)
    eligible = _paths(tables)
    count = int(eligible.sum())
    _require(
        type(report["quality"]["observations"]) is int
        and report["quality"]["observations"] == count,
        "eligible row count differs from report",
    )
    for section in ("scores", "regimes", "time_to_movement"):
        _keys(report[section], TARGETS, section)
    scores, regimes, timing = {}, {}, {}
    empty = []
    for target, h in PANELS:
        table = tables[target, h]
        extra = _uncertainty(directory, hashes, n, target, h)
        values = {}
        for model in MODELS:
            try:
                values[model] = _score(table, extra, model, eligible)
            except ValueError as exc:
                raise ValueError(f"{target} {h}s {model}: {exc}") from exc
        scores.setdefault(target, {})[str(h)] = values
        regimes.setdefault(target, {})[str(h)] = _regimes(table, cut)
        if h == 5:
            passage = _passage(table, extra, eligible, cut)
            for label in ("low", "high"):
                if passage[label]["n"] == 0:
                    # The development table for an unused group is absent from
                    # the export. Validate only the reported probability simplex.
                    published = report["time_to_movement"][target][label]["predicted"]
                    _require(
                        type(published) is list
                        and len(published) == 5
                        and all(0 <= _number(x) <= 1 for x in published)
                        and abs(math.fsum(published) - 1) < 1e-12,
                        "invalid unused passage law",
                    )
                    empty.append(f"{target}.{label}")
                    del passage[label]["predicted"]
            timing[target] = passage
    errors = []
    _compare(scores, report["scores"], "scores", errors)
    _compare(regimes, report["regimes"], "regimes", errors)
    # Skip exactly one field for each unsupported group. Its shape and
    # normalization have already been checked above.
    for target in TARGETS:
        published = report["time_to_movement"][target].copy()
        for label in ("low", "high"):
            if f"{target}.{label}" in empty:
                published[label] = dict(published[label])
                del published[label]["predicted"]
        _compare(timing[target], published, f"time_to_movement.{target}", errors)
    canonical = json.dumps(
        report, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return dict(
        status="matched",
        report_sha256=hashlib.sha256(canonical.encode()).hexdigest(),
        scheduled=n,
        eligible=count,
        exports=len(hashes),
        scored={h: rows["zero"]["n"] for h, rows in scores["consensus"].items()},
        model_scores=len(PANELS) * len(MODELS),
        calibration_bins=10 * len(PANELS) * len(MODELS),
        regime_losses=2 * len(PANELS) * len(MODELS),
        passage_groups=2 * len(TARGETS),
        unverified_passage_laws=empty,
        abs_tol=ABS_TOL,
        rel_tol=REL_TOL,
        max_abs_discrepancy=max(errors, default=None),
        scope="Held-out scoring from seven exports, conditional on the reported variation cutoff. No source, training, execution or statistical-test replay.",
    )


def check(report_path, exports):
    """Compare private exported CSVs with a completed report. Return aggregates only."""
    try:
        with np.errstate(over="raise", invalid="raise", divide="raise"):
            return _run(_report(report_path), Path(exports))
    except (
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        ArithmeticError,
        RecursionError,
        csv.Error,
    ) as exc:
        raise ValueError(
            "Malformed report, invalid CSV or undefined calculation"
        ) from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--report", type=Path, required=True, help="Completed report.json"
    )
    parser.add_argument(
        "--exports",
        type=Path,
        required=True,
        help="Private directory of seven study CSVs",
    )
    args = parser.parse_args()
    try:
        result = check(args.report, args.exports)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Calibration check failed: {exc}\n")
    print(json.dumps(result, sort_keys=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
