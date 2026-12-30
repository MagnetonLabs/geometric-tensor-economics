"""Post hoc measurement of selection in the *development* sample only.

Reconstruct secondary venue marks before the common filter. Keep every original
forecast, coefficient and published comparison unchanged. No holdout input,
new learner, extrapolation across missing Coinbase marks, or hypothesis test.
"""

import argparse
import json
import math
import sys
from collections import Counter

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from experiments import measurement, v2_study
from gte_ade.v2 import assessment, execution, panel, study

SECOND = panel.SECOND


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _origin_pair(frame):
    """Clock checks only. No inventory, queue, alignment across times or fill rule."""
    books = panel._current(frame)
    try:
        a, b = (
            execution._read(books.get(v), frame.mono_ns, SECOND, v)
            for v in ("coinbase", "kraken")
        )
    except ValueError:
        return "missing_or_unbounded"
    gap = max(a.latest - b.earliest, b.latest - a.earliest)
    return "aligned" if gap <= SECOND // 2 else "too_far"


def _record(tape, n, observations, times):
    availability = []
    for frame in measurement._frames(tape, n, availability):
        if len(availability) == len(observations) + 1:
            _require(frame.mono_ns % SECOND == 0, "Expected a whole second")
            # No knowledge of any other venue's future state enters this mark.
            level = math.nan
            if availability[-1][0]:
                book = frame.books["coinbase"]
                bid = float(book["bids"][0][0])
                ask = float(book["asks"][0][0])
                level = 1e4 * math.log((bid + ask) / 2)
            observations.append(level)
            times.append(_origin_pair(frame))
        yield frame


def _moments(y, values, selected):
    n = int(selected.sum())
    x = y[selected]
    _require(np.isfinite(x).all(), "Unknown endpoint")
    delta = values[selected] - x[:, None]
    errors = np.mean(np.square(delta), axis=0) if n else [None] * len(study.ALL)
    return dict(
        n=n,
        down=int((x < 0).sum()),
        flat=int((x == 0).sum()),
        up=int((x > 0).sum()),
        mean_abs_bp=float(np.abs(x).mean()) if n else None,
        mse_bp2=dict(zip(study.ALL, errors, strict=True)),
    )


def selection(frame, levels, h):
    """One complete Coinbase path per forecast, even if a peer is interrupted."""
    x = np.asarray(levels, float)
    n = len(frame)
    _require(x.shape == (n,) and 0 < h < n, "Invalid price grid")
    values = frame[list(study.ALL)].to_numpy(float)
    eligible = np.isfinite(values).all(axis=1)
    _require(np.array_equal(eligible, np.isfinite(values).any(axis=1)), "Forecast mask")
    _require(np.isfinite(x[eligible]).all(), "Missing initial Coinbase mark")
    y = np.full(n, np.nan)
    paths = sliding_window_view(x, h + 1)
    y[:-h] = np.where(np.isfinite(paths).all(axis=1), x[h:] - x[:-h], np.nan)
    end = np.arange(n) >= n - h
    known = eligible & np.isfinite(y)
    target = frame.y.to_numpy(float)
    matched = eligible & np.isfinite(target)
    _require(
        np.array_equal(y[matched], target[matched]), "Different aligned Coinbase marks"
    )
    added = known & ~matched
    return dict(
        scheduled=n,
        eligible=int(eligible.sum()),
        past_end=int((eligible & end).sum()),
        interrupted_coinbase=int((eligible & ~end & ~known).sum()),
        common=_moments(y, values, matched),
        interrupted_peers_only=_moments(y, values, added),
        coinbase_observable=_moments(y, values, known),
    )


def passage(frame, cutoff):
    """Counts including unresolved status, before filtering on any endpoint."""
    v = assessment.eligible_variation(frame)
    k = frame.passage.fillna(4).to_numpy(float)
    _require(np.isin(k, np.arange(5)).all(), "Invalid passage code")
    result = {}
    for label, keep in (("low", v <= cutoff), ("high", v > cutoff)):
        result[label] = np.bincount(k[keep].astype(int), minlength=5).tolist()
    return result


def summarize(folds, observations, times):
    offset = study.INITIAL
    _require(len(observations) == len(times) == study.DEVELOPMENT, "Schedule changed")
    x = np.asarray(observations[offset:])
    _require(
        not (set(times) - {"aligned", "too_far", "missing_or_unbounded"}), "Status"
    )
    cutoff = assessment.high_threshold(folds["consensus", 5])
    for frame in folds.values():
        _require(
            np.array_equal(frame.second, np.arange(offset, len(times))), "Fold grid"
        )
    return dict(
        origin_pair_all=dict(Counter(times)),
        origin_pair_validation=dict(Counter(times[offset:])),
        valid_coinbase_validation=int(np.isfinite(x).sum()),
        high_strictly_above_bp=cutoff,
        passage_counts={t: passage(folds[t, 5], cutoff) for t in panel.TARGETS},
        coinbase={
            str(h): selection(folds["coinbase", h], x, h) for h in panel.HORIZONS
        },
    )


def run(run_name):
    _, seal = v2_study._verify(run_name)
    tape = v2_study.tape(seal["development"])
    n = study.DEVELOPMENT
    observations, times = [], []
    data = panel.from_frames(_record(tape, n, observations, times), limit=n)
    _require(v2_study.digest(tape) == seal["development_tape_sha256"], "Data changed")
    folds, _, ref = v2_study._fit(data)
    _require(
        v2_study.digest_json(ref) == seal["development_result_sha256"], "Fit differs"
    )
    output = summarize(folds, observations, times)
    for h, row in output["coinbase"].items():
        base = ref["pooled"]["coinbase"][h]
        _require(
            row["eligible"] == base["predicted"] and row["common"]["n"] == base["n"],
            "Number of eligible outcomes differs",
        )
        for key, value in base["mse_bp2"].items():
            _require(
                math.isclose(
                    value, row["common"]["mse_bp2"][key], rel_tol=1e-12, abs_tol=1e-12
                ),
                "Different original loss",
            )
    return dict(
        schema=1,
        run=run_name,
        seal_sha256=v2_study.digest_json(seal),
        scope="Development only. Descriptive selection check. No inference or choice of forecast.",
        **output,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    encoded = (
        json.dumps(run(args.run), indent=2, sort_keys=True, allow_nan=False) + "\n"
    ).encode()
    if args.check:
        path = v2_study.REPORT / args.run / "development-clock.json"
        if encoded != path.read_bytes():
            parser.error("Development measurement differs")
        print("Development selection and timing agree.")
    else:
        sys.stdout.buffer.write(encoded)


if __name__ == "__main__":
    main()
