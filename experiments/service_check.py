"""Independently reconstruct a development-only fallback calculation.

Use a different receipt calendar, direct squared losses, delete the missed
contributions rather than accumulate retained ones, scan entire bursts and
evaluate the Bartlett expression by summing autocovariances.
"""

import argparse
import json
import math
from fractions import Fraction as Q
from statistics import NormalDist

import numpy as np

from experiments import median_check as mc
from experiments import v2_study
from gte_ade.v2 import panel, study


def _need(ok):
    if not ok:
        raise ValueError("Development service check failed")


def _interval(row, lo, hi):
    x, y = row["lower"], row["upper"]
    _need(
        x <= lo <= hi <= y
        and math.nextafter(x, math.inf) > lo
        and math.nextafter(y, -math.inf) < hi
    )


def verify_grid(saved, grid, seconds=60):
    observed = [p for p in grid if p is not None]
    n = len(observed)
    _need(n == saved["n"] and len(grid) == saved["scheduled"] and n > 0)
    lower, upper = zip(*observed, strict=True)
    low = sum(lower)
    high = sum(upper)
    _need(
        [r["fallbacks"] for r in saved["scenarios"]]
        == sorted({0, 1, n, n // 100, n // 20, n // 10, n // 2})
    )
    for r in saved["scenarios"]:
        m = r["fallbacks"]
        _need(r["used"] == n - m)
        ma = (low - sum(sorted(lower, reverse=True)[:m])) / n
        mb = (high - sum(sorted(upper)[:m])) / n
        _interval(r["arbitrary"], ma, mb)
        _interval(r["uniform_expectation"], low * (n - m) / n**2, high * (n - m) / n**2)
    for key, seq in (("some_completion", lower), ("every_completion_same_set", upper)):
        total = sum(seq)
        count = 0
        for value in sorted(seq, reverse=True):
            if total <= 0:
                break
            total -= value
            count += 1
        _need(total <= 0 and count == saved["first_nonpositive"][key])
    # For each starting time, check lengths by adding the missed contributions
    # one at a time, keeping the best length so far. Work in exact integer units.
    for idx, field in enumerate(("some_completion", "every_completion_same_set")):
        scale = math.lcm(*(v[idx].denominator for v in observed))
        terms = [0 if v is None else int(v[idx] * scale) for v in grid]
        total = sum(terms)
        best = 0 if total <= 0 else len(terms)
        for left_idx in range(len(terms)):
            gain = total
            for right_idx in range(left_idx, min(left_idx + best - 1, len(terms))):
                gain -= terms[right_idx]
                if gain <= 0:
                    best = right_idx - left_idx + 1
                    break
        _need(saved["first_nonpositive_burst_s"][field] == best)
    r = saved["burst"]
    _need(r["positions"] == len(grid) - seconds + 1 and r["seconds"] == seconds)
    omitted = [
        [x for x in grid[i : i + seconds] if x is not None]
        for i in range(r["positions"])
    ]
    _need(
        min(map(len, omitted)) == r["fallbacks_min"]
        and max(map(len, omitted)) == r["fallbacks_max"]
    )
    left = (low - max(sum(x[0] for x in group) for group in omitted)) / n
    right = (high - min(sum(x[1] for x in group) for group in omitted)) / n
    _interval(r, left, right)


def verify_plans(rows, x, level):
    t = len(x)
    n = int(np.isfinite(x).sum())
    d = float(np.nanmean(x))
    z = np.nan_to_num(x - d) * (t / n)
    _need(
        len(rows) == 9
        and {(row["block"], row["family"]) for row in rows}
        == {(b, f) for b in (60, 120, 300) for f in (1, 5, 23)}
    )
    gamma = [float(z[: t - k] @ z[k:]) / t for k in range(300)]
    for r in rows:
        b = r["block"]
        lrv = gamma[0] + 2 * math.fsum((1 - j / b) * gamma[j] for j in range(1, b))
        variance = max(gamma[0], lrv)
        _need(
            r["status"] == "ok"
            and r["scheduled"] == t
            and r["n"] == n
            and r["alpha"] == 0.05
            and r["power"] == 0.8
        )
        k = NormalDist().inv_cdf(0.8) + NormalDist().inv_cdf(1 - 0.025 / r["family"])
        active = sum(
            bool(np.any(np.isfinite(chunk) & (chunk != 0)))
            for chunk in np.split(x[: (t // b) * b], t // b)
        )
        needed = max(
            math.ceil(10 * (t // b) / active),
            math.ceil(variance * (k / (0.01 * level)) ** 2 / b),
        )
        _need(r["required_seconds"] == needed * b and r["active_blocks"] == active)
        for expected, saved in (
            (variance, r["planning_variance"]),
            (lrv, r["long_run_variance"]),
            (gamma[0], r["iid_variance"]),
            (n * gamma[0] / variance, r["effective_n"]),
            (k * math.sqrt(variance / t), r["minimum_detectable_effect"]),
            (0.01 * level, r["effect"]),
            (n / t, r["coverage"]),
            (d, r["mean"]),
        ):
            _need(math.isclose(expected, saved, rel_tol=1e-10, abs_tol=1e-12))


def verify(name):
    base, seal = v2_study._verify(name)
    r = json.loads((base / "development-service.json").read_text())
    bounds = json.loads((base / "development-bounds.json").read_text())
    _need(
        r["seal_sha256"] == v2_study.digest_json(seal)
        and r["bounds_sha256"] == v2_study.digest_json(bounds)
    )
    _need(
        (r["control"], r["extra"], r["target"], r["horizon_s"])
        == ("A", "prices_depth", "consensus", 5)
    )
    tape = v2_study.tape(seal["development"])
    marks = mc.recount(
        tape, json.loads((base / "development-quality.json").read_text())
    )
    ok = [None not in row for row in marks]
    forecasts, _, ref = v2_study._fit(panel.replay(tape, limit=study.DEVELOPMENT))
    _need(
        len(marks) == study.DEVELOPMENT
        and v2_study.digest_json(ref) == seal["development_result_sha256"]
        and v2_study.digest(tape) == seal["development_tape_sha256"]
    )
    f = forecasts["consensus", 5]
    common = [None] * len(f)
    eligible = common.copy()
    costs = np.full(len(f), np.nan)
    for i, p in enumerate(f.itertuples(index=False)):
        j = i + study.INITIAL
        _need(p.second == j)
        if j + 5 >= len(marks) or not all(ok[j - 5 : j + 1]):
            continue
        q = {"a": Q(p.A), "b": Q(p.prices_depth)}
        eligible[i] = mc.loss_extremes(marks[j], marks[j + 5], q, {"d": [("a", "b")]})[
            "d"
        ]
        if all(ok[j : j + 6]):
            common[i] = eligible[i]
            costs[i] = (p.y - p.A) ** 2
    for key, grid in [("common", common), ("all_in_range", eligible)]:
        verify_grid(r["gains_bp2"][key], grid)
    level = float(np.nanmean(costs))
    _need(math.isclose(level, r["reference_a_mse_bp2"], rel_tol=1e-12))
    verify_plans(
        r["planning_complete_paths"],
        np.array([float(v[0]) if v else np.nan for v in common]),
        level,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    verify(parser.parse_args().run)
    print(
        "Verified service scenarios, both omission thresholds, all 60-second placements and nine planning calculations."
    )
