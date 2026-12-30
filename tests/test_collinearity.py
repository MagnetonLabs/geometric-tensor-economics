import numpy as np
import pytest

from experiments.collinearity import residual_summary


def test_variance_left_after_projection():
    t = np.arange(-8, 9, dtype=float)
    assert residual_summary(np.column_stack([t, 2 + t]))["fraction"] < 1e-25
    assert residual_summary(np.column_stack([t, t**2]))["fraction"] == pytest.approx(1)
    assert residual_summary(np.column_stack([t, 0 * t]))["fraction"] is None
    with pytest.raises(ValueError):
        residual_summary(np.column_stack([t, t * np.nan]))
