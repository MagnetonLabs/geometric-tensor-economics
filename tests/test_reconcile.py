"""Independent checks of the replay arithmetic, with no exchange access."""

import hashlib
import json

import numpy as np
import pandas as pd
import pytest

from experiments import reconcile as replay


def _data(n=150):
    t = pd.date_range("2026-12-01", periods=n, tz="UTC", freq="h")
    return pd.DataFrame(
        {
            **dict(zip(replay.PILOT, [90.0, 110.0, 100.0])),
            **{v + "_volume": 1.0 for v in replay.PILOT},
        },
        index=t,
    )


@pytest.mark.parametrize("rank_two", [False, True])
def test_identical_return_distributions_and_missing_history(rank_two):
    bars = _data()
    bars.iloc[68, 0] = np.nan
    x = replay.inputs(bars, replay.PILOT, rank_two)
    keep = np.isfinite(x).all(axis=1)
    assert np.array_equal(np.flatnonzero(keep), np.r_[59:68, 128:150])
    expected = (np.log(90) + np.log(110) - 2 * np.log(100)) / 4
    np.testing.assert_allclose(x[keep, -2:], expected, atol=1e-14)
    np.testing.assert_allclose(x[keep, 13:22], 0, atol=1e-14)


def test_volume_coverage_and_causality():
    bars = _data()
    bars.loc[bars.index[65], "kraken_volume"] = np.nan
    past = replay.inputs(bars, replay.PILOT, False)
    assert np.isnan(past[65:125]).all()
    assert np.isfinite(past[125]).all()
    bars.iloc[126:, 1] *= 1.1
    changed = replay.inputs(bars, replay.PILOT, False)
    np.testing.assert_allclose(past[:126], changed[:126], equal_nan=True)
    assert changed[127, -1] != past[127, -1]


def test_information_from_a_lagged_bit():
    source = np.tile([0, 0, 1, 1], 12)
    target = np.roll(source, 1)
    direct = replay._information(source, target, np.array([47]))
    reverse = replay._information(np.ones_like(source), target, np.array([47]))
    assert 0.99 < direct[0] <= 1
    assert reverse[0] == pytest.approx(0, abs=1e-14)


def test_affine_duplicate_has_no_incremental_weight():
    rng = np.random.default_rng(102)
    x = rng.normal(size=(150, 24))
    x[:, -1] = 4 + x[:, 4] - 7 * x[:, 0]
    y = rng.normal(size=130)
    fit = replay._fit(x[:130], y, x[130:], True)
    np.testing.assert_array_equal(fit["gte"], fit["baseline"])
    raw = replay._fit(x[:130], y, x[130:], False)
    assert not np.allclose(raw["gte"], raw["baseline"])


def test_delay_training_purge_and_outcome_blind_mask():
    n = 410
    rng = np.random.default_rng(10)
    x = rng.normal(size=(n, 24))
    x[:59] = np.nan
    close = pd.Series(np.linspace(80.0, 120.0, n), index=_data(n).index)
    observed, clock = replay.forecast(x, close, True)
    assert clock["training_counts"] == [336 - 2 - 59, 384 - 2 - 59]
    assert observed.y.iloc[0] == pytest.approx(close.iloc[338] / close.iloc[337] - 1)
    # Changing the price at the first fold boundary must not affect its fitted
    # predictor. The label exiting at that time was strictly purged.
    close.iloc[336] *= 2
    close.iloc[338] = np.nan
    altered, _ = replay.forecast(x, close, True)
    assert pd.isna(altered.y.iloc[0])
    np.testing.assert_allclose(observed.gte.iloc[:48], altered.gte.iloc[:48])


def test_drift_gap_and_final_buyback():
    stats = replay.hourly(
        np.array([0.5, 0.5, 0.0, -0.5]), np.array([0.1, -0.1, 0.5, 0.2])
    )
    # Buy 0.50, sell 0.05, sell 0.45, short 0.50, cover 0.60.
    assert stats["turnover"] == pytest.approx(2.10)
    assert stats["gross"] == pytest.approx(-0.10)
    assert stats["net"] == pytest.approx(-0.1021)


def test_long_liquidations_and_missing_entries():
    hurdle = 2 * replay.FEE / (1 - replay.FEE)
    f = pd.DataFrame(
        dict(
            entry=[100, 110, np.nan, 99],
            exit=[110, 99, 4, 104],
            gte=[0.03, 0.03, 0.03, hurdle],
        )
    )
    stats, filled, pnl = replay.longs(f, "gte", 0)
    assert filled.tolist() == [True, True, False, False]
    assert stats["signals"] == 3 and stats["unfilled"] == 1
    assert stats["turnover"] == pytest.approx(2.0)
    assert stats["net"] == pytest.approx(-0.002)
    np.testing.assert_allclose(pnl, [0.05 - 0.00105, -0.05 - 0.00095, 0.0, 0.0])
    f.loc[1, "exit"] = np.nan
    with pytest.raises(ValueError, match="unpriced"):
        replay.longs(f, "gte", 0)


def test_validation_tie_and_minimum_count():
    frame = pd.DataFrame(
        dict(entry=np.full(10, 100.0), exit=np.full(10, 101.0), gte=np.full(10, 0.03))
    )
    assert replay.select(frame, "gte") == 60
    assert replay.select(frame.iloc[:9], "gte") is None


def test_reject_edited_panel_and_missing_hour(tmp_path):
    bars = _data(24).drop(_data(24).index[4])
    csv = tmp_path / "bars.csv"
    bars.rename_axis("start").to_csv(csv)
    (tmp_path / "manifest.json").write_text(
        json.dumps(dict(bars_sha256=hashlib.sha256(csv.read_bytes()).hexdigest()))
    )
    with pytest.raises(ValueError, match="dense UTC"):
        replay.panel(tmp_path, "2026-12-01", "2026-12-02")
    csv.write_bytes(b"edited")
    with pytest.raises(ValueError, match="digest"):
        replay.panel(tmp_path, "2026-12-01", "2026-12-02")


def test_summary_check_detects_disagreement():
    difference = replay.audit(dict(net=0.0002, n=401), dict(net=0.0001, n=400))
    assert len(difference["mismatches"]) == 2


@pytest.mark.skipif(
    not all(
        (replay.ROOT / p).is_file()
        for p in ("data/pilot/bars.csv", "data/raw/validation/bars.csv")
    ),
    reason="Requires the two private market panels",
)
def test_independent_replay_against_saved_aggregates():
    result = replay.run()
    assert not any(r["mismatches"] for r in result["checks"].values())
    assert all(r["min_exit_age_hours"] >= 1 for r in result["clocks"].values())
    for key in ("validation", "report"):
        change = result["trade_changes"][key]
        scores = result["followup"][key]["models"]
        assert change["common"] + change["added"] == scores["gte"]["trades"]
        assert change["common"] + change["removed"] == scores["baseline"]["trades"]
        assert change["added_net"] - change["removed_net"] == pytest.approx(
            scores["gte"]["net"] - scores["baseline"]["net"]
        )
