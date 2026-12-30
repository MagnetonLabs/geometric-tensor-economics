import numpy as np
import pandas as pd
import pytest

from gte_ade.backtest import CONTROLS, score, walk
from gte_ade.execution import PaperLedger, size


def test_rebalance_drift_sitout_exit():
    idx = pd.date_range("2026-12-15", periods=3, freq="h", tz="UTC")
    p = pd.DataFrame({"model": [0.004, np.nan, -0.0005]}, index=idx)
    y = pd.Series([0.1, 0.2, -0.04], index=idx)
    m, curves = score(p, y)
    # Long .5 appreciates to .55. Sit out, then short .25, covering .24.
    assert curves.model.values == pytest.approx(
        [0.05 - 0.0005, 0.05 - 0.00105, 0.06 - 0.00154], abs=1e-12
    )
    assert m.loc["model", "turnover"] == pytest.approx(1.54)
    assert m.loc["model", "n"] == 2
    assert m.loc["model", "hit"] == 1
    for bps in (0, 5, 25, 50):
        assert score(p, y, bps)[0].loc["model", "net"] == pytest.approx(
            0.06 - 1.54 * bps / 10000
        )


def test_risk_and_ties():
    assert size(0.004) == 0.5
    ledger = PaperLedger()
    ledger.mark(0.5, 0.1)
    ledger.mark(0.5, 0)
    assert ledger.turnover == pytest.approx(0.55)
    for value in (0.51, np.nan, -np.inf):
        with pytest.raises(ValueError):
            ledger.mark(value, 0)
    idx = pd.date_range("2026-12-15", periods=3, freq="h", tz="UTC")
    p = pd.DataFrame({"model": [0.004, 0.004, 0.0]}, index=idx)
    m, _ = score(p, pd.Series([-0.1, 0.0, 0.04], index=idx), 0)
    assert m.loc["model", "ties"] == 2
    assert m.loc["model", "hit"] == 0.0
    assert m.loc["model", "drawdown"] == pytest.approx(0.05)


def test_label_availability_and_common_calendar():
    idx = pd.date_range("2026-12-01", periods=672, freq="h", tz="UTC")
    rng = np.random.default_rng(52)
    frame = pd.DataFrame({"kraken": 100 + rng.random(672)}, index=idx)
    cols = CONTROLS + ["shared", "pair", "full"]
    x = pd.DataFrame(rng.normal(size=(672, len(cols))), index=idx, columns=cols)
    x.iloc[:59] = np.nan
    x.iloc[380:440] = np.nan
    p, y = walk(frame, x)
    assert p.index.equals(idx[336:670])
    assert p.isna().all(axis=1).sum() == 60
    assert y.iloc[0] == frame.kraken.iloc[338] / frame.kraken.iloc[337] - 1
    frame.iloc[336:] *= 2
    x.iloc[384:] *= 3
    other, _ = walk(frame, x)
    pd.testing.assert_frame_equal(p.iloc[:48], other.iloc[:48], check_exact=True)
