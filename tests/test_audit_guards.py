"""Malformed inputs must not impersonate information, distances or zero drift."""

import numpy as np
import pandas as pd
import pytest

from gte_ade import history
from gte_ade.backtest import _calendar
from gte_ade.geometry import graph, quote, transfer


def test_missing_data_never_gives_a_free_copy():
    for x in (np.nan, np.inf, -np.inf):
        for i in range(3):
            row = np.ones(3)
            row[i] = x
            with pytest.raises(ValueError):
                quote([1, 2, 3], row)
            with pytest.raises(ValueError):
                quote(row, [1, 1, 1])
        with pytest.raises(ValueError):
            quote([1, 2, 3], [1, 1, 1], lam=x)
    with pytest.raises(ValueError):
        graph(np.full((3, 48, 3), np.nan))
    with pytest.raises(ValueError):
        graph(np.zeros((3, 3, 48)))


@pytest.mark.parametrize(
    "a,b",
    [
        ([0], [1]),
        ([0, 1], [0]),
        ([0.1, 0.2], [0, 1]),
        ([0, np.nan], [0, 1]),
        ([0, 1], [2, 1]),
    ],
)
def test_undefined_transfer_is_not_zero(a, b):
    with pytest.raises(ValueError):
        transfer(a, b)


def test_off_grid_hours_fail_before_estimation_or_network(tmp_path, monkeypatch):
    monkeypatch.setattr(
        history.httpx, "get", lambda *a, **kwargs: pytest.fail("network")
    )
    with pytest.raises(ValueError):
        _calendar(pd.date_range("2025-02-01 00:30", periods=12, freq="h", tz="UTC"))
    with pytest.raises(ValueError):
        history.fetch(tmp_path, start="2025-02-01", end="2025-02-02 00:30")
