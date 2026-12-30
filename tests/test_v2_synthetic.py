"""Ground-truth controls for conditional forecasts, without a market record."""

import json
from dataclasses import replace

import numpy as np
import pytest

from experiments.v2_synthetic import (
    DELAY,
    REPORT,
    SCENARIOS,
    SEEDS,
    STRESS,
    STRIDE,
    TEST,
    TRAIN,
    estimate,
    simulate,
    sparse_examples,
    trial,
)
from gte_ade.v2.information import blocks


def test_delayed_signs_have_a_shared_noise_path_and_disjoint_windows():
    lead = simulate("leader", 828, 100, 64)
    joint = simulate("xor", 828, 100, 64)
    t = np.flatnonzero(lead.base["symbol1"].notna())
    assert len(t) == 164
    assert t[99] + DELAY < lead.train_end == t[100]
    assert (np.diff(t) > DELAY).all()
    assert t[-1] + DELAY == len(lead.base) - 1
    assert np.all(joint.changes(DELAY - 1)[t] == 0)
    assert np.all(np.abs(joint.changes()[t]) == 1)
    expected = lead.changes()[t, 0] * (joint.base["symbol2"].to_numpy()[t] - 1)
    np.testing.assert_array_equal(joint.changes()[t, 0], expected)
    np.testing.assert_array_equal(lead.changes()[t, 1:], joint.changes()[t, 1:])
    for j in range(3):
        assert set(joint.base[f"context{j}"].dropna()) <= set(range(6))
        assert set(joint.base[f"symbol{j}"].dropna()) <= {0, 2}
        for lag in range(5):
            np.testing.assert_array_equal(
                joint.base[f"r{j}_{lag}"].to_numpy()[t], joint.increments[t - lag, j]
            )


def test_holdout_labels_are_unread_and_control_features_are_causal():
    sim = simulate("xor", 91, 150, 32)
    expected, edges, settings = estimate(sim)
    assert np.isnan(settings[0][sim.train_end - DELAY :]).all()
    # Hold controls fixed while replacing every out-of-sample response.
    changed = sim.increments.copy()
    changed[sim.train_end + DELAY :: STRIDE] *= -1
    mutated = replace(sim, increments=changed)
    other, frozen, _ = estimate(mutated)
    assert np.all(mutated.changes()[sim.test] == -sim.changes()[sim.test])
    for name in other:
        np.testing.assert_array_equal(expected[name], other[name])
    for venue in edges:
        np.testing.assert_array_equal(edges[venue].joint, frozen[venue].joint)
    # A future message cannot influence any earlier test forecast.
    later = sim.base.copy()
    t = sim.train_end + 4 * STRIDE
    later.loc[t:, "symbol1"] = 2 - later.loc[t:, "symbol1"]
    updated, _, _ = estimate(replace(sim, base=later))
    for name in updated:
        np.testing.assert_array_equal(expected[name][:t], updated[name][:t])


def test_half_count_artifact_on_deterministically_flat_labels():
    sim = simulate("independent", 13, 300, 80)
    base, cutoff = sim.base, sim.train_end
    short = sim.changes(1)
    _, _, edges = blocks(base, base.iloc[:, :0], short[: cutoff - 1], cutoff, 1)
    t = np.flatnonzero(sim.test)[0]
    assert short[t, 0] == 0
    law = edges[0]
    earlier = base.iloc[: cutoff - 1]
    own = earlier["context0"] == base.at[t, "context0"]
    signals = (earlier["symbol1"] == base.at[t, "symbol1"]) & (
        earlier["symbol2"] == base.at[t, "symbol2"]
    )
    n = own.sum()
    k = (own & signals).sum()
    assert n > 0 and k > 0
    assert law.prior[t, 1] == pytest.approx((n + 4.5) / (n + 13.5))
    assert law.joint[t, 1] == pytest.approx((k + 0.5) / (k + 1.5))
    assert (law.joint[t, 1] > law.prior[t, 1]) == (9 * k > n)


@pytest.mark.parametrize("mechanism", SCENARIOS)
def test_injected_laws_and_redundant_block(mechanism):
    out = trial(mechanism, 1034, train=1400, test=950)
    mse = out["mse_bp2"]
    assert out["train_events"] == 1400 and out["test_events"] == 950
    assert out["copy_control"]["max_added_rank"] == 0
    assert out["copy_control"]["max_abs_change_bp"] <= 1e-10
    if mechanism in STRESS:
        support = out["occupancy"]
        assert 0 < support["empty_context_pairs"] < 54
        assert support["min_context_pair"] == 0
        assert support["rms_flat_test"] > 0.05
        assert support["rms_direction_test"] > 0.05
        if mechanism == "correlated_main":
            assert 60 < support["flat_train_events"] < 200
            assert mse["linear"] < mse["zero"]
            assert out["gain_nats"]["1_to_0"] > 0.02
        else:
            assert support["flat_train_events"] < 25
            assert support["occupied_context_pairs_without_flat"] > 0
            assert abs(out["gain_nats"]["joint_to_0"]) < 0.06
        return
    assert mse["zero"] == 1
    score = out["gain_nats"]
    for key in (
        "0_to_1",
        "0_to_2",
        "2_to_0",
        "joint_to_0_previous_pulse",
        "joint_to_0_at_one_second",
    ):
        assert abs(score[key]) < 0.06
    if mechanism == "independent":
        assert abs(score["joint_to_0"]) < 0.06
        assert mse["gte"] > 0.88
    else:
        assert score["joint_to_0"] > 0.20
        assert mse["gte"] < 0.6
        assert mse["product_ridge"] < 0.6
        if mechanism == "leader":
            assert score["1_to_0"] > 0.20
            assert mse["linear"] < 0.6
        else:
            assert abs(score["1_to_0"]) < 0.06
            assert mse["linear"] > 0.88
            assert out["delta_bp2"]["tensor"] > 0.25


def test_published_aggregates_use_every_trial():
    data = json.loads(REPORT.read_text(encoding="utf-8"))
    assert data["seeds"] == list(SEEDS)
    assert set(data["scenarios"]) == set(SCENARIOS)
    for case in data["scenarios"].values():
        rows = case["trials"]
        assert [row["seed"] for row in rows] == list(SEEDS)
        assert all(
            row["test_events"] == TEST and row["train_events"] == TRAIN for row in rows
        )
        assert case["max_copy_rank"] == 0 and case["max_copy_change_bp"] <= 1e-10
        assert case["seeds_with_positive_tensor_delta"] == sum(
            row["delta_bp2"]["tensor"] > 0 for row in rows
        )
        for metric in ("mse_bp2", "delta_bp2", "gain_nats", "occupancy"):
            for name, item in case[metric].items():
                values = [row[metric][name] for row in rows]
                assert item["mean"] == pytest.approx(np.mean(values))
                assert item["sd"] == pytest.approx(np.std(values, ddof=1))


def test_smoothing_produces_spurious_interactions_in_exact_tables():
    examples = sparse_examples()
    fair = examples["independent_signs"]
    counts = np.asarray(fair["conditioning_counts"])
    bare = np.log1p(counts)
    centered = bare[1, 1] - bare[1].mean() - bare[:, 1].mean() + bare.mean()
    assert fair["flat_coordinate_at_neutral"] == pytest.approx(-2 * centered / 3)
    assert abs(fair["flat_coordinate_at_neutral"]) > 0.1
    assert fair["max_abs_direction"] == pytest.approx(0)
    assert fair["neutral_direction_change_after_one_corner_up"] == pytest.approx(
        np.log(3) / 9
    )
    assert examples["main_effect"]["max_abs_before"] < 1e-12
    assert examples["main_effect"]["max_abs_after"] > 0.01


def test_correlated_sources_have_same_support_in_both_stress_designs():
    main = simulate("correlated_main", 42)
    null = simulate("rare_flat", 42)
    columns = ["symbol1", "symbol2"]
    main_inputs = main.base[columns].dropna()
    np.testing.assert_array_equal(main_inputs, null.base[columns].dropna())
    assert set(main_inputs["symbol1"]) == {0, 1, 2}
    assert 0.9 < main_inputs.corr().iloc[0, 1] < 1
    for sim in (main, null):
        assert np.all(sim.changes(1)[sim.test] == 0)
        assert set(sim.changes()[sim.test, 0]) == {-1, 0, 1}


def test_count_occupancy_comes_from_training_only():
    from experiments.v2_synthetic import occupancy

    sim = simulate("rare_flat", 71, 270, 100)
    _, edges, _ = estimate(sim)
    support = occupancy(sim, edges[0])
    training = sim.base.iloc[: sim.train_end].dropna()
    counts = training.groupby(["context0", "symbol1", "symbol2"]).size()
    assert support["empty_context_pairs"] == 54 - len(counts)
    assert support["singleton_context_pairs"] == int((counts == 1).sum())
    assert support["max_context_pair"] == counts.max()
    assert support["flat_train_events"] == np.sum(
        sim.changes(training_only=True)[:, 0] == 0
    )
    test_keys = sim.base.loc[sim.test, ["context0", "symbol1", "symbol2"]].to_numpy()
    assert support["test_rows_zero_support"] == sum(
        tuple(x) not in counts.index for x in test_keys
    )


def test_guard_inputs():
    with pytest.raises(ValueError):
        simulate("unrecognized", 123)
    with pytest.raises(ValueError):
        simulate("independent", 123, train=0)
    sim = simulate("leader", 123, train=10, test=2)
    for h in (0, STRIDE, -1, 1.5, True):
        with pytest.raises(ValueError):
            sim.changes(h)
