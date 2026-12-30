"""Synthetic-only tests for the V2 forecast family."""

import re

import numpy as np
import pandas as pd
import pytest
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler

from gte_ade.v2.predict import (
    IMBALANCE,
    MODELS,
    RETURNS,
    freeze,
    innovations,
    predict,
    rank_report,
)


def _panel(n=620):
    rng = np.random.default_rng(928)
    names = [*RETURNS, *IMBALANCE, "other"]
    base = pd.DataFrame(rng.normal(size=(n, len(names))), columns=names)
    geom = pd.DataFrame({"g": np.sin(base.r0_0)})
    tensor = pd.DataFrame({"t": base.r1_0 * base.r2_0})
    y = (geom.g + tensor.t + 0.01 * rng.standard_normal(n)).to_numpy(copy=True)
    return base, geom, tensor, y


def test_residual_scale_and_out_of_sample_projection():
    rng = np.random.default_rng(10)
    a = rng.normal(size=(170, 3))
    x = np.column_stack([a, a[:, 2], a[:, 1] + a[:, 2], np.ones(len(a))])
    z = rng.normal(size=(170, 2)) + 2 * x[:, :2]
    z = np.column_stack([z, 2 * z[:, 1] - z[:, 0], x[:, 0]])
    n = 140
    train, test = innovations(x[:n], z[:n], x[n:], z[n:])
    assert train.shape == (n, 2) and test.shape == (len(x) - n, 2)
    np.testing.assert_allclose(train.mean(axis=0), 0, atol=1e-13)
    np.testing.assert_allclose(train.T @ x[:n] / n, 0, atol=1e-13)
    design0 = np.column_stack([np.ones(n), x[:n]])
    raw = StandardScaler().fit_transform(z[:n, :2])
    expected = raw - design0 @ np.linalg.lstsq(design0, raw, rcond=1e-10)[0]
    np.testing.assert_allclose(train, expected, atol=1e-13)
    # A linear map estimated on raw training columns must explain the
    # withheld features as well. This fails if the test set was re-centered.
    design = np.column_stack([np.ones(len(x)), x, z])
    coef = np.linalg.lstsq(design[:n], train, rcond=None)[0]
    np.testing.assert_allclose(test, design[n:] @ coef, atol=1e-12)


def test_tiny_residual_and_affine_copy_cannot_change_fit():
    base, geom, tensor, y = _panel()
    geom["g"] = 5 + base.r2_4 - 2 * base.imb0
    tensor["t"] = base.r1_2 + 1e-10 * tensor.t
    # Test-only nonlinearity cannot rescue a training duplicate.
    geom.loc[441:, "g"] += 400
    tensor.loc[441:, "t"] -= 20
    args = (base, geom, tensor, y, 440, 441, 590, 5)
    rank = rank_report(*args)
    assert rank == {
        "n_train": 435,
        "n_test": 149,
        "base_columns": len(base.columns),
        "geometry_given_base": 0,
        "tensor_given_base": 0,
        "tensor_given_geometry_and_base": 0,
    }
    result = predict(*args)
    for name in ("geometry", "tensor", "gte"):
        np.testing.assert_array_equal(result[name], result["linear"])
    np.testing.assert_array_equal(result["boost_gte"], result["boost"])


def test_duplicate_within_block_and_between_blocks():
    base, geom, tensor, y = _panel()
    geom["other_g"] = np.cos(base.r0_0)
    duplicate = geom.assign(copy=2 * geom.g - 4 * geom.other_g + base.r1_0)
    tensor["t"] = 6 * geom.g - 4
    tail = (y, 430, 440, 615, 30)
    counts = rank_report(base, duplicate, tensor, *tail)
    assert counts["geometry_given_base"] == 2
    assert counts["tensor_given_base"] == 1
    assert counts["tensor_given_geometry_and_base"] == 0
    first = predict(base, geom, tensor, *tail)
    second = predict(base, duplicate, tensor, *tail)
    for name in MODELS:
        np.testing.assert_allclose(first[name], second[name], atol=1e-10)
    np.testing.assert_array_equal(second["gte"], second["geometry"])


def test_ridge_invariant_to_units_and_sign():
    base, geom, tensor, y = _panel()
    geom["second"] = np.cos(base.r1_0)
    tensor["second"] = base.r0_0 * base.r1_0
    remixed_g = geom * np.array([1e3, -1e-3])
    remixed_t = tensor * np.array([-1e-3, 1e3])
    tail = (y, 410, 430, 600, 5)
    original = predict(base, geom, tensor, *tail)
    changed = predict(base, remixed_g, remixed_t, *tail)
    for name in ("geometry", "tensor", "gte"):
        np.testing.assert_allclose(original[name], changed[name], rtol=0, atol=1e-12)


@pytest.mark.parametrize("horizon", [1, 5, 30])
def test_no_lookahead_training_cutoff_and_common_rows(horizon):
    base, geom, tensor, y = _panel()
    stop = 400 - horizon
    geom.iloc[20] = np.nan
    tensor.iloc[30] = np.nan
    base.iloc[40, 0] = np.nan
    y[100] = np.nan
    geom.iloc[411] = np.nan
    base.iloc[412, 2] = np.inf
    tensor.iloc[413] = np.nan
    y[433] = np.nan
    tail = (400, 410, 600, horizon)
    first = predict(base, geom, tensor, y, *tail)
    assert tuple(first) == MODELS
    assert rank_report(base, geom, tensor, y, *tail)["n_train"] == stop - 4
    expected = np.arange(410, 600)
    expected = expected[~np.isin(expected, [411, 412, 413])]
    for values in first.values():
        assert len(values) == len(y)
        np.testing.assert_array_equal(np.where(np.isfinite(values))[0], expected)
    # The first purged label ends exactly at the boundary. A change there
    # and to every later outcome cannot affect any fitted prediction.
    y[stop:] = np.nan
    for frame in (base, geom, tensor):
        frame.iloc[stop:410] *= 1e6
        frame.iloc[540:] *= 1.5
    second = predict(base, geom, tensor, y, *tail)
    for name in first:
        np.testing.assert_array_equal(second[name][:540], first[name][:540])


def test_designated_baselines_against_direct_fits():
    base, geom, tensor, y = _panel()
    base = base[base.columns[::-1]]  # column order cannot select the lags
    pred = predict(base, geom, tensor, y, 500, 502, 610, 5)
    for model, cols in [
        ("linear", base.columns),
        ("imbalance", IMBALANCE),
        ("lead_lag", RETURNS[:3]),
        ("var", RETURNS),
    ]:
        x = base[cols].to_numpy()
        scaler = StandardScaler().fit(x[:495])
        train, test = scaler.transform(x[:495]), scaler.transform(x[502:610])
        if model == "var":
            design = np.column_stack([np.ones(len(train)), train])
            coef = np.linalg.lstsq(design, y[:495], rcond=None)[0]
            expected = coef[0] + test @ coef[1:]
        else:
            expected = Ridge(alpha=10).fit(train, y[:495]).predict(test)
        np.testing.assert_allclose(pred[model][502:610], expected, atol=1e-12)


def test_planted_interaction_learned_and_repeatable():
    base, geom, tensor, _ = _panel(1200)
    y = (2 * tensor.t).to_numpy()
    args = (base, geom, tensor, y, 900, 920, 1200, 1)
    first = predict(*args)
    second = predict(*args)
    for key in MODELS:
        np.testing.assert_array_equal(first[key], second[key])
    losses = {k: np.mean((v[920:] - y[920:]) ** 2) for k, v in first.items()}
    assert losses["gte"] < 0.02 * losses["linear"]
    assert losses["tensor"] < 0.02 * losses["linear"]
    assert losses["boost_gte"] < losses["boost"]


def test_empty_blocks_and_no_scoring_rows():
    base, geom, tensor, y = _panel()
    empty = geom.iloc[:, :0]
    result = predict(base, empty, empty, y, 410, 410, 600, 1)
    np.testing.assert_array_equal(result["gte"], result["linear"])
    tensor.iloc[410:] = np.nan
    result = predict(base, geom, tensor, y, 410, 410, 600, 1)
    assert all(np.isnan(v).all() for v in result.values())
    y[:] = np.nan
    with pytest.raises(ValueError, match="mature"):
        predict(base, geom, tensor, y, 410, 410, 600, 1)


def test_nullable_features_and_series_target_alignment():
    base, geom, tensor, y = _panel()
    geom = geom.astype("Float64")
    geom.iloc[310] = pd.NA
    labels = pd.Series(y, dtype="Float64")
    labels.iloc[10] = pd.NA
    labels.iloc[295:] = pd.NA
    tail = (300, 310, 500, 5)
    rank = rank_report(base, geom, tensor, labels, *tail)
    assert rank["n_train"] == 294
    assert rank["n_test"] == 189
    with pytest.raises(ValueError, match="Target index"):
        predict(base, geom, tensor, labels.iloc[::-1], *tail)


def test_clocks_bounds_and_shapes():
    base, geom, tensor, y = _panel()
    times = pd.date_range("2026-01-01", periods=len(base), freq="s", tz="UTC")
    for f in (base, geom, tensor):
        f.index = times
    tail = (300, 310, 500, 5)
    assert rank_report(base, geom, tensor, y, *tail)["n_train"] == 295
    for bounds in [(300, 299, 500, 5), (300, 310, 700, 5), (300, 310, 500, 0)]:
        with pytest.raises(ValueError, match="bounds"):
            predict(base, geom, tensor, y, *bounds)
    with pytest.raises(ValueError, match="target"):
        predict(base, geom, tensor, y[:, None], *tail)
    with pytest.raises(ValueError, match="indexes"):
        predict(base, geom.iloc[::-1], tensor, y, *tail)
    with pytest.raises(ValueError, match="imbalances"):
        predict(base.drop(columns="imb0"), geom, tensor, y, *tail)
    for f in (base, geom, tensor):
        f.index = times + pd.to_timedelta(np.arange(len(times)), unit="s")
    with pytest.raises(ValueError, match="calendar"):
        predict(base, geom, tensor, y, *tail)
    with pytest.raises(ValueError, match="finite"):
        innovations(base[:10], geom[:10], base[10:], geom[11:])


@pytest.mark.parametrize("augmentation", ["full", "empty", "redundant"])
def test_frozen_parity_and_no_fitting_in_forecast(augmentation, monkeypatch):
    base, geom, tensor, y = _panel()
    split, h = 440, 5
    if augmentation == "empty":
        geom, tensor = geom.iloc[:, :0], tensor.iloc[:, :0]
    elif augmentation == "redundant":
        geom = pd.DataFrame({"g": 2 * base.r0_0 + 1})
        tensor = pd.DataFrame({"t": geom.g - base.r1_2})
    else:
        geom["second"] = np.cos(base.r0_0)
        tensor["third"] = np.sin(base.r0_0) + base.r0_1
        tensor["fourth"] = base.r0_1 * base.r1_2
        tensor.iloc[split + 5] = np.nan
    frames = base, geom, tensor
    base.iloc[split + 7, 0] = np.nan
    y[split:] = np.nan
    expected = predict(*frames, y, split, split, len(base), h)
    dev = [f.iloc[:split].copy() for f in frames]
    final = [f.iloc[split:].reset_index(drop=True) for f in frames]
    frozen = freeze(*dev, y[:split], h)
    digest = frozen.fingerprint()
    assert re.fullmatch("[0-9a-f]{64}", digest)
    # None of these inputs may remain connected to the frozen parameters.
    for f in dev:
        f.iloc[:, :] = np.nan
    y[:] = np.nan

    def fitting_is_forbidden(*args, **kwargs):
        pytest.fail("Estimator or preprocessing fit on the final segment")

    for cls in (StandardScaler, Ridge, HistGradientBoostingRegressor):
        monkeypatch.setattr(cls, "fit", fitting_is_forbidden)
    monkeypatch.setattr(np.linalg, "lstsq", fitting_is_forbidden)
    monkeypatch.setattr(np.linalg, "svd", fitting_is_forbidden)
    actual = frozen.forecast(*final)
    for name in MODELS:
        np.testing.assert_array_equal(actual[name], expected[name][split:])
    empty = frozen.forecast(*(f.iloc[:0] for f in final))
    assert all(v.shape == (0,) for v in empty.values())
    assert frozen.fingerprint() == digest


def test_frozen_fingerprint_respects_purge_and_fit():
    base, geom, tensor, y = _panel()
    frames = base, geom, tensor
    h = 30
    original = freeze(*frames, y, h).fingerprint()
    y[-h:] = 1e6
    for f in frames:
        f.iloc[-h:] = np.nan
    assert original == freeze(*frames, y, h).fingerprint()
    y[-h - 1] += 1
    assert original != freeze(*frames, y, h).fingerprint()


def test_frozen_rejects_wrong_schema_and_bad_clock():
    base, geom, tensor, y = _panel()
    geom["copy"] = geom.g
    tensor["copy"] = tensor.t
    model = freeze(base, geom, tensor, y, 1)
    for i in range(3):
        frames = [base, geom, tensor]
        frames[i] = frames[i].iloc[:, ::-1]
        with pytest.raises(ValueError, match="schema"):
            model.forecast(*frames)
    with pytest.raises(ValueError, match="schema"):
        model.forecast(base, geom, tensor.iloc[:, :1])
    with pytest.raises(ValueError, match="calendar"):
        model.forecast(base.iloc[5:], geom.iloc[5:], tensor.iloc[5:])
    with pytest.raises(ValueError, match="target"):
        freeze(base, geom, tensor, y[:-1], 1)
    repeated = geom.rename(columns={"copy": "g"})
    with pytest.raises(ValueError, match="unique"):
        freeze(base, repeated, tensor, y, 1)
    assert (
        rank_report(base, repeated, tensor, y, 440, 450, 600, 1)["geometry_given_base"]
        == 1
    )


def test_near_copy_retained_without_inverse_scale_amplification():
    rng = np.random.default_rng(80)
    x = rng.normal(size=(300, 1))
    z = x + 1e-5 * rng.normal(size=x.shape)
    tr, shift = innovations(x, z, x[:2], x[:2] + 0.001)
    assert tr.shape == (300, 1)
    assert 1e-6 < tr.std() < 2e-5
    assert abs(shift).max() < 0.002
    weak = Ridge(alpha=10).fit(tr, tr[:, 0] / tr.std())
    assert abs(weak.predict(shift)).max() < 1e-5
