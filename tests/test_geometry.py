import numpy as np
import pandas as pd
import pytest

from gte_ade.geometry import features, quote, tensor, transfer


def test_information_and_horizons():
    x = np.array([0, 0, 1, 1, 0, 0, 1, 1, 0])
    assert transfer(x, np.r_[1, x[:-1]]) == pytest.approx(1)
    prices = np.exp(np.arange(13))[None, None, :]
    a = tensor(prices)
    assert a.shape == (1, 1, 13, 3)
    np.testing.assert_allclose(a[0, 0, 12], [1, 4, 12])
    assert np.isnan(a[0, 0, :12, 2]).all()


def test_triangle_and_rotation():
    x = [1.0, 1.0, 0.0]
    c, p, q = quote(x, [2.0, 1.0, 1.0])
    assert c == 0 and p == 0.5 and 0 < q < p
    with pytest.raises(ValueError):
        quote(x, [3.0, 1.0, 1.0])
    for a, b, c in [(1.0, 1.0, 1.0), (0.4, 0.5, 0.6), (0.2, 0.2, 0.0)]:
        _, i, _ = quote(x, [a, b, c])
        _, j, _ = quote(x, [b, a, c])
        assert np.log(1 / i - 1) + np.log(1 / j - 1) == pytest.approx(8 * c)


def test_no_future_or_gap_repair():
    rng = np.random.default_rng(183)
    df = pd.DataFrame(
        index=pd.date_range("2024-01-01", periods=320, freq="h", tz="UTC")
    )
    for venue in ("coinbase", "bitstamp", "kraken"):
        df[venue] = 100 * np.exp(rng.normal(0, 0.001, len(df)).cumsum())
        df[venue + "_volume"] = rng.uniform(1, 50, len(df))
    df.loc[df.index[100], ["coinbase", "coinbase_volume"]] = np.nan
    original = features(df)
    df.iloc[200:] *= 1.1
    pd.testing.assert_frame_equal(features(df).iloc[:200], original.iloc[:200])
    t = df.index.get_loc(df.coinbase[df.coinbase.isna()].index[0])
    assert original.iloc[t : t + 60].isna().all().all()
    assert original.iloc[t + 60].notna().all()
    assert original.cost.dropna().ge(0).all()
    assert (
        original.cost.dropna() <= original[["d02", "d12"]].min(axis=1).dropna() + 1e-12
    ).all()
