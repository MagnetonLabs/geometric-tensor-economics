"""Development-only service sensitivity. Fixed forecasts and matching decisions.

A completed liquidity prediction may miss its deadline and is then replaced
immediately by A. Only the final choice varies. Histories and future marks
do not change. No claim of observed delivery success or optimal selection.
"""

import argparse
import json
import sys
from fractions import Fraction as Q
from itertools import accumulate

import numpy as np

from experiments import median_bounds as mb
from experiments import v2_study
from gte_ade.v2 import panel, statistics, study

HORIZON = 5
PAIRS = (("A", "prices_depth"),)


def _need(condition, message):
    if not condition:
        raise ValueError(message)


def _limits(a, b, n):
    _need(0 < n and a <= b, "Missing observations or inverted limits")
    return {"lower": mb._outward(a / n, -1), "upper": mb._outward(b / n, 1)}


def service(grid, *, window=60):
    """A None is outside the estimand but still takes a second on the grid.

    Other entries are sharp rational paired gain limits. Divide by the same
    N including the fallback decisions in all scenarios.
    """
    _need(type(window) is int and 0 < window <= len(grid), "Invalid service window")
    pairs = [row for row in grid if row is not None]
    n = len(pairs)
    _need(
        n
        and all(
            isinstance(v, (list, tuple))
            and len(v) == 2
            and all(isinstance(x, Q) for x in v)
            and v[0] <= v[1]
            for v in pairs
        ),
        "Expected rational bounds on a nonempty sample",
    )
    lower, upper = zip(*pairs, strict=True)
    # For m missed rows the least gain drops the m greatest lower values.
    # For the greatest gain drop the m smallest upper values instead.
    minimum = list(accumulate(sorted(lower), initial=Q()))
    maximum = list(accumulate(sorted(upper, reverse=True), initial=Q()))
    minimum_upper = list(accumulate(sorted(upper), initial=Q()))

    def tipping(curve):
        return next(m for m in range(n + 1) if curve[n - m] <= 0)

    counts = {0, 1, n} | {n * p // 100 for p in (1, 5, 10, 50)}
    scattered = []
    for m in sorted(counts):
        share = Q(n - m, n)
        scattered.append(
            dict(
                fallbacks=m,
                used=n - m,
                arbitrary=_limits(minimum[n - m], maximum[n - m], n),
                uniform_expectation=_limits(minimum[n] * share, maximum[n] * share, n),
            )
        )

    # One processing interruption. Do not compress time around excluded rows.
    active, lo, hi = [[0], [Q()], [Q()]]
    for pair in grid:
        a, b = (Q(), Q()) if pair is None else pair
        active.append(active[-1] + int(pair is not None))
        lo.append(lo[-1] + a)
        hi.append(hi[-1] + b)

    # Search all shorter lengths. Neighboring gains can have opposite signs,
    # so failure for one duration cannot be extrapolated to longer durations.
    def first_burst(cumulative):
        for width in range(len(grid) + 1):
            if any(
                cumulative[j + width] - cumulative[j] >= cumulative[-1]
                for j in range(len(cumulative) - width)
            ):
                return width
        raise ValueError("Missing all forecasts must leave zero gain")

    starts = range(len(grid) - window + 1)
    counts = [active[j + window] - active[j] for j in starts]
    burst = _limits(
        minimum[n] - max(lo[j + window] - lo[j] for j in starts),
        maximum[n] - min(hi[j + window] - hi[j] for j in starts),
        n,
    )
    return dict(
        n=n,
        scheduled=len(grid),
        scenarios=scattered,
        first_nonpositive=dict(
            some_completion=tipping(minimum),
            every_completion_same_set=tipping(minimum_upper),
        ),
        first_nonpositive_burst_s=dict(
            some_completion=first_burst(lo),
            every_completion_same_set=first_burst(hi),
        ),
        burst=dict(
            seconds=window,
            positions=len(starts),
            fallbacks_min=min(counts),
            fallbacks_max=max(counts),
            **burst,
        ),
    )


def plan(loss, cost):
    """Input masks remain on the original 3,600-second development timeline."""
    _need(np.isfinite(cost) and cost > 0, "Need a positive reference")
    rows = []
    for block in (60, 120, 300):
        for size in (1, 5, 23):
            rows.append(
                statistics.power_plan(loss, 0.01 * cost, block=block, family=size)
            )
    return rows


def analyze(f, levels, record):
    _need(
        np.array_equal(f.second, np.arange(study.INITIAL, study.DEVELOPMENT)),
        "Grid differs",
    )
    _need(
        len(levels) == len(f)
        and set(f.horizon) == {HORIZON}
        and set(f.target) == {"consensus"},
        "Grid or target mismatch",
    )
    loss = study.losses(f)
    paired = loss["A"] - loss["prices_depth"]
    common = [None] * len(f)
    full = [None] * len(f)
    for i in np.flatnonzero(np.isfinite(f.A)):
        if i + HORIZON >= len(f):
            continue
        ends = mb.endpoints(levels[i], levels[i + HORIZON])
        _need(ends is not None, "Missing endpoint support")
        pred = {k: Q(float(f[k].iloc[i])) for k in PAIRS[0]}
        full[i] = mb.envelope(pred, PAIRS, ends)
        if np.isfinite(paired[i]):
            _need(ends[0] == ends[1] == Q(float(f.y.iloc[i])), "Changed common outcome")
            common[i] = full[i]
    result = {}
    for k, grid in (("common", common), ("all_in_range", full)):
        row = result[k] = service(grid)
        _need(
            row["n"] == record[k]["n"]
            and all(
                record[k][z] == row["scenarios"][0]["arbitrary"][z]
                for z in ("lower", "upper")
            ),
            "Original gain changed",
        )
    base = study.mean(loss["A"])
    return dict(
        gains_bp2=result,
        reference_a_mse_bp2=base,
        planning_complete_paths=plan(paired, base),
    )


def run(name):
    base, seal = v2_study._verify(name)
    limits = json.loads((base / "development-bounds.json").read_text())
    _need(
        limits["seal_sha256"] == v2_study.digest_json(seal)
        and limits["loss_differences"]["liquidity"] == [list(PAIRS[0])],
        "Wrong reference",
    )
    tape = v2_study.tape(seal["development"])
    levels = []
    data = panel.from_frames(
        mb._frames(tape, study.DEVELOPMENT, levels), limit=study.DEVELOPMENT
    )
    folds, _, ref = v2_study._fit(data)
    _need(
        v2_study.digest_json(ref) == seal["development_result_sha256"]
        and v2_study.digest(tape) == seal["development_tape_sha256"],
        "Changed fit or data",
    )
    f = folds["consensus", HORIZON]
    result = analyze(
        f,
        levels[study.INITIAL :],
        limits["horizons"][str(HORIZON)]["gain_bp2"]["liquidity"],
    )
    return dict(
        scope="Post hoc development sensitivity. Hypothetical fallback to A. No observed service deadlines, inference or orders.",
        seal_sha256=v2_study.digest_json(seal),
        bounds_sha256=v2_study.digest_json(limits),
        control="A",
        extra="prices_depth",
        target="consensus",
        horizon_s=HORIZON,
        **result,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = (
        json.dumps(run(args.run), indent=2, allow_nan=False, sort_keys=True) + "\n"
    ).encode()
    if args.check:
        if (
            v2_study.REPORT / args.run / "development-service.json"
        ).read_bytes() != output:
            parser.error("Different service report")
        print("Matched development service scenarios and planning rows.")
    else:
        sys.stdout.buffer.write(output)
