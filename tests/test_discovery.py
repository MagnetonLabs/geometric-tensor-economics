"""Synthetic market histories for the follow-up forecasting API."""

import numpy as np
import pandas as pd
import pytest
from sklearn.linear_model import LinearRegression, Ridge
from sklearn.preprocessing import StandardScaler

from gte_ade.backtest import PLAIN
from gte_ade.discovery import (
    BASE,
    MODELS,
    VENUES,
    build_features,
    fit_live,
    forecast,
    predict_live,
)
from gte_ade.geometry import graph, quote, tensor


def panel(n=320):
    idx = pd.date_range("2024-01-23 01:00", periods=n, freq="h", tz="UTC", name="start")
    frame = pd.DataFrame(index=idx)
    rng = np.random.default_rng(712)
    for venue in VENUES:
        frame[venue] = 100 * np.exp(rng.normal(0, 0.002, n).cumsum())
        frame[venue + "_volume"] = rng.uniform(1, 100, n)
    return frame


def test_exact_triangle_and_controls_are_causal():
    df = panel()
    f = build_features(df)
    assert f.index.equals(df.index)
    assert f.iloc[:59].isna().all().all()
    prices = df[list(VENUES)].to_numpy()
    returns = tensor(prices.T[None])[0]
    compressed, exact, flow, _ = graph(returns[:, 12:60])
    assert not np.allclose(compressed, exact)
    p = np.log(prices[59])
    cost, shared, pair = quote(p, exact)
    row = f.iloc[59]
    np.testing.assert_allclose(row[["d01", "d02", "d12"]], exact)
    np.testing.assert_allclose(
        row[["cost", "shared", "pair", "gap", "r0_12", "te20", "vol1"]],
        [
            cost,
            shared - p[2],
            pair - p[2],
            p[:2].mean() - p[2],
            returns[0, 59, 2],
            flow[2, 0],
            np.log1p(df.bitfinex_volume.iloc[59]),
        ],
    )
    df.iloc[200:] *= 2
    pd.testing.assert_frame_equal(
        build_features(df).iloc[:200], f.iloc[:200], check_exact=True
    )


@pytest.mark.parametrize("column", ["bitstamp", "coinbase_volume"])
def test_gaps_force_full_warmup(column):
    df = panel()
    df.loc[df.index[215], column] = np.nan
    f = build_features(df)
    assert f.iloc[214].notna().all()
    assert f.iloc[215:275].isna().all().all()
    assert f.iloc[275].notna().all()
    predictions = forecast(f, df.coinbase, "2024-02-01")
    assert predictions.iloc[:10][MODELS].isna().all().all()
    assert predictions.iloc[:10].y.notna().all()
    assert predictions.iloc[10].notna().all()


def test_monthly_fit_and_decision_calendar():
    df = panel(950)
    f = build_features(df)
    close = df.coinbase
    predictions = forecast(f, close, "2024-02-01 01:00")
    expected = pd.date_range(
        pd.Timestamp("2024-02-01 06:00", tz="UTC"), df.index[-8], freq="6h"
    )
    assert predictions.index.equals(expected)
    assert predictions.columns.tolist() == ["y", *MODELS]
    # Directly reconstruct each month from prior hourly labels. The last
    # training decision is eight hours before refit, with an exit one hour before.
    for refit in pd.to_datetime(["2024-02-01", "2024-03-01"], utc=True):
        t = predictions.index[predictions.index >= refit][0]
        train = f.loc[: refit - pd.Timedelta(hours=8)].dropna()
        y = (close.shift(-7) / close.shift(-1) - 1).loc[train.index]
        scaler = StandardScaler().fit(train[BASE])
        x, z = scaler.transform(train[BASE]), scaler.transform(f.loc[[t], BASE])
        model = Ridge(alpha=10).fit(x, y)
        slope = train.shared.dot(y) / train.shared.dot(train.shared)
        row = predictions.loc[t]
        plain_scale = StandardScaler().fit(train[PLAIN])
        plain = Ridge(alpha=10).fit(plain_scale.transform(train[PLAIN]), y)
        assert row.plain == pytest.approx(
            plain.predict(plain_scale.transform(f.loc[[t], PLAIN]))[0]
        )
        assert row.baseline == pytest.approx(model.predict(z)[0])
        projection = LinearRegression().fit(x, train.shared)
        residual = train.shared.to_numpy() - projection.predict(x)
        added = StandardScaler().fit(residual[:, None])
        design = np.column_stack([x, added.transform(residual[:, None])])
        test_residual = f.at[t, "shared"] - projection.predict(z)
        test = np.column_stack([z, added.transform(test_residual[:, None])])
        expected_gte = Ridge(alpha=10).fit(design, y).predict(test)[0]
        assert row.gte == pytest.approx(expected_gte)
        assert row.direct == f.at[t, "shared"]
        assert row.calibrated == pytest.approx(slope * row.direct)
        assert row.momentum == close[t] / close[t - pd.Timedelta(hours=6)] - 1
        assert (
            row.y
            == close[t + pd.Timedelta(hours=7)] / close[t + pd.Timedelta(hours=1)] - 1
        )
        assert row.zero == 0
    assert not np.allclose(predictions.gte, predictions.baseline)


def test_duplicate_signal_cannot_change_ridge_penalty():
    df = panel()
    f = build_features(df)
    f.shared = f.pair
    result = forecast(f, df.coinbase, "2024-02-01")
    assert result.baseline.notna().all()
    np.testing.assert_array_equal(result.gte, result.baseline)
    # Dropping a redundant signal is a training-only decision.
    f.loc[result.index, "shared"] += 0.5
    result = forecast(f, df.coinbase, "2024-02-01")
    np.testing.assert_array_equal(result.gte, result.baseline)


def test_no_future_marks_scaling_or_boundary_label_leakage():
    df = panel()
    f = build_features(df)
    t = pd.Timestamp("2024-02-01", tz="UTC")
    initial = forecast(f, df.coinbase, t)
    # Future observations cannot influence this forecast, even when the
    # actual label turns out to be unobservable.
    later = df.copy()
    later.loc[t + pd.Timedelta(hours=1) :] *= 3
    later.loc[t + pd.Timedelta(hours=7), "coinbase"] = np.nan
    changed = forecast(build_features(later), later.coinbase, t)
    assert pd.isna(changed.y.iloc[0]) and pd.notna(initial.y.iloc[0])
    np.testing.assert_array_equal(changed.loc[t, MODELS], initial.loc[t, MODELS])
    # The refit instant itself is excluded from the training outcomes.
    close = df.coinbase.copy()
    close.at[t] *= 1.7
    perturbed = forecast(f, close, t)
    fitted = ["gte", "baseline", "calibrated", "plain"]
    pd.testing.assert_frame_equal(perturbed[fitted], initial[fitted], check_exact=True)


def test_incomplete_history_and_invalid_calendars():
    df = panel(120)
    f = build_features(df)
    assert forecast(f, df.coinbase, df.index[0])[MODELS].isna().all().all()
    assert forecast(f, df.coinbase, "2025-01-01").empty
    assert build_features(df.iloc[:20]).isna().all().all()
    with pytest.raises(ValueError):
        forecast(f, df.coinbase, df.index[0], 0)
    with pytest.raises(ValueError):
        forecast(f, df.coinbase.iloc[::-1], df.index[0])
    with pytest.raises(ValueError):
        build_features(df.drop(df.index[8]))
    with pytest.raises(ValueError):
        build_features(df.shift(freq="30min"))
    with pytest.raises(ValueError):
        build_features(df.assign(coinbase_volume=-1))
    with pytest.raises(ValueError):
        build_features(df.assign(bitfinex=0))


def test_live_refit_matches_historical_forecasts_and_purges_future():
    df = panel()
    f = build_features(df)
    at = pd.Timestamp("2024-02-01", tz="UTC")
    expected = forecast(f, df.coinbase, at).iloc[0].drop(["momentum", "y"])
    model = fit_live(f, df.coinbase, at)
    assert model.last_exit == at - pd.Timedelta(hours=1)
    assert model.n_train == 215 - 59 - 7
    row = f.loc[at]
    assert predict_live(model, row) == pytest.approx(expected.to_dict())
    assert all(np.isnan(v) for v in predict_live(model, f.iloc[0]).values())
    df.loc[at:] *= 2
    repeated = fit_live(build_features(df), df.coinbase, at)
    assert predict_live(model, row) == predict_live(repeated, row)
    with pytest.raises(ValueError, match="No mature"):
        fit_live(f, df.coinbase, df.index[60])
    with pytest.raises(ValueError, match="precedes"):
        predict_live(model, f.iloc[100])


def test_logged_live_outcomes_refit_without_changing_frozen_model():
    df = panel()
    f = build_features(df)
    at = df.index[260]
    x, p = f.iloc[:215], df.coinbase.iloc[:215]
    frozen = fit_live(x, p, at)
    before = predict_live(frozen, f.loc[at])
    # The first label beyond the original 215-hour panel is at index 208.
    logged = f.iloc[208:].copy()
    logged["y"] = df.coinbase.shift(-7) / df.coinbase.shift(-1) - 1
    logged.loc[df.index[253] :, "y"] = 100  # exit at or after the asof
    live = fit_live(x, p, at, matured=logged)
    full = fit_live(f, df.coinbase, at)
    assert live.n_train == full.n_train == frozen.n_train + 45
    assert live.last_exit == full.last_exit == df.index[259]
    assert predict_live(live, f.loc[at]) == pytest.approx(predict_live(full, f.loc[at]))
    assert predict_live(frozen, f.loc[at]) == before
    assert predict_live(live, f.loc[at])["gte"] != before["gte"]
    with pytest.raises(ValueError, match="overlapping"):
        fit_live(f, df.coinbase, at, matured=logged)
