"""A known, deterministic second-by-second panel constructed without any market files."""

import numpy as np
import pandas as pd
from test_v2_panel import ticks

from gte_ade.v2.panel import Panel, from_frames


def example(n=5400, seed=87):
    rng = np.random.default_rng(seed)
    source = from_frames(ticks(n=20))
    raw = pd.DataFrame(
        rng.normal(size=(n, len(source.base.columns))), columns=source.base.columns
    )
    w = pd.DataFrame(rng.random(size=(n, 6)), columns=source.distances.columns)
    source_symbol = rng.choice([-1, 0, 1], p=[0.15, 0.70, 0.15], size=(n, 3))
    shock = np.r_[np.zeros(1), source_symbol[:-1, 1] * 0.4] + rng.normal(size=n) * 0.3
    levels = 110000 + np.cumsum(shock)[:, None] + 0.1 * rng.normal(size=(n, 3))
    gap = np.arange(n) % 587 == 19
    gap[0] = True
    levels[gap] = np.nan
    for j in range(3):
        raw[f"variation{j}"] = rng.random(n)
        raw[f"spread{j}"] = rng.random(n)
        raw[f"symbol{j}"] = source_symbol[:, j] + 1.0
        raw[f"context{j}"] = rng.integers(0, 6, n).astype(float)
        raw[f"deviation{j}"] = levels[:, j] - np.median(levels, axis=1)
        for lag in range(5):
            raw[f"r{j}_{lag}"] = pd.Series(levels[:, j]).diff().shift(lag)
    raw.loc[raw.isna().any(axis=1)] = np.nan
    w.loc[raw.isna().any(axis=1)] = np.nan
    clock = pd.DataFrame(
        dict(
            mono_ns=np.arange(n) * 10**9,
            utc_ns=np.arange(n) * 10**9,
            segment=np.cumsum(gap),
            status=np.where(gap, "integrity_gap", "ok"),
        )
    )
    slots = {i: source.slots[0] for i in range(0, n, 10)}
    return Panel(raw, w, levels, clock, {}, slots, {"scheduled": n})
