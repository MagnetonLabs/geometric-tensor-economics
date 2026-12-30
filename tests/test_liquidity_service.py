"""Exhaust every completion and missed set of small service schedules."""

import itertools
import math
from fractions import Fraction as Q

import numpy as np
import pytest

from experiments.liquidity_service import plan, service
from experiments.service_check import verify_grid, verify_plans


def check(r, values):
    assert r["lower"] <= min(values) < math.nextafter(r["lower"], math.inf)
    assert r["upper"] >= max(values) > math.nextafter(r["upper"], -math.inf)


@pytest.mark.parametrize(
    "v",
    [
        [(-8, 1), None, (2, 4), (4, 7), (-1, 0), (7, 8)],
        [(1, 1), (2, 3), (8, 8), None, (5, 7)],
        [None, (-1, 1), (0, 0), (2, 3), None, (-3, -1)],
        [None, (-4, -2), None],
    ],
)
def test_all_scenarios_by_enumeration(v):
    grid = [None if x is None else tuple(Q(y, 3) for y in x) for x in v]
    row = service(grid, window=2)
    verify_grid(row, grid, seconds=2)
    keep = [i for i, x in enumerate(v) if x is not None]
    n = len(keep)
    draws = list(itertools.product(*(grid[i] for i in keep)))

    def gains(late):
        return [
            sum((x for i, x in zip(keep, draw, strict=True) if i not in late), Q()) / n
            for draw in draws
        ]

    def possible(m):
        return [gains(mask) for mask in itertools.combinations(keep, m)]

    for scenario in row["scenarios"]:
        outcomes = possible(scenario["fallbacks"])
        check(scenario["arbitrary"], list(itertools.chain.from_iterable(outcomes)))
        check(
            scenario["uniform_expectation"],
            [sum(x) / len(x) for x in zip(*outcomes, strict=True)],
        )
    threshold = row["first_nonpositive_burst_s"]
    for key, func in [("some_completion", min), ("every_completion_same_set", max)]:
        result = next(
            length
            for length in range(len(v) + 1)
            if any(
                func(gains(range(i, i + length))) <= 0
                for i in range(len(v) + 1 - length)
            )
        )
        assert threshold[key] == result
    t = row["first_nonpositive"]
    assert t["some_completion"] == next(
        i for i in range(n + 1) if min(map(min, possible(i))) <= 0
    )
    assert t["every_completion_same_set"] == next(
        i for i in range(n + 1) if min(map(max, possible(i))) <= 0
    )
    check(row["burst"], [d for i in range(len(v) - 1) for d in gains((i, i + 1))])


def test_interruption_does_not_bridge_a_hole():
    row = service([(Q(3), Q(3)), None, (Q(3), Q(3)), (Q(-1), Q(-1))], window=2)
    assert row["burst"]["lower"] == pytest.approx(2 / 3)
    assert row["burst"]["fallbacks_min"] == 1
    assert row["burst"]["fallbacks_max"] == 2


@pytest.mark.parametrize(
    "grid,span",
    [([None], 1), ([(Q(1), Q(0))], 1), ([(1, 2)], 1), ([(Q(0), Q(1))], 2), ([None], 0)],
)
def test_invalid_bounds(grid, span):
    with pytest.raises(ValueError):
        service(grid, window=span)


def test_power_plan_keeps_missing_seconds():
    diff = np.tile([1.0, np.nan, -1.0], 1200)
    rows = plan(diff, 4.0)
    verify_plans(rows, diff, 4.0)
    assert len(rows) == 9
    assert all(
        x["n"] == 2400 and x["scheduled"] == 3600 and x["effect"] == 0.04 for x in rows
    )
    assert all(
        x["status"] == "ok" and x["required_seconds"] % x["block"] == 0 for x in rows
    )
    assert rows[0]["required_seconds"] < rows[2]["required_seconds"]
    with pytest.raises(ValueError):
        plan(diff, 0)
    rows[1]["required_seconds"] += 60
    with pytest.raises(ValueError, match="service check"):
        verify_plans(rows, diff, 4.0)


def test_duplicate_check_catches_changed_burst():
    grid = [(Q(2), Q(4)), (Q(1), Q(3)), None]
    report = service(grid, window=1)
    report["burst"]["upper"] *= 2
    with pytest.raises(ValueError, match="service check"):
        verify_grid(report, grid, seconds=1)
