"""Development sensitivity to missing observations in a three-venue median.

No change to any model, fill, main label, score mask or inferential test.
For each fixed forecast and horizon, the endpoint-only change is exact when
all three end marks survived, and lies between the two survivors otherwise.
An interval bounds what missing quotes could change about *measurement*.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from fractions import Fraction as Q

import numpy as np

from experiments import measurement, v2_study
from gte_ade.v2 import panel, study

# One row is a sum of loss differences. The same latent endpoint is shared
# by every term in each such sum. Each contrast and horizon stands alone.
PAIRS = {
    "data_simple": (("A", "C"),),
    "data_advanced": (("B", "D"),),
    "representation_prices": (("A", "B"),),
    "representation_rich": (("C", "D"),),
    "interaction": (("C", "D"), ("B", "A")),
    "liquidity": (("A", "prices_depth"),),
    "liquidity_vs_zero": (("zero", "prices_depth"),),
    "liquidity_vs_imbalance": (("imbalance", "prices_depth"),),
    "combined": (("linear", "gte"),),
    "tensor": (("geometry", "gte"),),
    "geometry": (("tensor", "gte"),),
    "trees": (("boost", "boost_gte"),),
    "full_vs_zero": (("zero", "gte"),),
    "full_vs_imbalance": (("imbalance", "gte"),),
}
METHODS = sorted({k for terms in PAIRS.values() for pair in terms for k in pair})


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _frames(tape, n, levels):
    availability = []
    for frame in measurement._frames(tape, n, availability):
        if len(availability) > len(levels):
            marks = []
            for v, ok in zip(panel.VENUES, availability[-1], strict=True):
                value = math.nan
                if ok:
                    book = frame.books[v]
                    price = (float(book["bids"][0][0]) + float(book["asks"][0][0])) / 2
                    value = 1e4 * math.log(price)
                marks.append(value)
            levels.append(marks)
        yield frame


def endpoints(start, end):
    """Return the sharp interval on the change, or None for a free endpoint.

    Use the same binary64 price scale and rounded difference as the study.
    The extremes use the surviving marks. A missing price at or below the
    smaller mark, or at or above the larger mark, attains each respective
    extreme. This assumes unrestricted completions.
    """
    _require(len(start) == len(end) == 3, "Need three quote slots")
    _require(all(map(math.isfinite, start)), "Missing starting mark")
    _require(not any(map(math.isinf, end)), "Infinite endpoint")
    original = sorted(start)[1]
    valid = sorted(float(x) for x in end if math.isfinite(x))
    if len(valid) < 2:
        return None
    if len(valid) == 3:
        valid = [valid[1], valid[1]]
    return tuple(Q(float(x - original)) for x in valid)


def envelope(forecasts, terms, bounds):
    """Exact extrema after the common rounded target and forecasts are fixed."""
    slope = intercept = Q()
    for left, right in terms:
        a, b = forecasts[left], forecasts[right]
        slope += 2 * (b - a)
        intercept += (a - b) * (a + b)
    if not slope:
        return intercept, intercept
    if bounds is None:
        return None
    lo, hi = bounds
    _require(lo <= hi, "Reversed endpoints")
    return tuple(sorted((intercept + slope * lo, intercept + slope * hi)))


def _outward(value, direction):
    """Round a rational number away from the interval interior for JSON."""
    x = float(value)
    _require(math.isfinite(x), "Nonfinite estimate")
    if (Q(x) - value) * direction < 0:
        return math.nextafter(x, math.inf * direction)
    return x


def _average(items):
    n = len(items)
    if n == 0:
        return dict(status="empty", n=0, lower=None, upper=None)
    if any(x is None for x in items):
        return dict(status="unbounded", n=n, lower=None, upper=None)
    lo, hi = map(sum, zip(*items, strict=True))
    return dict(
        status="bounded", n=n, lower=_outward(lo / n, -1), upper=_outward(hi / n, 1)
    )


def summarize(frame, levels, h):
    """Bound loss differences only on predictions with endpoints inside the grid."""
    marks = np.asarray(levels, float)
    n = len(frame)
    _require(marks.shape == (n, 3) and type(h) is int and 0 < h < n, "Invalid grid")
    _require(not np.isinf(marks).any(), "Infinite mark")
    values = frame[METHODS].to_numpy(float)
    y = frame.y.to_numpy(float)
    active = np.isfinite(values).all(axis=1)
    _require(not np.isinf(values).any() and not np.isinf(y).any(), "Nonfinite input")
    _require(np.array_equal(active, np.isfinite(values).any(axis=1)), "Forecast mask")
    _require(np.isfinite(marks[active]).all(), "Missing starting mark")
    _require(np.isnan(y[-h:]).all(), "Outcome beyond grid")
    common = np.isfinite(y)
    known = np.isfinite(marks).all(axis=1)
    contiguous = np.lib.stride_tricks.sliding_window_view(known, h + 1).all(axis=1)
    _require(
        np.array_equal(common[:-h] & active[:-h], contiguous & active[:-h]), "Path mask"
    )
    parts = Counter()
    widths = {k: Counter() for k in PAIRS}
    results = {k: {"common": [], "recovered": [], "partial": []} for k in PAIRS}
    for i in np.flatnonzero(active[:-h]):
        prices = marks[i + h]
        bounds = endpoints(marks[i], prices)
        missing = [
            v for v, x in zip(panel.VENUES, prices, strict=True) if math.isnan(x)
        ]
        if common[i]:
            _require(bounds == (Q(float(y[i])),) * 2, "Different common outcome")
            group = "common"
        else:
            group = "partial" if missing else "recovered"
        parts[group] += 1
        if missing:
            parts["+".join(missing)] += 1
        forecasts = {k: Q(float(v)) for k, v in zip(METHODS, values[i], strict=True)}
        for name, terms in PAIRS.items():
            interval = envelope(forecasts, terms, bounds)
            results[name][group].append(interval)
            if interval and len(missing) == 1:
                widths[name][missing[0]] += interval[1] - interval[0]
    effects = {}
    for name, items in results.items():
        pooled = sum(items.values(), [])
        total = _average(pooled)
        resolved = _average(items["common"] + items["recovered"])
        effects[name] = dict(
            common=_average(items["common"]),
            recovered=_average(items["recovered"]),
            partial=_average(items["partial"]),
            observed_endpoints=resolved,
            all_in_range=total,
            width_by_missing_venue=(
                {v: float(widths[name][v] / len(pooled)) for v in panel.VENUES}
                if total["status"] == "bounded"
                else None
            ),
        )
    return dict(
        scheduled=n,
        predicted=int(active.sum()),
        past_end=int(active[-h:].sum()),
        in_range=int(active[:-h].sum()),
        common=parts["common"],
        recovered=parts["recovered"],
        partial=parts["partial"],
        missing={
            k: v
            for k, v in parts.items()
            if k not in ("common", "recovered", "partial")
        },
        gain_bp2=effects,
    )


def run(run_name):
    _, seal = v2_study._verify(run_name)
    tape = v2_study.tape(seal["development"])
    levels = []
    n = study.DEVELOPMENT
    data = panel.from_frames(_frames(tape, n, levels), limit=n)
    _require(v2_study.digest(tape) == seal["development_tape_sha256"], "Data changed")
    _require(len(levels) == n, "Truncated marks")
    folds, _, ref = v2_study._fit(data)
    _require(
        v2_study.digest_json(ref) == seal["development_result_sha256"], "Fit differs"
    )
    horizons = {}
    for h in panel.HORIZONS:
        f = folds["consensus", h]
        _require(np.array_equal(f.second, np.arange(study.INITIAL, n)), "Fold grid")
        row = summarize(f, levels[study.INITIAL :], h)
        base = ref["pooled"]["consensus"][str(h)]
        _require(
            row["predicted"] == base["predicted"] and row["common"] == base["n"],
            "Original denominator",
        )
        for method, terms in PAIRS.items():
            mse = base["mse_bp2"]
            initial = sum(mse[a] - mse[b] for a, b in terms)
            common = row["gain_bp2"][method]["common"]
            for field in ("lower", "upper"):
                _require(
                    math.isclose(initial, common[field], rel_tol=1e-12, abs_tol=1e-12),
                    "Original loss",
                )
        horizons[str(h)] = row
    return dict(
        schema=1,
        run=run_name,
        seal_sha256=v2_study.digest_json(seal),
        scope="Development only. Endpoint sensitivity of fixed paired forecasts, no inference or trading test.",
        loss_differences=PAIRS,
        horizons=horizons,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = (
        json.dumps(run(args.run), indent=2, sort_keys=True, allow_nan=False) + "\n"
    ).encode()
    if args.check:
        if (
            v2_study.REPORT / args.run / "development-bounds.json"
        ).read_bytes() != data:
            parser.error("Development intervals differ")
        print("Verified all development endpoint ranges.")
    else:
        sys.stdout.buffer.write(data)


if __name__ == "__main__":
    main()
