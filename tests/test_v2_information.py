"""Algebra, timing and conditioning checks independent of real tapes."""

import numpy as np
import pandas as pd
import pytest

from gte_ade.v2.information import blocks, center, diagnostics, laws


def test_purged_training_counts_frozen_before_validation():
    x = np.zeros(12)
    law = laws(x, x, x, np.array([0, 1, 2, 2, 2, 2]), 8, 2)
    np.testing.assert_array_equal(law.visits, [0, 0, 0, 1, 2, 3, 4, 5, 6, 6, 6, 6])
    np.testing.assert_allclose(law.joint[3], [1.5 / 2.5, 0.5 / 2.5, 0.5 / 2.5])
    np.testing.assert_allclose(law.a[3], [2.5 / 5.5, 1.5 / 5.5, 1.5 / 5.5])
    np.testing.assert_allclose(law.prior[3], [5.5 / 14.5, 4.5 / 14.5, 4.5 / 14.5])
    assert np.all(law.directed()[0] >= -1e-14)
    for p in (law.a, law.b, law.joint, law.prior):
        np.testing.assert_allclose(p.sum(1), 1)
        np.testing.assert_array_equal(p[8], p[-1])
    np.testing.assert_allclose(law.interaction[:3], 0, atol=1e-14)


def test_no_lookahead_and_missing_means_missing():
    x = np.zeros(20)
    x[2] = np.nan
    y = np.zeros(10)
    y[4] = np.nan
    before = laws(x, x, x, y, 15, 5)
    y[8] = 2
    after = laws(x, x, x, y, 15, 5)
    np.testing.assert_array_equal(before.joint[:14], after.joint[:14])
    assert not np.array_equal(before.joint[14], after.joint[14])
    assert np.isnan(before.joint[2]).all() and before.visits[-1] == 8
    with pytest.raises(ValueError):
        laws(x, x, x, np.zeros(20), 15, 5)
    x[3] = 3
    with pytest.raises(ValueError):
        laws(x, x, x, y, 15, 5)


def test_centering_removes_any_lower_order_table_and_is_a_projection():
    r = np.random.default_rng(175)
    z = r.normal(size=(4, 3, 3, 3))
    t = center(z)
    for axis in (1, 2, 3):
        np.testing.assert_allclose(t.sum(axis=axis), 0, atol=1e-14)
        lower = z.sum(axis=axis, keepdims=True)
        np.testing.assert_allclose(center(z + lower), t, atol=1e-14)
    np.testing.assert_allclose(center(t), t, atol=1e-14)
    assert abs(np.vdot(t, z - t)) < 1e-12
    np.testing.assert_allclose(
        center(z.transpose(0, 2, 1, 3)), t.transpose(0, 2, 1, 3), atol=1e-14
    )


def test_interaction_is_log_probability_contrast_and_swaps_sources():
    x = np.zeros(80)
    a = np.arange(len(x)) % 3
    b = np.arange(len(x)) // 3 % 3
    y = ((a + b) % 3)[:63]
    u = laws(x, a, b, y, 64, 1)
    v = laws(x, b, a, y, 64, 1)
    np.testing.assert_allclose(u.a, v.b)
    np.testing.assert_allclose(u.interaction, v.interaction, atol=1e-14)
    assert abs(u.interaction[-1]).max() > 1
    count = np.full((3, 3, 3), 0.5)
    np.add.at(count, (a[:63], b[:63], y), 1)
    contrast = center(np.log(count / count.sum(axis=-1, keepdims=True)))
    np.testing.assert_allclose(u.interaction[-1], contrast[a[-1], b[-1]], atol=1e-14)


def test_directional_gain_can_be_negative_despite_positive_kl():
    a = np.arange(90) % 3
    z = np.zeros_like(a)
    base = pd.DataFrame(
        {**{f"context{i}": z for i in range(3)}, **{f"symbol{i}": a for i in range(3)}}
    )
    changes = np.broadcast_to((a - 1.0)[:, None], (90, 3))
    w = pd.DataFrame({"distance": np.ones(90)})
    g, t, edges = blocks(base, w, changes[:60], 61, 1)
    assert g.shape == (90, 22) and t.shape == (90, 6)
    assert np.allclose(g.hellinger0, 0)
    result = diagnostics(edges, -changes, np.arange(90) > 60)
    assert result["1"]["0"]["avg_conditional_kl_nats"] > 0
    assert result["1"]["0"]["observed_gain_nats"] < 0
    with pytest.raises(ValueError):
        blocks(base, w.iloc[1:], changes[:60], 61, 1)


def test_frozen_laws_match_causal_terminal_state_on_separate_calendar():
    from gte_ade.v2.information import freeze_laws

    rng = np.random.default_rng(295)
    n = 270
    base = pd.DataFrame(
        {
            f"{name}{j}": rng.integers(0, k, n).astype(float)
            for j in range(3)
            for name, k in (("symbol", 3), ("context", 6))
        }
    )
    base.iloc[65:70, :] = np.nan
    base.iloc[226, :] = np.nan
    w = pd.DataFrame({"w": rng.normal(size=n)})
    changes = rng.normal(size=(195, 3))
    changes[8:10] = np.nan
    g, t, _ = blocks(base, w, changes, 200, 5)
    fit = freeze_laws(base[:200], changes, 5)
    foo = fit.fingerprint()
    assert fit.occupancy()["0"]["observations"] == 188
    z, u, _ = fit.apply(
        base[200:].reset_index(drop=True), w[200:].reset_index(drop=True)
    )
    assert fit.fingerprint() == foo
    np.testing.assert_allclose(g.iloc[200:], z)
    np.testing.assert_allclose(t.iloc[200:], u)
    with pytest.raises(ValueError):
        fit.counts[0] = 0
    with pytest.raises(ValueError):
        freeze_laws(base, changes, 5)
