"""Synthetic six-hour decisions only. No market data or model fitting."""

import json

import numpy as np
import pandas as pd
import pytest

from gte_ade.discovery import MODELS
from gte_ade.evaluation import evaluate, paper_position

SPLIT = pd.Timestamp("2026-06-01", tz="UTC")


def _labels(frame, close):
    frame["y"] = (close.shift(-7) / close.shift(-1) - 1).reindex(frame.index)


def _example():
    times = pd.date_range(
        "2026-01-01", "2026-12-01", freq="h", tz="UTC", inclusive="left"
    )
    close = pd.Series(100.0, index=times)
    close.iloc[7::12] = 101.0
    frame = pd.DataFrame(0.0, columns=MODELS, index=times[::6][:-1])
    frame.loc[frame.index.hour.isin([0, 12]), "gte"] = 0.02
    _labels(frame, close)
    return frame, close


def test_exact_hurdle():
    cutoff = 2 * 0.001 / (1 - 0.001) + 0.003
    assert paper_position(cutoff, 10, 30) == 0
    assert paper_position(np.nextafter(cutoff, np.inf), 10, 30) == 0.5
    assert paper_position(0.002, 10, 0) == 0
    assert paper_position(np.nan, 5, 0) == paper_position(1.0, 5, None) == 0
    for args in [(0, -1, 0), (0, 10000, 0), (1, 5, -1), (np.inf, 10, 0)]:
        with pytest.raises(ValueError):
            paper_position(*args)


def test_profitable_synthetic_path_paired_bootstrap_and_exposure():
    frame, close = _example()
    summary = evaluate(frame, close)
    json.dumps(summary, allow_nan=False)
    validation = summary["validation"]
    report = summary["report"]
    assert validation["calendar"]["decisions"] == 603
    assert (
        validation["models"]["gte"]["margin_bp"] == 60
    )  # Same trades, prefer higher margin.
    assert report["calendar"]["decisions"] == 731
    assert report["calendar"]["days"] == 183
    assert report["models"]["zero"]["margin_bp"] is None
    assert report["models"]["zero"]["hit"] is None
    gte = report["models"]["gte"]
    assert gte["signals"] == gte["trades"] == 366
    assert gte["hit"] == 1 and gte["hit_n"] == 366
    assert gte["drawdown"] == 0 and gte["sortino"] is gte["sharpe"] is None
    assert gte["gross"] == pytest.approx(366 * 0.005)
    assert gte["turnover"] == pytest.approx(366 * 1.005)
    assert gte["cost"] == pytest.approx(366 * 1.005e-3)
    for fee in [0, 5, 10, 25]:
        assert gte["net_by_fee_bp"][str(fee)] == pytest.approx(
            366 * (0.005 - 1.005 * fee / 1e4)
        )
    assert gte["break_even_fee_bp"] == pytest.approx(50 / 1.005)
    passive = summary["passive"]
    assert passive["exposure"] == 0.5 * 366 / 731
    assert passive["net"] == pytest.approx(passive["exposure"] * (0.01 - 0.00201))
    comparisons = summary["comparisons"]
    assert comparisons["gte"] == comparisons["vs_baseline"]
    for key in ("value", "lower", "upper"):
        assert comparisons["gte"][key] == pytest.approx(gte["net"])
    assert comparisons["vs_passive"]["value"] == pytest.approx(
        gte["net"] - passive["net"]
    )
    assert summary["gate"]["pass"] is True


def test_purge_freeze_reprice_and_common_margin():
    frame, close = _example()
    frame.loc[frame.index < SPLIT, "baseline"] = 0.003
    frame.loc[frame.index < SPLIT, "gte"] = 0.0035
    frame.loc[frame.index < SPLIT, "plain"] = 0.0
    frame.loc[frame.index[:9], "plain"] = 0.1
    frame.loc[SPLIT - pd.Timedelta(hours=6), "plain"] = 0.1  # Purged.
    frame.loc[frame.index >= SPLIT, ["gte", "baseline", "plain"]] = 0.0035
    summary = evaluate(frame, close)
    rules = summary["validation"]["models"]
    assert rules["gte"]["margin_bp"] == 10
    assert rules["baseline"]["margin_bp"] == 0
    assert rules["plain"]["margin_bp"] is None
    assert summary["validation"]["candidates"]["plain"]["60"]["trades"] == 9
    assert summary["report"]["models"]["plain"]["trades"] == 0
    assert summary["baseline_at_gte_margin"]["margin_bp"] == 10
    assert summary["comparisons"]["vs_baseline_at_gte_margin"]["value"] == 0
    # The two models make identical predictions in the report interval.
    assert summary["comparisons"]["vs_baseline"] == dict(value=0, lower=0, upper=0)
    assert summary["gate"]["pass"] is False
    frame.loc[frame.index >= SPLIT, "gte"] = 0.0
    close.loc[SPLIT:] = 200.0
    _labels(frame, close)
    assert evaluate(frame, close)["validation"] == summary["validation"]


def test_unpriced_exit_disqualifies_margin_and_report():
    frame, close = _example()
    # Only the least selective validation margin opens before this gap.
    frame.loc[frame.index[0], "gte"] = 0.003
    close.iloc[7] = np.nan
    close.loc[SPLIT + pd.Timedelta(hours=7)] = np.nan
    _labels(frame, close)
    result = evaluate(frame, close)
    json.dumps(result, allow_nan=False)
    candidates = result["validation"]["candidates"]["gte"]
    assert candidates["0"]["net"] is None
    assert candidates["10"]["net"] is not None
    gte = result["report"]["models"]["gte"]
    assert gte["margin_bp"] == 60
    assert gte["fills"] == gte["unpriced_exits"] == 1
    assert gte["trades"] == 0 and gte["blocked"] == 365
    assert gte["net"] is gte["turnover"] is gte["net_by_fee_bp"]["25"] is None
    assert result["comparisons"]["gte"] == dict(value=None, lower=None, upper=None)
    assert result["passive"]["exposure"] is None
    assert result["gate"]["pass"] is False
    assert not result["gate"]["criteria"]["no_unpriced_active_exits"]


def test_unfilled_entry_and_passive_mark_gap():
    frame, close = _example()
    frame.loc[SPLIT + pd.Timedelta(hours=12), "gte"] = 0
    # Idle at this daily passive mark.
    close.loc[SPLIT + pd.Timedelta(hours=19)] = np.nan
    close.loc[SPLIT + pd.Timedelta(hours=25)] = np.nan  # Active buy with missing entry.
    _labels(frame, close)
    result = evaluate(frame, close)
    gte = result["report"]["models"]["gte"]
    assert gte["signals"] == 365 and gte["unfilled"] == 1
    # Adjacent gaps affect three distinct labels at t = 12, 18 and 24.
    assert gte["trades"] == 364 and gte["n"] == 728
    assert gte["unpriced_exits"] == 0 and gte["net"] > 0
    assert result["passive"]["exposure"] == 0.5 * 364 / 731
    assert result["passive"]["missing_marks"] == 1
    assert result["comparisons"]["vs_passive"]["value"] is not None
    assert result["comparisons"]["vs_passive"]["lower"] is None
    assert result["gate"]["pass"] is False


def test_drift_both_legs_reopening_and_no_borrowing():
    frame, close = _example()
    close[:] = 100
    frame["gte"] = 0.003
    _labels(frame, close)
    result = evaluate(frame, close)
    gte = result["report"]["models"]["gte"]
    assert gte["signals"] == 731 and gte["trades"] == 500 and gte["unfunded"] == 231
    assert gte["cost"] == 0.5 and gte["drawdown"] == pytest.approx(0.5)
    assert gte["net_by_fee_bp"] == {"0": 0.0, "5": -0.25, "10": -0.5, "25": None}
    assert gte["hit"] is None and gte["mse_bp2"] == pytest.approx(30**2)
    assert result["gate"]["pass"] is False


def test_guard_grid_marks_and_labels():
    frame, close = _example()
    with pytest.raises(ValueError, match="six-hour"):
        evaluate(frame.drop(frame.index[2]), close)
    with pytest.raises(ValueError, match="UTC"):
        evaluate(frame.tz_convert("America/Chicago"), close)
    with pytest.raises(ValueError, match="hours"):
        evaluate(frame, close.drop(close.index[20]))
    with pytest.raises(ValueError, match="positive"):
        evaluate(frame, -close)
    with pytest.raises(ValueError, match="Labels"):
        evaluate(frame.assign(y=frame.y.shift(1)), close)
    with pytest.raises(ValueError, match="coverage"):
        evaluate(frame.assign(gte=np.nan), close)


def test_exit_day_risk_and_circular_paired_blocks():
    frame, close = _example()
    frame["baseline"] = frame.gte
    frame.loc[frame.index >= SPLIT, ["gte", "baseline"]] = 0
    days = pd.date_range(SPLIT, periods=183, freq="D")
    frame.loc[days[:-1:6] + pd.Timedelta(hours=18), "gte"] = 0.009
    frame.loc[days[::11], "baseline"] = 0.009
    result = evaluate(frame, close)

    # An 18:00 signal exits at 01:00 the following UTC day.
    pnl = np.zeros(183)
    pnl[1::6] = 0.5 * ((100 / 101) * 0.999 - 1.001)
    gte = result["report"]["models"]["gte"]
    assert gte["drawdown"] == pytest.approx(-pnl.sum())
    assert gte["sharpe"] == pytest.approx(np.sqrt(365) * pnl.mean() / pnl.std(ddof=1))
    assert gte["sortino"] == pytest.approx(
        np.sqrt(365) * pnl.mean() / np.sqrt((pnl**2).mean())
    )

    # Compute via 26 full circular block sums and one last day per draw.
    paired = pnl.copy()
    paired[::11] -= 0.5 * (1.01 * 0.999 - 1.001)
    blocks = sum(np.roll(paired, -j) for j in range(7))
    starts = np.random.default_rng(1729).integers(183, size=(5000, 27))
    totals = blocks[starts[:, :26]].sum(axis=1) + paired[starts[:, -1]]
    comparison = result["comparisons"]["vs_baseline"]
    assert comparison["value"] == pytest.approx(paired.sum())
    assert [comparison["lower"], comparison["upper"]] == pytest.approx(
        np.percentile(totals, [2.5, 97.5])
    )
