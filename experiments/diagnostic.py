"""Post-hoc ridge duplication and shared adjustment diagnostics."""

import json

import numpy as np
from pilot import OUT, load_panel, paired

from gte_ade.backtest import score, walk
from gte_ade.geometry import features

frame = load_panel()
f = features(frame)
pred, outcome = walk(frame, f)
comparison = {}
for column in ("pair", "gap"):
    control, _ = walk(frame, f.assign(shared=f[column]))
    np.testing.assert_allclose(control.pair, pred.pair, equal_nan=True)
    delta = 1e8 * ((control.shared - outcome) ** 2 - (pred.pair - outcome) ** 2)
    comparison[column] = {
        "delta_bp2": delta.mean(),
        "interval": paired(delta),
        "net": score(control[["shared"]], outcome)[0].loc["shared", "net"],
    }
# The model implies zero conditional residual times gap. Report the ratio
# of sample cross-moments for a dimensionless lack-of-fit check.
log_y = np.log1p(outcome)
x = f.loc[pred.index]
valid = np.isfinite(x[["gap", "shared", "pair"]]).all(axis=1) & np.isfinite(log_y)
x, log_y = x.loc[valid], log_y.loc[valid]
if not (x.gap**2).sum() > 0:
    raise ValueError("No eligible nonzero gaps")
comparison["gap_slope"] = (log_y * x.gap).sum() / (x.gap**2).sum()
comparison["implied_slope"] = (x.shared * x.gap).sum() / (x.gap**2).sum()
comparison["raw_log_delta_bp2"] = (
    1e8 * ((log_y - x.shared) ** 2 - (log_y - x.pair) ** 2).mean()
)
print(comparison)
(OUT / "posthoc.json").write_text(
    json.dumps(comparison, indent=2, allow_nan=False) + "\n"
)
