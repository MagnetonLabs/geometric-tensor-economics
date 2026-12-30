"""Measurement must respect the frozen observer's inclusion rules."""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from experiments import measurement as m
from gte_ade.v2 import panel, statistics


def sample(n=100, gaps=()):
    valid = np.ones((n, 3), dtype=bool)
    for i, j in gaps:
        valid[i, j] = False
    missing = ~valid.all(axis=1)
    level = np.tile(np.arange(3, dtype=float), (n, 1))
    level[missing] = np.nan
    history = np.convolve(missing.astype(int), np.ones(6), mode="full")[:n] == 0
    history[:5] = False
    base = pd.DataFrame(
        {f"variation{i}": np.where(history, i + 0.1, np.nan) for i in range(3)}
    )
    return panel.Panel(
        base,
        pd.DataFrame(index=base.index),
        level,
        pd.DataFrame({"segment": missing.cumsum()}),
        {},
        {},
        {},
    ), valid


def test_interruptions_and_right_censoring_are_separate():
    data, valid = sample(gaps=((40, 1), (50, 2), (50, 0)))
    result = m.measurements(data, valid, start=10)
    assert result["median"]["n"] == 78
    row = result["horizons"]["5"]
    assert row["inputs"] == 78
    assert row["interrupted_by"] == {"kraken": 5, "coinbase+bitstamp": 4}
    assert row["coinbase_path_intact_but_excluded"] == 5
    assert row["interrupted"] == 9
    assert row["beyond_end"] == 5
    assert row["matched"] == row["flat_median"] == 64
    assert row["variation_bp"]["matched"]["p95"] == pytest.approx(3.3)
    for h in result["horizons"].values():
        assert h["matched"] + h["interrupted"] + h["beyond_end"] == 78
        assert h["interrupted"] == sum(h["interrupted_by"].values())


def test_fractional_weights_for_median_ties_and_disjoint_sets():
    d, v = sample()
    d.levels[5:7] = [[1, 1, 3], [0, 1, 1]]
    d.levels[7:9] = [[2, 2, 2], [1, 0, 2]]
    s = m._median(d.levels[5:9])
    assert s["ties"] == 3
    assert list(s["share"].values()) == pytest.approx(
        [(1.5 + 1 / 3) / 4, (1 + 1 / 3) / 4, (0.5 + 1 / 3) / 4]
    )
    a = m.measurements(d, v)
    assert a["horizons"]["1"]["disjoint_median_venues"] == 1
    assert a["basis_bp"]["coinbase_minus_bitstamp"]["p50"] == -2
    assert a["horizons"]["5"]["variation_bp"]["interrupted"]["mean"] is None
    assert m.measurements(d, v, 99)["horizons"]["5"]["initial_median"]["n"] == 0
    with pytest.raises(ValueError, match="Missing"):
        m._median([[1, np.nan, 3]])


def test_contradictory_gaps_rejected():
    d, valid = sample(gaps=((45, 1),))
    with pytest.raises(ValueError, match="Invalid"):
        m.measurements(d, valid[:10])
    d.clocks["segment"] = 0
    with pytest.raises(ValueError, match="path"):
        m.measurements(d, valid)
    valid[45] = True
    with pytest.raises(ValueError, match="marks"):
        m.measurements(d, valid)


def test_observer_age_reset_depth_and_complete_quarters(monkeypatch):
    frames = []
    for quarter in range(1, 33):
        t = quarter * m.SECOND // 4
        books = {
            v: dict(
                mono_ns=t - m.SECOND,
                exchange_ns=t - 2 * m.SECOND,
                bids=[1] * 10,
                asks=[2] * 10,
            )
            for v in m.VENUES
        }
        activity = {v: {} for v in m.VENUES}
        if quarter == 10:
            activity["kraken"]["gaps"] = 1
        if quarter == 16:
            books["bitstamp"]["exchange_ns"] -= 1
        if quarter == 20:
            books["coinbase"]["mono_ns"] -= 1
        if quarter == 24:
            books["kraken"]["asks"].pop()
        if quarter == 28:
            del books["bitstamp"]["exchange_ns"]
        frames.append(
            SimpleNamespace(mono_ns=t, utc_ns=t, activity=activity, books=books)
        )
    monkeypatch.setattr(m.replay, "frames", lambda _: iter(frames))
    grid = []
    assert list(m._frames(None, 7, grid)) == frames
    assert grid == [
        [False] * 3,
        [True] * 3,
        [True, False, True],
        [True, True, False],
        [False, True, True],
        [True, False, True],
        [True, True, False],
    ]


def test_power_uses_scheduled_seconds_and_coverage_once():
    series = np.random.default_rng(32).normal(size=3600)
    series[::4] = np.nan
    row = statistics.power_plan(series, 0.01, family=5)
    x = m.sensitivity(row, 3600, 5)
    y = m.sensitivity(row, 14400, 5)
    z = m.sensitivity(row, 3600, 23)
    assert x["required_seconds"] == row["required_seconds"] < z["required_seconds"]
    assert x["detectable_bp2"] == pytest.approx(row["minimum_detectable_effect"])
    assert 2 * y["detectable_bp2"] == pytest.approx(x["detectable_bp2"])
    assert x["detectable_percent_of_reference"] == pytest.approx(
        100 * x["detectable_bp2"]
    )
    assert m.sensitivity({"status": "no_data"}, 3600, 5) == {"status": "unavailable"}


def test_never_open_unscored_evaluation(monkeypatch, tmp_path):
    (tmp_path / "development.json").write_text("{}")
    seal = {"development_result_sha256": m.campaign.digest_json({})}
    monkeypatch.setattr(m.campaign, "_verify", lambda _: (tmp_path, seal))
    monkeypatch.setattr(m.campaign, "tape", lambda _: pytest.fail("opened recording"))

    def refuse(*args, **kwargs):
        raise ValueError("not scored")

    monkeypatch.setattr(m.public_check, "check", refuse)
    with pytest.raises(ValueError, match="not scored"):
        m.audit("fixture", "evaluation")
    with pytest.raises(ValueError, match="Unknown"):
        m.audit("fixture", "holdout")
