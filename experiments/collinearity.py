"""How much training variance in the old shared signal survives its controls?"""

import hashlib
import json

import numpy as np
import pandas as pd
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from experiments.industries import DIGEST
from experiments.validation import ROOT, training_panel
from gte_ade import discovery, industries
from gte_ade.industries_data import DEFAULT_ZIP, load


def residual_summary(values):
    if (
        values.ndim != 2
        or len(values) < 2
        or values.shape[1] < 2
        or not np.isfinite(values).all()
    ):
        raise ValueError("Expected finite controls and shared signal")
    y = values[:, -1]
    x = StandardScaler().fit_transform(values[:, :-1])
    design = np.column_stack([np.ones(len(x)), x])
    weights, _, rank, _ = np.linalg.lstsq(design, y, rcond=None)
    r = y - design @ weights
    return dict(
        n=len(y),
        affine_rank=int(rank),
        raw_sd=float(y.std()),
        residual_sd=float(r.std()),
        fraction=float(np.var(r) / np.var(y)) if np.var(y) > 0 else None,
    )


def run():
    path = ROOT / DEFAULT_ZIP
    if hashlib.sha256(path.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("Unexpected industry archive")
    prices = training_panel()
    features = discovery.build_features(prices)
    x, y, _, valid = discovery._samples(features, prices.coinbase, 6)
    result = {"hourly": {}, "industries": {}}
    with threadpool_limits(limits=1):
        for month in pd.date_range("2026-01-01", "2026-11-01", freq="MS", tz="UTC"):
            sample = valid & np.isfinite(y) & (x.index + pd.Timedelta(hours=7) < month)
            result["hourly"][str(month.date())] = residual_summary(
                x.loc[sample].to_numpy()
            )
        industry = load(path).loc["2000":"2025"]
        matrix = industries.build_features(industry)[[*industries.CONTROLS, "shared"]]
        exit_dates = industry.index[industries.WINDOW + 2 :].repeat(industries.N)
        scores = matrix.iloc[: -2 * industries.N].to_numpy()
        for year in range(2010, 2026):
            result["industries"][str(year)] = residual_summary(
                scores[exit_dates.year < year]
            )
    (ROOT / "benchmarks/audit/residuals.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n"
    )
    for label, items in result.items():
        ratios = [r["fraction"] for r in items.values()]
        print(label, len(items), min(ratios), max(ratios))


if __name__ == "__main__":
    run()
