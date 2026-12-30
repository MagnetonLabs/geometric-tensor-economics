"""Incremental prediction parity and local time after a development frame is ready.

Time one five-second fold model on all 26 methods and both targets. There
are no orders. Replay, label construction and auditing are outside the timer.
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import platform
import subprocess
import sys
from collections import Counter, deque
from time import perf_counter_ns

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_info, threadpool_limits

from experiments import v2_study
from gte_ade.v2 import panel, replay, study

H = 5
SIMULATOR_NS = replay.STEP_NS
# The sealed assessment.directional_result inlines this total. Tests exercise both signs there.
ROUND_TRIP_BP = 22
ATOL_BP = 1e-8


def require(condition, message):
    if not condition:
        raise ValueError(message)


def _empty():
    return {v: Counter() for v in panel.VENUES}


class Row:
    """Accumulate quarter seconds and maintain only a current history and filter."""

    def __init__(self):
        self.prior = None
        self.index = -1
        self.activity = _empty()
        self.parts = 0
        self.trail = deque(maxlen=6)
        self.x = None
        self.variance = 1.0

    def accept(self, frame):
        now = frame.mono_ns
        require(
            self.prior is None or now - self.prior == replay.STEP_NS,
            "Missing or unordered frame",
        )
        self.prior = now
        self.parts += 1
        for v in panel.VENUES:
            self.activity[v].update(frame.activity[v])
        if now % replay.SECOND:
            return None
        self.index += 1
        acc, parts = self.activity, self.parts
        self.activity, self.parts = _empty(), 0
        books = panel._current(frame)
        if (
            self.index == 0
            or parts != 4
            or any(a["gaps"] for a in acc.values())
            or set(books) != set(panel.VENUES)
            or any(len(b[k]) < 10 for b in books.values() for k in ("bids", "asks"))
        ):
            self.trail.clear()
            self.x = None
            return None

        raw, levels, distance = panel._features(books, acc, now)
        levels = np.asarray(levels)
        self.trail.append(levels)
        center = np.median(levels)
        if self.x is None:
            self.x, self.variance = center, 1.0
        else:
            self.variance = (self.variance + 1) / (self.variance + 2)
            self.x += self.variance * (center - self.x)
        if len(self.trail) < self.trail.maxlen:
            return None
        for j in range(3):
            raw[f"deviation{j}"] = levels[j] - center
            for lag in range(5):
                raw[f"r{j}_{lag}"] = self.trail[-1 - lag][j] - self.trail[-2 - lag][j]
            raw[f"context{j}"] = (
                3 * int(raw[f"imb{j}"] >= 0) + np.sign(raw[f"r{j}_0"]) + 1
            )
        if not np.isfinite([*raw.values(), *distance.values()]).all():
            return None
        sizes = np.exp([raw[f"log_depth{j}"] for j in range(3)])
        value = (sizes * levels).sum() / sizes.sum()
        simple = {}
        for kind, mid, other in (
            ("consensus", center, (max(levels) + min(levels)) / 2),
            ("coinbase", levels[0], levels[1:].mean()),
        ):
            simple[kind] = dict(
                zero=np.zeros(1),
                raw_spread=np.array([other - mid]),
                volume=np.array([value - mid]),
                kalman=np.array([self.x - mid]),
            )
        return (
            pd.DataFrame([raw], dtype=float),
            pd.DataFrame([distance], dtype=float),
            simple,
        )


def elapsed(times):
    a = np.array(times, dtype=np.int64)
    require(a.ndim == 1 and len(a) and np.all(a >= 0), "Invalid durations")
    q = np.quantile(a / 1e6, [0.5, 0.95, 0.99], method="linear")
    return dict(
        n=len(a),
        mean=float(a.mean() / 1e6),
        p50=float(q[0]),
        p95=float(q[1]),
        p99=float(q[2]),
        maximum=float(a.max() / 1e6),
        at_or_over_simulator_delay=int((a >= SIMULATOR_NS).sum()),
    )


def trigger(values, spread):
    """Signed intention in scheduled Coinbase slots. No downstream data."""
    return np.where(np.abs(values) > ROUND_TRIP_BP + spread, np.sign(values), 0)


def measure(source, data, models, reference, *, timer=perf_counter_ns):
    """Compare a single pass to batch predictions. Never use labels or fill outcomes."""
    n = len(data)
    starts = sorted(models)
    require(starts and 0 < starts[0] <= starts[-1] < n, "Invalid fold schedule")
    require(all(m.horizon == H for m in models.values()), "Expected five-second models")
    initial = starts[0]
    baseline = {}
    for target in study.TARGETS:
        f = reference[target, H]
        require(np.array_equal(f.second, np.arange(initial, n)), "Reference clock")
        baseline[target] = f[list(study.ALL)].to_numpy(float)
    bases = data.base.to_numpy(float)
    distances = data.distances.to_numpy(float)
    mono = data.clocks.mono_ns.to_numpy()
    times = {"features": [], "model_family": [], "total": []}
    row = Row()
    active = None
    max_error = 0.0
    signs, attempts, slots, decisions = 0, 0, 0, 0
    for frame in source:
        if row.index + 1 >= n:  # exhaust replay for terminal event checks
            continue
        t0 = timer()
        batch = row.accept(frame)
        if frame.mono_ns % replay.SECOND:
            continue
        i = row.index
        if i < initial:
            continue
        if i in models:
            active = models[i]
        if batch is not None:
            t1 = timer()
            actual, _ = active.forecast(*batch)
            t2 = timer()
            times["features"].append(t1 - t0)
            times["model_family"].append(t2 - t1)
            times["total"].append(t2 - t0)
        require(frame.mono_ns == mono[i], "Grid alignment")
        expected = {name: block[i - initial] for name, block in baseline.items()}
        groups = (bases[i], distances[i], *expected.values())
        if batch is None:
            require(
                all(np.isnan(z).all() for z in groups), "Missing incremental prediction"
            )
            continue
        require(
            all(np.isfinite(z).all() for z in groups),
            "Unexpected incremental prediction",
        )
        for block, base, values in (
            (batch[0], data.base, bases),
            (batch[1], data.distances, distances),
        ):
            require(
                block.columns.equals(base.columns)
                and np.array_equal(block.to_numpy()[0], values[i]),
                "Incremental features differ",
            )
        for target, predictions in expected.items():
            now = actual[target][list(study.ALL)].to_numpy()[0]
            require(np.isfinite(now).all(), "Nonfinite incremental output")
            err = float(np.max(np.abs(now - predictions)))
            require(err <= ATOL_BP, f"Prediction error {err} at {i} for {target}")
            max_error = max(max_error, err)
            signs += int((np.sign(now) != np.sign(predictions)).sum())
            decisions += len(now)
            if target == "coinbase" and i % 10 == 0:
                slots += 1
                intended = trigger(now, batch[0].spread0.iloc[0])
                require(
                    np.array_equal(
                        intended, trigger(predictions, data.base.spread0.iloc[i])
                    ),
                    "Signed trigger differs",
                )
                attempts += int(np.count_nonzero(intended))
    require(row.index == n - 1 and len(times["total"]), "Incomplete measurement")
    return dict(
        fold_starts=starts,
        forecasts=decisions,
        horizon_s=H,
        methods_per_target=len(study.ALL),
        targets=list(study.TARGETS),
        scheduled_seconds=n - initial,
        eligible_seconds=len(times["total"]),
        slot_seconds=sum(i % 10 == 0 for i in range(initial, n)),
        eligible_slot_seconds=slots,
        signed_triggers=attempts,
        trigger_mismatches=0,
        max_abs_error_bp=max_error,
        tolerance_bp=ATOL_BP,
        sign_differences=signs,
        simulator_delay_ms=SIMULATOR_NS / 1e6,
        trigger_above_spread_bp=ROUND_TRIP_BP,
        milliseconds={k: elapsed(v) for k, v in times.items()},
    )


def run(name):
    # _verify checks the compressed input digest before either pass.
    _, seal = v2_study._verify(name)
    tape = v2_study.tape(seal["development"])
    data = panel.replay(tape, limit=study.DEVELOPMENT)
    folds, _, ref = v2_study._fit(data)
    require(
        v2_study.digest_json(ref) == seal["development_result_sha256"], "Fit differs"
    )
    models = {}
    for row in ref["folds"]:
        model = study.train(data, row["start"], H)
        require(
            v2_study.digest_json(model.metadata())
            == v2_study.digest_json(row["horizons"][str(H)]["fit"]),
            "Fold mismatch",
        )
        models[row["start"]] = model
    with threadpool_limits(limits=1):
        pools = [
            {
                k: p.get(k)
                for k in (
                    "user_api",
                    "internal_api",
                    "num_threads",
                    "version",
                    "architecture",
                )
            }
            for p in threadpool_info()
        ]
        machine = dict(
            nice=os.getpriority(os.PRIO_PROCESS, 0)
            if hasattr(os, "getpriority")
            else None,
            threadpool_limit=1,
            detected_pools=pools,
            gc_enabled=gc.isenabled(),
            warm_up_rows_removed=0,
            interleaved_replay_and_parity=True,
        )
        result = measure(replay.frames(tape), data, models, folds)
    result["eligible_without_complete_outcome"] = (
        result["eligible_seconds"] - ref["pooled"]["consensus"][str(H)]["n"]
    )
    require(v2_study.digest(tape) == seal["development_tape_sha256"], "Tape changed")
    cpu = platform.machine()
    if sys.platform == "darwin":
        cpu = subprocess.check_output(
            ["sysctl", "-n", "machdep.cpu.brand_string"], text=True
        ).strip()
    return dict(
        scope="Development only. From a ready whole-second frame through all outputs, excluding feed processing, fitting, audit, routing and fills.",
        deployment_latency_measured=False,
        python=sys.version.split()[0],
        runtime=machine,
        os_release=platform.release(),
        platform=platform.system(),
        arch=platform.machine(),
        cpu=cpu,
        clock="perf_counter_ns",
        packages=v2_study.runtime(),
        development_result_sha256=seal["development_result_sha256"],
        development_tape_sha256=seal["development_tape_sha256"],
        **result,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    print(
        json.dumps(
            run(parser.parse_args().run), indent=2, sort_keys=True, allow_nan=False
        )
    )
