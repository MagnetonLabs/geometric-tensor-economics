"""Deterministic statistical checks on constructed series, without market data."""

import json
from math import ceil

import numpy as np
import pytest
from scipy.stats import norm

from gte_ade.v2.statistics import net_summary, paired, power_plan, score


def test_time_preserving_shared_circular_draws_and_holm():
    # Neither the calendar length nor the missing mask aligns with the blocks.
    rng = np.random.default_rng(234)
    base = rng.normal(0.16, 1, 137)
    control = rng.normal(0.05, 1, 137)
    base[1::7] = np.nan
    control[2::3] = np.nan
    panel = dict(a=base, b=control, c=-base, d=np.zeros(137))
    draws, seed, block = 351, 43, 6
    result = paired(panel, draws=draws, seed=seed, block=block)
    starts = np.random.default_rng(seed).integers(137, size=(draws, ceil(137 / block)))
    positions = ((starts[:, :, None] + np.arange(block)) % 137).reshape(draws, -1)
    indices = positions[:, :137]
    p = {}
    for name in ("a", "b", "c"):
        v = panel[name]
        observed = np.nanmean(v)
        repl = np.nanmean(v[indices], axis=1)
        row = result[name]
        assert row["status"] == "ok"
        assert row["n"] == np.isfinite(v).sum()
        assert row["mean"] == pytest.approx(observed)
        assert [row["lower"], row["upper"]] == pytest.approx(
            np.quantile(repl, [0.025, 0.975])
        )
        p[name] = (1 + (np.abs(repl - observed) >= abs(observed)).sum()) / (draws + 1)
        assert row["p_raw"] == p[name]
    rank = sorted(p, key=p.get)
    for i, key in enumerate(rank):
        expected = min(1, max(p[k] * (4 - j) for j, k in enumerate(rank[: i + 1])))
        assert result[key]["p_holm"] == expected
        assert result[key]["significant"] == (expected <= 0.05)
    assert result["d"]["p_holm"] is None
    # No compacting NaNs into false temporal neighbors.
    compressed = paired(
        {"a": base[np.isfinite(base)]}, draws=draws, seed=seed, block=block
    )
    assert compressed["a"]["lower"] != pytest.approx(result["a"]["lower"])
    assert (
        paired(dict(reversed(list(panel.items()))), draws=draws, seed=seed, block=block)
        == result
    )
    json.dumps(result, allow_nan=False)


def test_significant_is_two_sided_but_improved_is_directional():
    x = np.random.default_rng(351).normal(1, 0.05, 400)
    result = paired({"good": x, "bad": -x}, block=7, draws=499)
    assert result["good"]["p_holm"] == pytest.approx(0.004)
    assert result["good"]["significant"] and result["bad"]["significant"]
    assert result["good"]["improved"] and not result["bad"]["improved"]
    assert result["good"]["lower"] == pytest.approx(-result["bad"]["upper"])
    # Untestable hypotheses must not reduce the multiplicity adjustment.
    result = paired({"a": x, "missing": np.full(len(x), np.nan)}, block=7, draws=499)
    assert result["a"]["p_holm"] == pytest.approx(0.004)


def test_discrete_contrast_counts_equal_tail_events_in_both_directions():
    x = np.random.default_rng(23).choice([-1, 1], size=100)
    starts = np.random.default_rng(12).integers(100, size=(500, 50))
    sums = (x[starts] + x[(starts + 1) % 100]).sum(axis=1)
    exact = (1 + (abs(sums - x.sum()) >= abs(x.sum())).sum()) / 501
    row = paired({"a": x}, block=2, seed=12, draws=500)["a"]
    assert row["p_raw"] == exact


def test_testable_when_noisy_but_degenerate_blocks_are_withheld():
    series = dict(
        missing=np.full(100, np.nan),
        zero=np.zeros(100),
        positive=np.full(100, 0.13),
        periodic=np.tile([-1, 1], 50),
        one_jump=np.r_[np.zeros(99), 1],
        few=np.r_[np.full(87, np.nan), np.arange(13)],
    )
    out = paired(series, block=4)
    assert out["missing"]["status"] == "no_pairs"
    assert out["zero"]["status"] == out["positive"]["status"] == "constant"
    assert out["periodic"]["status"] == "unusable_resamples"
    assert out["one_jump"]["status"] == out["few"]["status"] == "insufficient_blocks"
    assert all(not row["significant"] and row["p_raw"] is None for row in out.values())
    assert paired({"short": [1, 2, 3]})["short"]["lower"] is None
    assert paired({"empty": []})["empty"]["mean"] is None
    json.dumps(out, allow_nan=False)


def test_hac_with_missing_seconds_against_explicit_covariances():
    x = np.repeat(np.random.default_rng(785).normal(size=140), 4)
    x[4::7] = np.nan
    coverage = np.isfinite(x).mean()
    influence = np.nan_to_num(x - np.nanmean(x)) / coverage
    block = 8
    var = np.dot(influence, influence) / len(x)
    expected = var + 2 * sum(
        (1 - k / block) * np.dot(influence[:-k], influence[k:]) / len(x)
        for k in range(1, block)
    )
    result = power_plan(x, 0.05, block=block, family=13)
    assert result["status"] == "ok"
    assert result["long_run_variance"] == pytest.approx(expected)
    assert expected > var
    assert result["effective_n"] == pytest.approx(np.isfinite(x).sum() * var / expected)
    z = norm.isf(0.05 / (2 * 13)) + norm.ppf(0.8)
    assert result["minimum_detectable_effect"] == pytest.approx(
        z * np.sqrt(expected / len(x))
    )
    assert result["required_seconds"] == block * ceil(z**2 * expected / 0.05**2 / block)
    assert (
        result["required_seconds"]
        > power_plan(x, 0.05, block=block, family=1)["required_seconds"]
    )
    assert (
        result["required_seconds"]
        > power_plan(x, 0.1, block=block, family=13)["required_seconds"]
    )
    json.dumps(result, allow_nan=False)


def test_power_does_not_extract_negative_dependence_discount_or_use_zero_variance():
    x = np.tile([-1, 1], 200)
    result = power_plan(x, 0.07, block=8)
    assert result["long_run_variance"] < result["iid_variance"]
    assert result["effective_n"] == len(x)
    assert result["planning_variance"] == result["iid_variance"]
    for example in (np.zeros(400), np.full(400, np.nan), [1, 2]):
        assert power_plan(example, 0.1, block=8)["required_seconds"] is None


def test_error_calibration_and_interval_coverage():
    y = [1, -1, 0, 3, np.nan, -4, 2, 1]
    pred = [1, -2, -1, 0, 2, np.nan, -2, 2]
    prob = [1, 0, 0.2, 0.9, 0.01, 0.75, np.nan, 0.1]
    lo = [1, -1, -1, 1, 0, -5, -4, np.nan]
    hi = [2, -1, 2, 2, 3, 0, -1, np.nan]
    out = score(y, pred, p_up=prob, lower=lo, upper=hi)
    assert out["scheduled"] == 8 and out["n"] == 6 and out["coverage"] == 0.75
    assert out["mse_bp2"] == pytest.approx(28 / 6)
    assert out["rmse_bp"] == pytest.approx(np.sqrt(28 / 6))
    assert out["mae_bp"] == pytest.approx(10 / 6)
    assert out["bias_bp"] == pytest.approx(-8 / 6)
    assert out["hit_n"] == 4 and out["ties"] == 2 and out["hit"] == 0.75
    assert out["brier_n"] == 5 and out["brier"] == pytest.approx(0.86 / 5)
    assert [row["n"] for row in out["calibration"]] == [1, 1, 1, 0, 0, 0, 0, 0, 0, 2]
    assert out["calibration"][9]["predicted"] == pytest.approx(0.95)
    assert out["calibration"][9]["realized"] == 1
    assert out["ece"] == pytest.approx(1.2 / 5)
    assert out["interval_n"] == 5 and out["interval_coverage"] == 0.6
    assert out["interval_width_bp"] == pytest.approx(8 / 5)
    assert score([1, 0], [0, 0])["hit"] is None
    json.dumps(out, allow_nan=False)
    blank = score([np.nan], [1], p_up=[0.5])
    assert blank["n"] == 0 and blank["mse_bp2"] is None and blank["brier"] is None
    json.dumps(blank, allow_nan=False)


def test_nonoverlapping_accounting_including_idle_periods_and_first_loss():
    marks = np.array([-0.03, 0, 0.05, -0.01, -0.03])
    net = net_summary(marks, 30, turnover=[2, 0, 2, 2, 2])
    assert net["turnover"] == 8 and net["n"] == 5 and net["cadence_seconds"] == 30
    assert net["net"] == pytest.approx(-0.02)
    assert net["sharpe"] == pytest.approx(-0.004 / np.std(marks, ddof=1))
    assert net["sortino"] == pytest.approx(-0.004 / np.sqrt(0.0019 / 5))
    assert net["drawdown"] == pytest.approx(0.04)
    assert net_summary([-0.04, 0.04], 2)["drawdown"] == 0.04
    assert net_summary(marks, 3, turnover=8)["sharpe"] == net["sharpe"]
    idle = net_summary([0, 0, 0], 1)
    assert idle["sharpe"] is None and idle["sortino"] is None
    unresolved = net_summary([0.02, np.nan, 0.03], 1)
    assert unresolved["status"] == "unresolved" and unresolved["missing"] == 1
    assert all(unresolved[k] is None for k in ("net", "drawdown", "sharpe", "sortino"))
    json.dumps(unresolved, allow_nan=False)


@pytest.mark.parametrize(
    "call",
    [
        lambda: paired({}),
        lambda: paired({"a": [1, 2], "b": [1]}),
        lambda: paired({"a": [1]}, draws=1),
        lambda: paired({"a": [1]}, block=0),
        lambda: paired({"a": [1]}, seed=-1),
        lambda: paired({"a": [1]}, family_alpha=1),
        lambda: paired({"a": [np.inf]}),
        lambda: score([0], [1], p_up=[1.2]),
        lambda: score([0], [1], lower=[0]),
        lambda: score([0], [1], lower=[2], upper=[1]),
        lambda: score([0], [1, 2]),
        lambda: power_plan([1, 2], 0),
        lambda: power_plan([1, 2], 0.05, power=1),
        lambda: power_plan([1, 2], 0.05, family=True),
        lambda: net_summary([0], 0),
        lambda: net_summary([0], 1, turnover=-1),
        lambda: net_summary([0], 1, turnover=[1, 2]),
        lambda: net_summary([0], 1, turnover=[-1]),
    ],
)
def test_reject_impossible_states(call):
    with pytest.raises(ValueError):
        call()


def test_masked_data_and_overflow_never_become_false_measurements():
    assert score(np.ma.array([1, 2], mask=[True, False]), [1, 2])["n"] == 1
    assert net_summary(np.ma.array([1, 2], mask=[True, False]), 1)["net"] is None
    with pytest.raises(ValueError):
        score([1e250], [0])
    with pytest.raises(ValueError):
        net_summary([1e308, 1e308], 1)
