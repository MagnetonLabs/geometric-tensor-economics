from itertools import permutations

import numpy as np
import pytest
from scipy.spatial.distance import pdist, squareform

from gte_ade.network import allocate, clear, recover


def shares(d):
    output = np.full((len(d),) * 3, np.nan)
    for i, j, k in permutations(range(len(d)), 3):
        output[i, j, k] = 1 / (1 + np.exp((d[i, j] + d[i, k] - d[j, k]) / 2))
    return output


def test_recovery():
    d = squareform(pdist([[0, 0], [0, 1], [1, 1], [1, 0]]))
    a = shares(d)
    assert recover(a).coordinates.shape == (4, 2)
    np.testing.assert_allclose(squareform(pdist(recover(a).coordinates)), d, atol=1e-9)
    a[0, 1, 2] = 0.4
    assert recover(a).pair_error > 0.01 and recover(a).coordinates is None
    cycle = recover(shares(np.rint(d**2)))
    assert cycle.pair_error < 1e-9 and cycle.spectrum.min() == pytest.approx(-1)
    assert cycle.coordinates is None


def test_clearing():
    w = [[0.0, 1.0], [1.0, 0.0]]
    p = clear([1.0, 4.0], w, [0.5, 0.5])
    np.testing.assert_allclose(p, [2.0, 3.0])
    with pytest.raises(ValueError):
        clear([1, 2], w, [1.0, 1.0])


def test_allocations():
    w = allocate([2, -1, 4], [1, 1, 2])
    np.testing.assert_allclose(w, [0.2, -0.1, 0.2])
    assert abs(w).sum() <= 0.5
    assert not allocate([0, 0], [1, 1]).any()
    with pytest.raises(ValueError):
        allocate([1], [0])
