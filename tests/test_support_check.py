from math import log

import numpy as np
import pytest

from experiments import support_check as analysis
from experiments import v2_synthetic as controls


def test_zero_cells_in_projection_change_observed_directions():
    rows = [analysis.off_support(n) for n in (1, 2, 100, 10**6)]
    results = [row["direction_at_positive_corner"] for row in rows]
    assert results == sorted(results)
    assert results[-1] == pytest.approx(log(9) / 3, abs=2e-7)
    assert all(row["maximum_on_restricted_table"] < 1e-12 for row in rows)
    with pytest.raises(ValueError):
        analysis.off_support(0)


def test_omissions_cannot_change_the_base_forecast_or_the_counts():
    path = controls.simulate("xor", 1729, train=210, test=120)
    design = analysis.training(path)
    assert np.isfinite(design[2]).sum() == 210
    for start, n in ((300, 161), (0, 210)):
        a, na = analysis.forecasts(path, design, start, False)
        b, nb = analysis.forecasts(path, design, start, True)
        assert na == nb == n
        assert len(a["linear"]) == 120
        for name in ["linear", "tensor"]:
            np.testing.assert_allclose(a[name], b[name], atol=1e-12, rtol=0)
    assert np.isfinite(design[2]).sum() == 210
