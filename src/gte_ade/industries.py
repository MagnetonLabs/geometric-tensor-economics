"""Cross-industry study, fixed in experiments/industries-protocol.md.

Observation-level returns, signals and portfolio paths stay in memory.
All returns are simple fractions unless an output key specifies basis points.
"""

import numpy as np
import pandas as pd
from scipy.special import expit
from scipy.stats import rankdata
from sklearn.linear_model import LinearRegression, Ridge
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from .industries_data import INDUSTRIES

WINDOW = 126
CONTROLS = ["relative", "sum5", "sum20", "gap", "a", "b", "c", "independent"]
MODELS = ["zero", "reversal", "direct", "control", "gte"]
FEES = (0, 10, 25)
BLOCK, DRAWS, SEED = 20, 5000, 1729
N = len(INDUSTRIES)


def _relative(raw):
    return raw - raw.mean(axis=1, keepdims=True)


def build_features(panel: pd.DataFrame) -> pd.DataFrame:
    """Return one row per decision and industry in the input's column order."""
    dates = panel.index
    if (
        not isinstance(dates, pd.DatetimeIndex)
        or dates.tz is not None
        or not dates.normalize().equals(dates)
        or not dates.is_unique
        or not dates.is_monotonic_increasing
        or len(panel) <= WINDOW
        or panel.columns.tolist() != INDUSTRIES
    ):
        raise ValueError("Expected twelve ordered industries and unique session dates")
    raw = panel.to_numpy(dtype=float)
    if not np.isfinite(raw).all() or (raw < -1).any():
        raise ValueError("Expected a complete panel of simple returns")
    relative = _relative(raw)
    values = np.empty((len(dates) - WINDOW, N, len(CONTROLS) + 1))
    sources = np.empty((len(values), N, 2), dtype=int)
    target = np.arange(N)[:, None]
    for i, t in enumerate(range(WINDOW, len(dates))):
        history = raw[t - WINDOW : t]
        centered = history - history.mean(axis=0)
        norm = np.linalg.norm(centered, axis=0)
        if (norm == 0).any():
            raise ValueError("Undefined correlation for a constant industry")
        unit = centered / norm
        corr = np.clip(unit.T @ unit, -1, 1)
        np.fill_diagonal(corr, -np.inf)
        source = np.argsort(-corr, axis=1, kind="stable")[:, :2]
        sources[i] = source
        distances = np.sqrt((1 - corr[target, source]) / 2)
        b, c = distances.T
        a = np.sqrt((1 - corr[source[:, 0], source[:, 1]]) / 2)

        # Two separate regressions with intercept on the identical lagged dates.
        lag = relative[t - WINDOW : t]
        means = lag.mean(axis=0)
        dx = lag - means
        gram = dx.T @ dx
        variance = gram.diagonal()[source]
        if (variance == 0).any():
            raise ValueError("A selected source has constant relative returns")
        slopes = gram[target, source] / variance
        reference = means + (slopes * (relative[t, source] - means[source])).mean(
            axis=1
        )
        gap = reference - relative[t]
        values[i] = np.column_stack(
            [
                relative[t],
                relative[t - 4 : t + 1].sum(axis=0),
                relative[t - 19 : t + 1].sum(axis=0),
                gap,
                a,
                b,
                c,
                gap * expit(-4 * (b + c)),
                gap * expit(-4 * (b + c - a)),
            ]
        )

    index = pd.MultiIndex.from_product(
        [dates[WINDOW:], INDUSTRIES], names=["decision", "industry"]
    )
    names = [*CONTROLS, "shared"]
    features = pd.DataFrame(values.reshape(-1, len(names)), index=index, columns=names)
    features[["source1", "source2"]] = np.array(INDUSTRIES)[sources.reshape(-1, 2)]
    return features


def _fit(train, test, y):
    """The last column is the shared signal. All transforms use training rows."""
    scale = StandardScaler()
    x, z = scale.fit_transform(train[:, :-1]), scale.transform(test[:, :-1])
    control = Ridge(alpha=10).fit(x, y).predict(z)
    projection = LinearRegression().fit(x, train[:, -1])
    residual = train[:, -1] - projection.predict(x)
    if residual.std() < 1e-10:
        return control, control
    extra = StandardScaler()
    rest = test[:, -1] - projection.predict(z)
    extended = np.column_stack([x, extra.fit_transform(residual[:, None])])
    held_out = np.column_stack([z, extra.transform(rest[:, None])])
    return control, Ridge(alpha=10).fit(extended, y).predict(held_out)


def forecast(panel: pd.DataFrame):
    """Annual expanding pooled regressions. Both later closes must be in the panel."""
    features = build_features(panel)
    calendar = panel.index
    decision, entry, exit_ = (
        calendar[WINDOW:-2],
        calendar[WINDOW + 1 : -1],
        calendar[WINDOW + 2 :],
    )
    dates = decision.year
    if (
        (calendar.year < 2000).any()
        or (calendar.year > 2025).any()
        or not (dates >= 2010).any()
    ):
        raise ValueError(
            "Expected 2000–2025 dates with decisions starting in 2010 or later"
        )
    k = len(CONTROLS) + 1
    x = features[[*CONTROLS, "shared"]].to_numpy()[: -2 * N].reshape(-1, N, k)
    raw = panel.to_numpy(dtype=float)[WINDOW + 2 :]
    y = _relative(raw)
    output, folds = [], []
    with threadpool_limits(limits=1, user_api="blas"):
        for year in np.unique(dates[dates >= 2010]):
            train, test = exit_.year < year, dates == year
            if not train.any():
                raise ValueError("No eligible training sessions for the annual fit")
            control, gte = _fit(
                x[train].reshape(-1, k), x[test].reshape(-1, k), y[train].ravel()
            )
            index = pd.MultiIndex.from_product(
                [decision[test], INDUSTRIES], names=["decision", "industry"]
            )
            output.append(
                pd.DataFrame(
                    dict(
                        entry=entry[test].repeat(N),
                        exit=exit_[test].repeat(N),
                        raw=raw[test].ravel(),
                        y=y[test].ravel(),
                        zero=0.0,
                        reversal=-x[test, :, 0].ravel(),
                        direct=x[test, :, -1].ravel(),
                        control=control,
                        gte=gte,
                    ),
                    index=index,
                )
            )
            folds.append(
                dict(
                    year=int(year),
                    training_sessions=int(train.sum()),
                    last_training_decision=str(decision[train][-1].date()),
                    last_training_exit=str(exit_[train][-1].date()),
                    first_decision=str(decision[test][0].date()),
                    last_decision=str(decision[test][-1].date()),
                    last_exit=str(exit_[test][-1].date()),
                    decisions=int(test.sum()),
                )
            )
    return pd.concat(output), folds


def _portfolio(scores, raw):
    """Stable descending rank. Charge both legs using the unadjusted exit returns."""
    order = np.argsort(-scores, axis=1, kind="stable")
    rows = np.arange(len(scores))[:, None]
    weights = np.zeros_like(scores, dtype=float)
    weights[rows, order[:, :3]] = 1 / 6
    weights[rows, order[:, -3:]] = -1 / 6
    weights[np.ptp(scores, axis=1) == 0] = 0
    gross = (weights * raw).sum(axis=1)
    turnover = (np.abs(weights) * (2 + raw)).sum(axis=1)
    return gross, turnover


def _ranks(scores):
    ranks = rankdata(scores, axis=1, method="average")
    return ranks - ranks.mean(axis=1, keepdims=True)


def _score(scores, raw, y):
    x_rank, y_rank = _ranks(scores), _ranks(y)
    norms = np.linalg.norm(x_rank, axis=1) * np.linalg.norm(y_rank, axis=1)
    valid = norms > 0
    rho = (x_rank * y_rank).sum(axis=1)[valid] / norms[valid]
    gross, turnover = _portfolio(scores, raw)
    fees = {str(f): float((gross - turnover * (f / 10_000)).sum()) for f in FEES}
    cost = turnover * 0.001
    net = gross - cost
    result = dict(
        mse_bp2=float(np.mean(((scores - y) * 10_000) ** 2)),
        rank_correlation=float(rho.mean()) if len(rho) else None,
        rank_days=len(rho),
        active_days=int(np.count_nonzero(turnover)),
        turnover=float(turnover.sum()),
        gross=float(gross.sum()),
        cost=float(cost.sum()),
        net=fees["10"],
        net_by_fee_bp=fees,
        daily_net_bp=float(net.mean() * 10_000),
    )
    return result, net


def _intervals(gte, control):
    """Paired percentile intervals for the daily mean in basis points."""
    values = np.column_stack([gte, gte - control]) * 10_000
    n = len(values)
    rng = np.random.default_rng(SEED)
    draws = np.empty((DRAWS, 2))
    # Batches limit peak memory. The two contrasts use identical block starts.
    for i in range(0, DRAWS, 100):
        size = min(100, DRAWS - i)
        starts = rng.integers(0, n, size=(size, (n + BLOCK - 1) // BLOCK))
        indices = ((starts[:, :, None] + np.arange(BLOCK)) % n).reshape(size, -1)[:, :n]
        draws[i : i + size] = values[indices].mean(axis=1)
    lo, hi = np.quantile(draws, [0.025, 0.975], axis=0)
    return {
        name: dict(
            mean=float(values[:, j].mean()), lower=float(lo[j]), upper=float(hi[j])
        )
        for j, name in enumerate(("gte", "gte_minus_control"))
    }


def evaluate(panel: pd.DataFrame) -> dict:
    """Report aggregate performance per unit of fixed starting notional."""
    predictions, folds = forecast(panel)
    raw = predictions.raw.to_numpy().reshape(-1, N)
    y = predictions.y.to_numpy().reshape(-1, N)
    results, daily = {}, {}
    for name in MODELS:
        scores = predictions[name].to_numpy().reshape(-1, N)
        results[name], daily[name] = _score(scores, raw, y)
    intervals = _intervals(daily["gte"], daily["control"])
    criteria = dict(
        positive_gte_lower=intervals["gte"]["lower"] > 0,
        positive_incremental_lower=intervals["gte_minus_control"]["lower"] > 0,
        positive_at_25_bp=results["gte"]["net_by_fee_bp"]["25"] > 0,
    )
    return dict(
        panel=dict(
            start=str(panel.index[0].date()),
            end=str(panel.index[-1].date()),
            sessions=len(panel),
            industries=N,
            decision_sessions=len(raw),
            industry_forecasts_per_model=len(predictions),
        ),
        folds=folds,
        models=results,
        accounting="Fixed notional arithmetic sums, 10 bp on both legs, no compounding",
        bootstrap=dict(
            block_sessions=BLOCK,
            draws=DRAWS,
            seed=SEED,
            level=0.95,
            daily_net_bp=intervals,
        ),
        gate={"pass": all(criteria.values()), "criteria": criteria},
    )
