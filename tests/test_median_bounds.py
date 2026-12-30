"""Partial measurement is a sensitivity calculation and never a training label."""

from fractions import Fraction as Q
from itertools import permutations, product
from statistics import median

import numpy as np
import pandas as pd
import pytest

from experiments import median_bounds as mb
from experiments import median_check as mc
from experiments import v2_rehearsal


def _frame(y, h=2):
    n = len(y)
    df = pd.DataFrame(dict.fromkeys(mb.METHODS, np.zeros(n)))
    df["y"] = y
    df["second"] = np.arange(n) + mb.study.INITIAL
    df["horizon"] = h
    df["target"] = "consensus"
    return df


def test_unordered_survivors_give_sharp_limits():
    for slots in permutations([np.nan, -3.0, 5.0]):
        assert mb.endpoints([3, 2, 6], slots) == (-6, 2)
        for missing in [-100, -3, 0, 5, 100]:
            value = median([missing, -3, 5]) - 3
            assert -6 <= value <= 2
    assert mb.endpoints([2, 2, 6], [9, 9, np.nan]) == (7, 7)
    assert mb.endpoints([2, 2, 6], [9, 3, 2]) == (1, 1)
    assert mb.endpoints([1, 2, 3], [np.nan, 0, np.nan]) is None


def test_all_integer_predictions_and_common_endpoint():
    start = (2, 0, 6)
    contrasts = {
        k: mb.PAIRS[k] for k in ("data_simple", "representation_rich", "interaction")
    }
    bounds = mb.endpoints(start, [1, np.nan, 9])
    for values in product([-3, 0, 5], repeat=4):
        fs = dict(zip("ABCD", map(Q, values), strict=True))
        direct = mc.loss_extremes(start, [1, None, 9], fs, contrasts)
        for name, terms in contrasts.items():
            proposed = mb.envelope(fs, terms, bounds)
            assert proposed == direct[name]
            for y in range(-1, 8):
                actual = sum((y - fs[a]) ** 2 - (y - fs[b]) ** 2 for a, b in terms)
                assert proposed[0] <= actual <= proposed[1]


def test_interaction_can_be_constant_on_a_free_endpoint():
    prices = dict(A=Q(0), B=Q(1), C=Q(1), D=Q(2))
    assert mb.envelope(prices, mb.PAIRS["representation_rich"], None) is None
    assert mb.envelope(prices, mb.PAIRS["representation_prices"], None) is None
    assert mb.envelope(prices, mb.PAIRS["interaction"], None) == (-2, -2)
    assert mb.envelope(prices, mb.PAIRS["interaction"], (-9, 1)) == (-2, -2)


def test_physical_paths_and_endpoint_decisions_can_change_sign(monkeypatch):
    # A first pair has a peer gap followed by an observable median of 3.
    # A second pair is flat throughout. The two comparisons use fixed predictions.
    monkeypatch.setattr(mb.study, "INITIAL", 5)
    levels = [[0, 0, 0], [0, np.nan, 0], [3, 3, 3]] + [[0, 0, 0]] * 7
    frame = _frame([np.nan] * 7 + [0.0, np.nan, np.nan])
    frame["prices_depth"] = 1.0
    frame.loc[1:6, mb.METHODS] = np.nan
    before = frame.copy()
    result = mb.summarize(frame, levels, 2)
    assert (result["common"], result["recovered"], result["partial"]) == (1, 1, 0)
    test = result["gain_bp2"]["liquidity"]
    assert test["common"]["lower"] == -1
    assert test["all_in_range"]["lower"] == test["all_in_range"]["upper"] == 2
    pd.testing.assert_frame_equal(before, frame)
    marks = [(0, 0, 0)] * 5 + [
        tuple(None if np.isnan(x) else x for x in r) for r in levels
    ]
    assert mc.verify_horizon(marks, frame, mb.PAIRS, 2, result) == 5 * len(mb.PAIRS)
    test["all_in_range"]["upper"] += 1
    with pytest.raises(ValueError, match="Upper"):
        mc.verify_horizon(marks, frame, mb.PAIRS, 2, result)


def test_two_quotes_allocate_width_and_one_quote_cannot():
    x = [[0, 0, 0], [1, np.nan, 3], [4, 3, 2], [2, 2, 2], [7, np.nan, 8]]
    frame = _frame([np.nan, np.nan, -1, np.nan, np.nan], 1)
    frame.loc[[1, 4], mb.METHODS] = np.nan
    frame.prices_depth = frame["A"] + 1
    result = mb.summarize(frame, x, 1)
    a = result["gain_bp2"]["liquidity"]
    assert result["missing"] == {"kraken": 2}
    assert a["width_by_missing_venue"] == dict(kraken=2.0, coinbase=0, bitstamp=0)
    assert a["all_in_range"]["n"] == 3
    assert a["all_in_range"]["lower"] <= Q(7, 3)
    assert a["all_in_range"]["upper"] >= Q(13, 3)
    x[1][0] = np.nan
    second = mb.summarize(frame, x, 1)
    free = second["gain_bp2"]["liquidity"]
    assert free["all_in_range"] == dict(status="unbounded", n=3, lower=None, upper=None)
    assert free["width_by_missing_venue"] is None
    assert second["gain_bp2"]["data_simple"]["all_in_range"]["lower"] == 0


def test_rounding_zero_and_empty_groups():
    for z in [Q(1, 3), Q(-1, 7), Q(10, 100), Q(0), Q(7), Q(1, 10**400)]:
        report = mb._average([(z, z)])
        mc.verify_interval([(z, z)], report)
        assert report["lower"] <= z <= report["upper"]
    mc.verify_interval([], mb._average([]))
    with pytest.raises(ValueError, match="Lower"):
        mc.verify_interval(
            [(Q(1, 3), Q(1, 3))], dict(status="bounded", n=1, lower=0.0, upper=1.0)
        )


def test_horizon_end_and_masks():
    frame = _frame([0.0, np.nan, np.nan])
    levels = np.zeros((3, 3))
    report = mb.summarize(frame, levels, 2)
    assert report["past_end"] == 2 and report["common"] == 1
    frame.loc[0, "y"] = 1
    with pytest.raises(ValueError, match="Different"):
        mb.summarize(frame, levels, 2)
    frame.loc[0, "y"] = np.nan
    with pytest.raises(ValueError, match="Path mask"):
        mb.summarize(frame, levels, 2)
    frame.loc[0, "A"] = np.nan
    with pytest.raises(ValueError, match="Forecast mask"):
        mb.summarize(frame, levels, 2)
    with pytest.raises(ValueError, match="Infinite"):
        mb.endpoints([1, 2, 3], [1, np.inf, 3])
    with pytest.raises(ValueError, match="surviving"):
        mc.loss_extremes([1, 2, 3], [None, None, 3], {}, {})


def test_artificial_books_keep_original_medians(tmp_path):
    path = tmp_path / "artificial.jsonl.gz"
    v2_rehearsal.write_tape(path, 561, 12)
    marks = []
    data = mb.panel.from_frames(mb._frames(path, 550, marks), limit=550)
    assert len(marks) == 550
    for h in (1, 5, 30):
        frame = _frame(data.outcome("consensus", h), h)
        frame.loc[~np.isfinite(data.levels).all(axis=1), mb.METHODS] = np.nan
        r = mb.summarize(frame, marks, h)
        assert r["common"] == np.isfinite(frame.y).sum()
        assert r["in_range"] == r["common"] + r["recovered"] + r["partial"]
