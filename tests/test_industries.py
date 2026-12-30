"""Synthetic session panels and exact small-portfolio checks."""

import numpy as np
import pandas as pd
import pytest
from scipy.stats import spearmanr

from gte_ade import industries as ind


def panel():
    dates = pd.bdate_range("2009-01-02", "2011-01-12").difference(
        pd.to_datetime(["2010-01-01", "2010-12-31"])
    )
    rng = np.random.default_rng(2100)
    return pd.DataFrame(
        rng.normal(0.0002, 0.02, (len(dates), 12)), index=dates, columns=ind.INDUSTRIES
    )


def test_lagged_regression_geometry_and_future_perturbation():
    data = panel()
    t, j = 239, 2
    features = ind.build_features(data)
    day = data.index[t]
    f = features.loc[(day, data.columns[j])]
    lag = data.iloc[t - 126 : t]
    today = data.iloc[t]
    corr = np.corrcoef(lag, rowvar=False)
    candidates = [k for k in range(12) if k != j]
    s1, s2 = sorted(candidates, key=lambda k: -corr[j, k])[:2]
    assert (f.source1, f.source2) == (data.columns[s1], data.columns[s2])
    points = lag.to_numpy() - lag.to_numpy().mean(axis=0)
    points /= 2 * np.linalg.norm(points, axis=0)
    a, b, c = [
        np.linalg.norm(points[:, i] - points[:, k])
        for i, k in [(s1, s2), (s1, j), (s2, j)]
    ]
    np.testing.assert_allclose([f.a, f.b, f.c], [a, b, c])
    y = lag.sub(lag.mean(axis=1), axis=0).to_numpy()
    implied = []
    for source in (s1, s2):
        design = np.column_stack([np.ones(126), y[:, source]])
        alpha, beta = np.linalg.lstsq(design, y[:, j], rcond=None)[0]
        implied.append(alpha + beta * (today.iloc[source] - today.mean()))
    gap = sum(implied) / 2 - (today.iloc[j] - today.mean())
    assert f.gap == pytest.approx(gap)
    assert f.independent == pytest.approx(gap / (1 + np.exp(8 * (b + c) / 2)))
    assert f.shared == pytest.approx(gap / (1 + np.exp(8 * (b + c - a) / 2)))
    last = data.iloc[t - 19 : t + 1]
    relative = last.iloc[:, j] - last.mean(axis=1)
    assert f.sum5 == pytest.approx(relative.iloc[-5:].sum())
    assert f.sum20 == pytest.approx(relative.sum())
    data.iloc[t + 1 :] *= 2
    pd.testing.assert_frame_equal(
        ind.build_features(data).loc[:day], features.loc[:day], check_exact=True
    )
    data.iloc[t, j] += 0.5
    changed = ind.build_features(data).loc[day]
    cols = ["a", "b", "c", "source1", "source2"]
    pd.testing.assert_frame_equal(
        changed[cols], features.loc[day, cols], check_exact=True
    )


def test_source_ties_and_incomplete_panel():
    data = panel()
    data.iloc[:, 1] = data.iloc[:, 0]
    data.iloc[:, 2] = data.iloc[:, 0] * 1.001
    features = ind.build_features(data)
    target = features.xs(ind.INDUSTRIES[2], level="industry")
    assert target.source1.eq(ind.INDUSTRIES[0]).all()
    assert target.source2.eq(ind.INDUSTRIES[1]).all()
    data.iloc[20, 3] = np.nan
    with pytest.raises(ValueError, match="complete"):
        ind.build_features(data)
    with pytest.raises(ValueError, match="ordered"):
        ind.build_features(data.iloc[::-1])


def _ridge(train, test, y):
    x = (train - train.mean(axis=0)) / train.std(axis=0)
    z = (test - train.mean(axis=0)) / train.std(axis=0)
    beta = np.linalg.solve(x.T @ x + 10 * np.eye(x.shape[1]), x.T @ (y - y.mean()))
    return y.mean() + z @ beta


def test_january_refit_strict_purge_and_observed_holidays():
    data = panel()
    result, folds = ind.forecast(data)
    features = ind.build_features(data)
    assert (
        result.index.get_level_values("decision")
        .unique()
        .equals(data.loc["2010":].index[:-2])
    )
    assert folds[0]["last_training_decision"] == "2009-12-29"
    assert folds[0]["last_training_exit"] == "2009-12-31"
    assert folds[1]["last_training_decision"] == "2010-12-28"
    assert folds[1]["last_training_exit"] == "2010-12-30"
    cross = result.loc[pd.Timestamp("2010-12-30")]
    assert (cross.entry == pd.Timestamp("2011-01-03")).all()
    assert (cross.exit == pd.Timestamp("2011-01-04")).all()
    marks = data.loc["2011-01-04"]
    np.testing.assert_allclose(cross.y, marks - marks.mean())
    np.testing.assert_allclose(cross.raw, marks)
    for fold in folds:
        year = fold["year"]
        start = data.index.searchsorted(pd.Timestamp(f"{year}-01-01"))
        dates = data.index[126 : start - 2]
        train = features.loc[dates]
        t = pd.Timestamp(fold["first_decision"])
        x = train[ind.CONTROLS].to_numpy()
        z = features.loc[t, ind.CONTROLS].to_numpy()
        realized = data.to_numpy()[128:start]
        y = (realized - realized.mean(axis=1, keepdims=True)).ravel()
        assert len(train) == 12 * fold["training_sessions"]
        # Independent checks use unscaled controls for OLS, then normal equations for ridge.
        projection = np.linalg.lstsq(
            np.column_stack([np.ones(len(x)), x]), train.shared, rcond=None
        )[0]
        residual = (
            train.shared.to_numpy() - np.column_stack([np.ones(len(x)), x]) @ projection
        )
        new = (
            features.loc[t].shared.to_numpy()
            - np.column_stack([np.ones(len(z)), z]) @ projection
        )
        expected_gte = _ridge(
            np.column_stack([x, residual]), np.column_stack([z, new]), y
        )
        np.testing.assert_allclose(result.loc[t].control, _ridge(x, z, y), atol=1e-12)
        np.testing.assert_allclose(result.loc[t].gte, expected_gte, atol=1e-12)
    data.loc["2011-01-04":] *= 2
    changed, _ = ind.forecast(data)
    last = pd.Timestamp("2011-01-03")
    pd.testing.assert_frame_equal(
        changed.loc[:last, ind.MODELS], result.loc[:last, ind.MODELS], check_exact=True
    )


def test_duplicate_feature_cannot_change_ridge_penalty():
    rng = np.random.default_rng(912)
    x = rng.normal(size=(100, 9))
    x[:80, -1] = 0.2 * x[:80, 2] + x[:80, 5] - 0.2
    control, gte = ind._fit(x[:80], x[80:], rng.normal(size=80))
    np.testing.assert_array_equal(gte, control)


def test_both_fee_legs_use_raw_exit_notional_and_flat_ties():
    score = np.array([[3] * 4 + [1] * 4 + [-1] * 4, [0] * 12])
    raw = np.array(
        [[0.02, 0.03, 0.04, 0.01, 0, 0, 0, 0, 0.05, -0.01, 0.04, 0.09], [0.001] * 12]
    )
    y = raw - raw.mean(axis=1, keepdims=True)
    gross, volume = ind._portfolio(score, raw)
    long, short = 0.02 + 0.03 + 0.04, -0.01 + 0.04 + 0.09
    expected_gross = (long - short) / 6
    expected_volume = 2 + (long + short) / 6
    np.testing.assert_allclose(gross, [expected_gross, 0])
    np.testing.assert_allclose(volume, [expected_volume, 0])
    summary, net = ind._score(score, raw, y)
    assert summary["active_days"] == summary["rank_days"] == 1
    assert summary["rank_correlation"] == pytest.approx(
        spearmanr(score[0], y[0]).statistic
    )
    assert summary["mse_bp2"] == pytest.approx(((score - y) ** 2).mean() * 1e8)
    for f in (0, 10, 25):
        assert summary["net_by_fee_bp"][str(f)] == pytest.approx(
            expected_gross - expected_volume * f / 1e4
        )
    assert net[0] == pytest.approx(expected_gross - expected_volume * 0.001)
    assert net[1] == 0
    assert ind._score(np.zeros_like(score), raw, y)[0]["rank_correlation"] is None


def test_paired_circular_bootstrap_matches_manual_wrap():
    gte = np.linspace(-0.001, 0.002, 23)
    baseline = gte * 0.8 + 0.0002
    intervals = ind._intervals(gte, baseline)
    starts = np.random.default_rng(1729).integers(0, 23, size=(5000, 2))
    indices = np.column_stack(
        [
            (starts[:, 0, None] + np.arange(20)) % 23,
            (starts[:, 1, None] + np.arange(3)) % 23,
        ]
    )
    for name, values in (("gte", gte), ("gte_minus_control", gte - baseline)):
        samples = values[indices].mean(axis=1) * 10_000
        lower, upper = np.percentile(samples, [2.5, 97.5])
        assert intervals[name] == pytest.approx(
            dict(mean=values.mean() * 10_000, lower=lower, upper=upper)
        )
