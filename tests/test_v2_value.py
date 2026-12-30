import numpy as np
import pytest
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler
from test_v2_panel import ticks

from gte_ade.v2.panel import from_frames
from gte_ade.v2.value import (
    SIMPLE,
    attribution,
    contrasts,
    fit_views,
    training_inputs,
    views,
)


def fixture():
    p = from_frames(ticks(n=180))
    x = p.base.copy()
    rng = np.random.default_rng(80)
    mask = x.notna().all(axis=1)
    for c in x:
        if c.startswith(("context", "symbol")):
            x.loc[mask, c] = rng.integers(
                0, 6 if c.startswith("context") else 3, mask.sum()
            )
        else:
            x.loc[mask, c] = rng.normal(size=mask.sum())
    changes = rng.normal(size=(125, 3))
    y = rng.normal(size=130)
    y[25] = np.nan
    return x, p.distances, changes, y


def test_nested_information_groups_and_no_cross_venue_reconstruction():
    x, w, _, _ = fixture()
    mapping = views(x)
    assert tuple(mapping) == SIMPLE
    assert (
        set(mapping["A"])
        < set(mapping["prices_depth"])
        < set(mapping["prices_depth_quotes"])
        < set(mapping["C"])
    )
    for key in ("without_depth", "without_quotes", "without_trades"):
        assert "symbol0" not in mapping[key] and "pressure0" not in mapping[key]
    for key in ("without_depth", "without_coinbase", "A"):
        assert "imb0" not in mapping[key] and "context0" not in mapping[key]
        assert "price_context0" in mapping[key]
    assert "buy_qty2" in mapping["without_kraken"]
    assert "buy_qty2" not in mapping["without_bitstamp"]
    for key in ("without_quotes", "prices_depth"):
        assert "ofi0" not in mapping[key] and "age0" not in mapping[key]
    assert not set(w).intersection(mapping["C"])
    with pytest.raises(ValueError):
        views(x.assign(label=1))


def test_price_cells_invariant_under_permuting_all_rich_inputs():
    x, w, changes, y = fixture()

    def forecast(x):
        training, enc = training_inputs(x[:130], w[:130], 5, changes, warmup=20)
        assert training.base[:20].isna().all(axis=None)
        estimator = fit_views(training, y, 5)
        assert estimator.n == 104
        future = enc.apply(
            x[130:].reset_index(drop=True), w[130:].reset_index(drop=True)
        )
        assert not any(k.startswith("w") for k in future.grouped()["D"][0])
        digest = estimator.fingerprint()
        pred = estimator.forecast(future)
        assert estimator.fingerprint() == digest
        assert all(np.isfinite(v).all() for v in pred.values())
        return pred

    p = forecast(x)
    groups = views(x)
    for k in ("A", "C"):
        raw = groups[k].iloc[20:125].to_numpy()
        keep = np.isfinite(y[20:125])
        scaler = StandardScaler().fit(raw[keep])
        ridge = Ridge(alpha=10, solver="cholesky").fit(
            scaler.transform(raw[keep]), y[20:125][keep]
        )
        np.testing.assert_allclose(
            p[k],
            ridge.predict(scaler.transform(groups[k].iloc[130:].to_numpy())),
            atol=1e-9,
        )
    micro = x.columns.difference(groups["A"].columns)
    x.loc[6:, micro] = x.loc[6:, micro].to_numpy()[::-1]
    y[-5:] = np.inf  # Purged labels are irrelevant.
    q = forecast(x)
    for k in ("A", "B"):
        np.testing.assert_allclose(p[k], q[k])
    for k in ("C", "D"):
        assert not np.allclose(p[k], q[k])


def test_missing_is_matched_and_one_mask_only():
    x, w, changes, y = fixture()
    t, encoder = training_inputs(x[:130], w[:130], 5, changes, warmup=20)
    x.iloc[140] = np.nan
    w.iloc[140] = np.nan
    tx = encoder.apply(x[130:].reset_index(drop=True), w[130:].reset_index(drop=True))
    fit = fit_views(t, y, 5)
    assert all(
        np.flatnonzero(np.isnan(p)).tolist() == [10] for p in fit.forecast(tx).values()
    )
    tx.p_tensor.iloc[13] = np.nan
    with pytest.raises(ValueError, match="eligibility"):
        fit.forecast(tx)


def test_factorial_loss_identities_event_by_event():
    x = dict(zip("ABCD", np.random.default_rng(194).normal(size=(4, 40)), strict=True))
    d = contrasts(x)
    r = attribution(x)
    np.testing.assert_allclose(d["interaction"], d["data_advanced"] - d["data_simple"])
    np.testing.assert_allclose(
        r["total"], r["average_data"] + r["average_representation"]
    )
