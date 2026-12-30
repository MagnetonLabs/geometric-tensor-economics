"""Frozen synthetic controls for GTE-ADE V2. No tape, credentials or market I/O."""

import json
from dataclasses import dataclass
from math import log
from pathlib import Path
from statistics import mean, stdev

import numpy as np
import pandas as pd

from gte_ade.v2.information import blocks, center, diagnostics, laws
from gte_ade.v2.predict import predict, rank_report

SEEDS = tuple(range(1729, 1737))
STRESS = ("correlated_main", "rare_flat")
SCENARIOS = ("independent", "leader", "xor", *STRESS)
DELAY = 5
STRIDE = DELAY + 1
FLIP = 0.1
COPY = 0.95
ACTIVE = 0.2
MAIN_FLAT = 0.1
RARE_FLAT = 0.005
TRAIN = 2400
TEST = 1200
REPORT = Path("benchmarks/v2/synthetic.json")


@dataclass(frozen=True)
class Simulation:
    """A one-second clock with a decision every six seconds and an explicit cutoff."""

    base: pd.DataFrame
    increments: np.ndarray
    train_end: int

    @property
    def test(self):
        t = np.arange(len(self.base))
        return (t >= self.train_end) & (t % STRIDE == 0)

    def changes(self, horizon=DELAY, *, training_only=False):
        if type(horizon) is not int or not 1 <= horizon <= DELAY:
            raise ValueError("Horizon must end before the next decision")
        path = self.increments[: self.train_end] if training_only else self.increments
        levels = np.cumsum(path, axis=0)
        out = np.full_like(levels, np.nan)
        t = np.arange(STRIDE, len(levels), STRIDE)
        out[t] = levels[t + horizon] - levels[t]
        return out[:-horizon] if training_only else out


def simulate(scenario, seed, train=TRAIN, test=TEST):
    """Generate a fresh path. The observer sees only pulses, recent returns and state."""
    if scenario not in SCENARIOS:
        raise ValueError("Unknown synthetic mechanism")
    if any(type(i) is not int or i <= 0 for i in (train, test)):
        raise ValueError("Positive integer train and test event counts required")
    rng = np.random.default_rng(seed)
    count = train + test
    t = np.arange(1, count + 1) * STRIDE
    messages = rng.choice([-1, 1], (count, 3))
    imbalance = rng.uniform(-1, 1, (count, 3))
    returns = np.zeros(((count + 1) * STRIDE, 3))
    returns[t] = rng.integers(-1, 2, (count, 3))
    response = rng.choice([-1, 1], (count, 3))
    error = np.where(rng.random(count) < FLIP, -1, 1)
    if scenario == "leader":
        response[:, 0] = messages[:, 1] * error
    elif scenario == "xor":
        response[:, 0] = messages[:, 1] * messages[:, 2] * error
    elif scenario in STRESS:
        # A and B have the same ternary law. B copies A or draws afresh.
        a, fresh = rng.choice(
            [-1, 0, 1], (2, count), p=[ACTIVE / 2, 1 - ACTIVE, ACTIVE / 2]
        )
        messages[:, 1] = a
        messages[:, 2] = np.where(rng.random(count) < COPY, a, fresh)
        if scenario == "correlated_main":
            # The true response law depends only on A. A neutral A leaves
            # the sign fair. Every class has positive probability given A.
            response[:, 0] = np.where(a != 0, a * error, response[:, 0])
        flat = MAIN_FLAT if scenario == "correlated_main" else RARE_FLAT
        response[rng.random(count) < flat, 0] = 0
    returns[t + DELAY] = response
    controls = {}
    for j in range(3):
        controls[f"symbol{j}"] = 1 + messages[:, j]
        controls[f"imb{j}"] = imbalance[:, j]
        controls[f"context{j}"] = (
            (imbalance[:, j] >= 0) * 3 + 1 + np.sign(returns[t, j])
        )
        for k in range(5):
            controls[f"r{j}_{k}"] = returns[t - k, j]
    # Between pulses the clock advances, but the moments are ineligible for fitting.
    base = pd.DataFrame(controls, index=t).reindex(pd.RangeIndex(len(returns)))
    return Simulation(base, returns, (train + 1) * STRIDE)


def estimate(sim):
    """Expose only outcomes whose end is strictly before the training cutoff."""
    cut = sim.train_end
    train = sim.changes(training_only=True)
    base = sim.base
    # This experiment supplies no depth profiles or quote distances.
    g, t, edges = blocks(base, pd.DataFrame(index=base.index), train, cut, DELAY)
    y = np.full(len(base), np.nan)
    y[: len(train)] = train[:, 0]
    settings = (y, cut, cut, len(base), DELAY)
    predictions = predict(base, g, t, *settings)
    predictions["zero"] = np.where(sim.test, 0.0, np.nan)
    if not all(
        np.array_equal(np.isfinite(pred), sim.test) for pred in predictions.values()
    ):
        raise ArithmeticError("Synthetic forecasts lost their common mask")
    return predictions, edges, settings


def duplicate_control(base, settings, predictions):
    """Substitute exact copies for both extra blocks on the same decision clock."""
    g = base[["symbol1", "imb0", "r2_0"]]
    t = base[["symbol2", "r1_0"]]
    args = (base, g, t, *settings)
    ranks = rank_report(*args)
    duplicate = predict(*args)
    if any(
        not np.array_equal(np.isfinite(v), np.isfinite(predictions["linear"]))
        for v in duplicate.values()
    ):
        raise ArithmeticError("A duplicate changed the forecast sample")
    deltas = {
        key: float(np.nanmax(np.abs(duplicate[key] - predictions[ordinary])))
        for key, ordinary in (
            ("gte", "linear"),
            ("geometry", "linear"),
            ("tensor", "linear"),
            ("boost_gte", "boost"),
        )
    }
    added = max(
        ranks[key]
        for key in (
            "geometry_given_base",
            "tensor_given_base",
            "tensor_given_geometry_and_base",
        )
    )
    if added or max(deltas.values()) > 1e-10:
        raise ArithmeticError("Copied ordinary input changed a forecast")
    return {"max_added_rank": added, "max_abs_change_bp": max(deltas.values())}


def _joint_gain(sim, horizon, shift):
    """Time controls. Shift=1 uses the preceding pulse instead of the current message."""
    source = sim.base[["symbol1", "symbol2"]].shift(shift * STRIDE).to_numpy()
    train = sim.changes(horizon, training_only=True)[:, 0]
    law = laws(
        sim.base["context0"],
        source[:, 0],
        source[:, 1],
        np.sign(train) + 1,
        sim.train_end,
        horizon,
    )
    test = np.flatnonzero(sim.test)
    changes = sim.changes(horizon)[:, 0]
    y = np.sign(changes[test]).astype(int) + 1
    return float(np.mean(np.log(law.joint[test, y] / law.prior[test, y])))


def occupancy(sim, law):
    """Diagnose target 0 before smoothing and evaluate fitted T on test inputs."""
    fields = ["context0", "symbol1", "symbol2"]
    responses = sim.changes(training_only=True)[:, 0]
    used = np.flatnonzero(np.isfinite(responses))
    z, a, b = sim.base.iloc[used][fields].to_numpy(dtype=int).T
    y = np.sign(responses[used]).astype(int) + 1
    cells = np.zeros((6, 3, 3, 3), dtype=int)
    np.add.at(cells, (z, a, b, y), 1)
    visits = cells.sum(axis=-1)
    zt, at, bt = sim.base.loc[sim.test, fields].to_numpy(dtype=int).T
    support = visits[zt, at, bt]
    gamma = law.interaction[sim.test]
    return dict(
        min_context_pair=int(visits.min()),
        median_context_pair=float(np.median(visits)),
        max_context_pair=int(visits.max()),
        empty_context_pairs=int((visits == 0).sum()),
        singleton_context_pairs=int((visits == 1).sum()),
        empty_joint_cells=int((cells == 0).sum()),
        singleton_joint_cells=int((cells == 1).sum()),
        flat_train_events=int(cells[..., 1].sum()),
        occupied_context_pairs_without_flat=int(
            ((visits > 0) & (cells[..., 1] == 0)).sum()
        ),
        test_rows_zero_support=int((support == 0).sum()),
        test_rows_under_five=int((support < 5).sum()),
        rms_flat_test=float(np.sqrt(np.mean(gamma[:, 1] ** 2))),
        rms_direction_test=float(np.sqrt(np.mean((gamma[:, 2] - gamma[:, 0]) ** 2))),
    )


def sparse_examples():
    """Deterministic count-table identities. No forecast models use these tables."""
    pairs = np.array([[40, 2, 0], [2, 800, 2], [0, 2, 40]])
    counts = np.zeros((3, 3, 3), dtype=int)
    counts[:, :, [0, 2]] = pairs[:, :, None] // 2
    base = center(np.log(counts + 0.5))
    counts[0, 2, 2] += 1
    perturb = center(np.log(counts + 0.5)) - base
    # Each row (A) has the exact same conditional response distribution
    # for all B. Every outcome and every conditioning pair occurs.
    main_pairs = np.array([[100, 10, 10], [10, 800, 10], [10, 10, 100]])
    per_ten = np.array([[8, 1, 1], [4, 2, 4], [1, 1, 8]])
    main = (main_pairs[:, :, None] // 10) * per_ten[:, None, :]
    return dict(
        independent_signs=dict(
            conditioning_counts=pairs.tolist(),
            flat_coordinate_at_neutral=float(base[1, 1, 1]),
            max_abs_direction=float(np.abs(base[:, :, 2] - base[:, :, 0]).max()),
            neutral_direction_change_after_one_corner_up=float(
                perturb[1, 1, 2] - perturb[1, 1, 0]
            ),
        ),
        main_effect=dict(
            conditioning_counts=main_pairs.tolist(),
            responses_per_ten_by_a=per_ten.tolist(),
            max_abs_before=float(np.abs(center(np.log(main))).max()),
            max_abs_after=float(np.abs(center(np.log(main + 0.5))).max()),
        ),
    )


def trial(scenario, seed, train=TRAIN, test=TEST):
    sim = simulate(scenario, seed, train, test)
    forecast, edges, settings = estimate(sim)
    copies = duplicate_control(sim.base, settings, forecast)
    mask = sim.test
    observed = sim.changes()
    y = observed[mask, 0]
    # A transparent diagnostic with the known product supplied directly.
    product = (sim.base["symbol1"] - 1) * (sim.base["symbol2"] - 1)
    empty = pd.DataFrame(index=sim.base.index)
    forecast["product_ridge"] = predict(
        sim.base.assign(product=product), empty, empty, *settings
    )["linear"]
    if not np.array_equal(np.isfinite(forecast["product_ridge"]), mask):
        raise ArithmeticError("Product ridge changed the forecast sample")
    mse = {k: float(np.mean((v[mask] - y) ** 2)) for k, v in forecast.items()}
    diag = diagnostics(edges, observed, mask)
    nats = {
        "1_to_0": diag["0"]["1"]["observed_gain_nats"],
        "2_to_0": diag["0"]["2"]["observed_gain_nats"],
        "0_to_1": diag["1"]["0"]["observed_gain_nats"],
        "0_to_2": diag["2"]["0"]["observed_gain_nats"],
        "joint_to_0": diag["0"]["joint_gain_nats"],
        "joint_to_0_previous_pulse": _joint_gain(sim, DELAY, 1),
        "joint_to_0_at_one_second": _joint_gain(sim, 1, 0),
        "joint_to_0_previous_pulse_at_one_second": _joint_gain(sim, 1, 1),
    }
    return dict(
        seed=seed,
        train_events=train,
        test_events=len(y),
        mse_bp2=mse,
        gain_nats=nats,
        occupancy=occupancy(sim, edges[0]),
        copy_control=copies,
        delta_bp2=dict(
            combined=mse["linear"] - mse["gte"],
            tensor=mse["geometry"] - mse["gte"],
            geometry=mse["tensor"] - mse["gte"],
            trees=mse["boost"] - mse["boost_gte"],
        ),
    )


def _summary(rows, metric):
    result = {}
    for key in rows[0][metric]:
        values = [row[metric][key] for row in rows]
        result[key] = dict(mean=mean(values), sd=stdev(values))
    return result


def run():
    information = log(2) + FLIP * log(FLIP) + (1 - FLIP) * log(1 - FLIP)
    report = dict(
        scope="Synthetic conditional-law and regression controls only. No market or execution data.",
        estimator="V2 ridge on unwhitened residualized additions",
        initial_report="synthetic-initial.json",
        seeds=list(SEEDS),
        delay_seconds=DELAY,
        stride_seconds=STRIDE,
        flip_probability=FLIP,
        sparse_source_parameters=dict(
            active_probability=ACTIVE,
            copy_probability=COPY,
            correlated_main_flat_probability=MAIN_FLAT,
            rare_flat_probability=RARE_FLAT,
        ),
        table_examples=sparse_examples(),
        oracle=dict(
            independent_mse_bp2=1.0,
            leader_and_xor_mse_bp2=4 * FLIP * (1 - FLIP),
            leader_and_xor_information_nats=information,
            correlated_main_mse_bp2=1
            - MAIN_FLAT
            - ACTIVE * ((1 - MAIN_FLAT) * (1 - 2 * FLIP)) ** 2,
            correlated_main_information_nats=ACTIVE * (1 - MAIN_FLAT) * information,
            rare_flat_mse_bp2=1 - RARE_FLAT,
        ),
        scenarios={},
    )
    for scenario in SCENARIOS:
        trials = [trial(scenario, seed) for seed in SEEDS]
        report["scenarios"][scenario] = dict(
            trials=trials,
            max_copy_change_bp=max(
                row["copy_control"]["max_abs_change_bp"] for row in trials
            ),
            max_copy_rank=max(row["copy_control"]["max_added_rank"] for row in trials),
            seeds_with_positive_tensor_delta=sum(
                row["delta_bp2"]["tensor"] > 0 for row in trials
            ),
            **{
                metric: _summary(trials, metric)
                for metric in ("mse_bp2", "gain_nats", "delta_bp2", "occupancy")
            },
        )
    return report


if __name__ == "__main__":
    output = run()
    REPORT.parent.mkdir(exist_ok=True, parents=True)
    REPORT.write_text(
        json.dumps(output, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(REPORT)
