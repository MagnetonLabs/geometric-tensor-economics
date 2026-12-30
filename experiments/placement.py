"""Post-hoc geometric sensitivity analysis. The original pilot is unchanged."""

import json

import numpy as np
import pandas as pd
from pilot import OUT, load_panel, paired

from gte_ade.backtest import score, walk
from gte_ade.geometry import features, graph, quote, tensor
from gte_ade.history import VENUES

frame = load_panel()
f = features(frame)
test, y = walk(frame, f)
x = f.copy()
prices = frame[VENUES].to_numpy()
r = tensor(prices.T[None])[0]
for t in np.flatnonzero(f.shared.notna()):
    _, d, _, _ = graph(r[:, t - 47 : t + 1])
    logs = np.log(prices[t])
    c, q, p = quote(logs, d)
    time = f.index[t]
    x.loc[time, ["d01", "d02", "d12", "shared", "pair", "cost"]] = [
        *d,
        q - logs[2],
        p - logs[2],
        c,
    ]
np.testing.assert_allclose(x.shared, f.full, equal_nan=True)
exact, _ = walk(frame, x)
sm, _ = score(exact[["shared", "pair"]], y)
base = f.loc[test.index]
raw = x.loc[test.index]
direct, _ = score(base[["pair"]], y)
loss = 1e8 * ((exact.shared - y) ** 2 - (exact.pair - y) ** 2)


def shape(data):
    # Ratio of minor to major singular values of centered coordinates.
    # Squared singular values are nonzero eigenvalues of the centered Gram.
    ratios = []
    j = np.eye(3) - np.ones((3, 3)) / 3
    for a, b, c in data[["d01", "d02", "d12"]].dropna().to_numpy():
        d = np.array([[0, a, b], [a, 0, c], [b, c, 0]])
        ev = np.linalg.eigvalsh(-0.5 * j @ (d * d) @ j)
        if ev[-1] > 1e-20:
            ratios.append(np.sqrt(max(0.0, ev[-2]) / ev[-1]))
    return {
        "noncollapsed": len(ratios),
        "mean_ratio": np.mean(ratios),
        "median_ratio": np.median(ratios),
    }


out = {
    "compressed": shape(base),
    "exact": shape(raw),
    "mean_transport": base.transport.mean(),
    "median_transport": base.transport.median(),
    "mean_exact_cost": raw.cost.mean(),
    "direct_pair": direct.loc["pair"].to_dict(),
    "loss_difference": loss.mean(),
    "interval": paired(loss),
    "shared_mse": sm.loc["shared", "mse"] * 1e8,
    "pair_mse": sm.loc["pair", "mse"] * 1e8,
    "shared_net": sm.loc["shared", "net"],
    "pair_net": sm.loc["pair", "net"],
    "zero_days": [
        str(k.date())
        for k, v in test.shared.groupby(
            (test.index + pd.Timedelta(hours=2)).normalize()
        )
        .count()
        .items()
        if v == 0
    ],
}
print(out)
(OUT / "placement.json").write_text(json.dumps(out, indent=2, allow_nan=False) + "\n")
