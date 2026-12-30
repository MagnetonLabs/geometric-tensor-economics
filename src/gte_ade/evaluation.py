"""Fixed, calendar-based paper test in experiments/validation-protocol.md.

Forecasts and P&L are fractions. Fees, margins and break-even costs are one-way
basis points. All selection uses validation alone. No orders leave this module.
"""

from math import fsum, isfinite, isnan, sqrt

import numpy as np
import pandas as pd

from .discovery import MODELS, _hours

START, SPLIT, END = pd.to_datetime(["2026-01-01", "2026-06-01", "2026-12-01"], utc=True)
ENTRY, EXIT = pd.Timedelta(hours=1), pd.Timedelta(hours=7)
FEES = (0, 5, 10, 25)
MARGINS = (0, 10, 30, 60)
FEE = 10
SIZE = 0.5


def paper_position(
    forecast: float, fee_bp: float = FEE, margin_bp: float | None = 0
) -> float:
    """Target fraction of initial capital. NaN or a cash-only rule abstains.

    The hurdle solves (1 + return) * (1 - fee) = 1 + fee.
    """
    if not 0 <= fee_bp < 10_000:
        raise ValueError(
            "One-way fees must be between 0 inclusive and 10000 bp exclusive"
        )
    if margin_bp is not None and (not isfinite(margin_bp) or margin_bp < 0):
        raise ValueError("Margins must be nonnegative and finite")
    if isnan(forecast) or margin_bp is None:
        return 0.0
    if not isfinite(forecast):
        raise ValueError("Expected a finite forecast or NaN")
    fee = fee_bp / 10_000
    return SIZE if forecast > 2 * fee / (1 - fee) + margin_bp / 10_000 else 0.0


def _panel(predictions, close):
    _hours(close.index)
    # The final 18:00 decision has its exit in December, outside this study.
    expected = pd.date_range(START, END, freq="6h", inclusive="left")[:-1]
    times = predictions.index
    if (
        not isinstance(times, pd.DatetimeIndex)
        or str(times.tz) != "UTC"
        or len(times) != len(expected)
        or not (times == expected).all()
    ):
        raise ValueError("Expected every six-hour UTC decision with an in-window exit")
    if close.index[0] > times[0] or close.index[-1] < times[-1] + EXIT:
        raise ValueError("Hourly marks must span all decisions and exits")
    marks = close.to_numpy(dtype=float, na_value=np.nan)
    if (marks <= 0).any() or np.isinf(marks).any():
        raise ValueError("Expected positive finite hourly marks or NaN")
    columns = ["y", *MODELS]
    if predictions.columns.has_duplicates or not set(columns) <= set(predictions):
        raise ValueError("Expected unique columns with all forecasts and labels")
    frame = predictions[columns].astype(float).copy()
    if np.isinf(frame.to_numpy()).any() or frame.zero.dropna().ne(0).any():
        raise ValueError("Expected finite forecasts or NaN and zero benchmark")
    if not frame.gte.isna().equals(frame.baseline.isna()):
        raise ValueError("GTE and baseline forecasts require identical coverage")
    for column, offset in (("entry", ENTRY), ("exit", EXIT)):
        frame[column] = close.reindex(times + offset).to_numpy(
            dtype=float, na_value=np.nan
        )
    realized = frame.exit / frame.entry - 1
    if not np.allclose(frame.y, realized, equal_nan=True, atol=1e-12, rtol=1e-10):
        raise ValueError("Labels must match close[t+7] / close[t+1] - 1, including NaN")
    frame["y"] = realized
    return frame


def _risk(pnl, daily):
    equity = np.r_[0.0, pnl.cumsum()]
    annual_mean = float(daily.mean()) * sqrt(365)
    sigma = float(daily.std(ddof=1)) if np.ptp(daily) else 0.0
    downside = float(np.sqrt(np.mean(np.minimum(daily, 0) ** 2)))
    return dict(
        drawdown=float((np.maximum.accumulate(equity) - equity).max()),
        sharpe=annual_mean / sigma if sigma else None,
        sortino=annual_mean / downside if downside else None,
    )


class _Period:
    """Keep the decision calendar intact, including idle days and price gaps."""

    def __init__(self, frame):
        self.frame = frame
        self.entry = frame.entry.to_numpy()
        self.exit = frame.exit.to_numpy()
        self.y = frame.y.to_numpy()
        self.day, days = pd.factorize((frame.index + EXIT).normalize())
        common = frame[MODELS].notna().all(axis=1).to_numpy()
        self.scored = common & np.isfinite(self.y)
        self.calendar = dict(
            decisions=len(frame),
            days=len(days),
            missing_entries=int(np.isnan(self.entry).sum()),
            missing_exits=int(np.isnan(self.exit).sum()),
            missing_labels=int(np.isnan(self.y).sum()),
            matched_forecasts=int(common.sum()),
            matched_labels=int(self.scored.sum()),
        )

    def accuracy(self, model):
        forecast = self.frame[model].to_numpy()
        y, p = self.y[self.scored], forecast[self.scored]
        # A direction is undefined for a flat forecast or realized return.
        signed = (p != 0) & (y != 0)
        return dict(
            forecasts=int(np.isfinite(forecast).sum()),
            n=len(y),
            mse_bp2=float(np.mean(((p - y) * 10_000) ** 2)) if len(y) else None,
            hit_n=int(signed.sum()),
            hit=float((np.sign(p[signed]) == np.sign(y[signed])).mean())
            if signed.any()
            else None,
        )

    def trade(self, model, margin):
        forecast = self.frame[model].to_numpy()
        signals = np.flatnonzero([paper_position(p, FEE, margin) for p in forecast])
        filled = np.zeros(len(forecast), dtype=bool)
        unfilled = unfunded = unpriced = blocked = 0
        cash = 1.0
        fee = FEE / 10_000
        for number, i in enumerate(signals):
            if cash < SIZE * (1 + fee):
                unfunded += 1
            elif np.isnan(self.entry[i]):
                unfilled += 1
            elif np.isnan(self.exit[i]):
                # Subsequent funding cannot be inferred without a sell mark.
                unpriced = 1
                blocked = len(signals) - number - 1
                break
            else:
                filled[i] = True
                cash += SIZE * (self.y[i] - (2 + self.y[i]) * fee)

        trades = int(filled.sum())
        result = dict(
            margin_bp=margin,
            signals=len(signals),
            fills=trades + unpriced,
            trades=trades,
            unfilled=unfilled,
            unfunded=unfunded,
            unpriced_exits=unpriced,
            blocked=blocked,
            gross=None,
            turnover=None,
            cost=None,
            net=None,
            break_even_fee_bp=None,
            net_by_fee_bp={str(f): None for f in FEES},
            drawdown=None,
            sharpe=None,
            sortino=None,
        )
        if unpriced:
            return result, None

        # Buy and sell separately even if the sell and next buy share a mark.
        gross = SIZE * np.where(filled, self.y, 0.0)
        turnover = 2 * SIZE * filled + gross
        pnl = gross - turnover * fee
        daily = np.bincount(self.day, weights=pnl)
        volume = fsum(turnover)
        result.update(
            gross=fsum(gross),
            turnover=volume,
            cost=fee * volume,
            net=fsum(pnl),
            # A negative algebraic break-even would require a rebate.
            break_even_fee_bp=10_000 * fsum(gross) / volume if volume else None,
            **_risk(pnl, daily),
        )
        for bp in FEES:
            # Reprice exactly the same fills. A scenario requiring borrowed
            # capital cannot support this path and has no valid estimate.
            rate = bp / 10_000
            path = gross[filled] - turnover[filled] * rate
            available = 1 + np.r_[0.0, path.cumsum()][:trades]
            if bp == FEE or (available >= SIZE * (1 + rate)).all():
                result["net_by_fee_bp"][str(bp)] = fsum(path)
        return result, daily

    def passive(self, gte):
        """One passive purchase, marked at the last scheduled exit each UTC day."""
        exposure = (
            SIZE * gte["fills"] / len(self.frame) if not gte["unpriced_exits"] else None
        )
        last = np.r_[self.day[:-1] != self.day[1:], True]
        marks = self.exit[last]
        result = dict(
            exposure=exposure,
            missing_entry=bool(np.isnan(self.entry[0])),
            missing_marks=int(np.isnan(marks).sum()),
            gross=None,
            turnover=None,
            cost=None,
            net=None,
        )
        if exposure is None or (
            exposure and (result["missing_entry"] or np.isnan(marks[-1]))
        ):
            return result, None
        values = exposure * marks / self.entry[0] if exposure else np.zeros(len(marks))
        gross = float(values[-1] - exposure)
        turnover = float(exposure + values[-1])
        cost = turnover * FEE / 10_000
        result.update(gross=gross, turnover=turnover, cost=cost, net=gross - cost)
        if not np.isfinite(values).all():
            return result, None
        daily = np.diff(np.r_[exposure, values])
        daily[0] -= exposure * FEE / 10_000
        daily[-1] -= values[-1] * FEE / 10_000
        return result, daily


def _select(validation):
    chosen, candidates = {}, {}
    for model in MODELS:
        rows = (
            {}
            if model == "zero"
            else {str(m): validation.trade(model, m)[0] for m in MARGINS}
        )
        eligible = [
            r for r in rows.values() if r["trades"] >= 10 and r["net"] is not None
        ]
        if eligible:
            best = max(eligible, key=lambda r: (r["net"], r["margin_bp"]))
        else:
            best, _ = validation.trade(model, None)
        chosen[model] = best | validation.accuracy(model)
        candidates[model] = rows
    return dict(calendar=validation.calendar, models=chosen, candidates=candidates)


def _comparisons(models, daily, passive, matched):
    """Pair daily increments before drawing shared circular 7-day blocks."""
    n = len(daily["gte"]) if daily["gte"] is not None else 0
    if n:
        starts = np.random.default_rng(1729).integers(n, size=(5000, (n + 6) // 7))
        indices = (starts[:, :, None] + np.arange(7)).reshape(5000, -1)[:, :n] % n

    def difference(other=0, increments=0):
        value = models["gte"]["net"]
        if value is None or other is None:
            return dict(value=None, lower=None, upper=None)
        lower = upper = None
        if increments is not None:
            sampled = (daily["gte"] - increments)[indices].sum(axis=1)
            lower, upper = map(float, np.quantile(sampled, [0.025, 0.975]))
        return dict(value=value - other, lower=lower, upper=upper)

    return dict(
        gte=difference(),
        vs_baseline=difference(models["baseline"]["net"], daily["baseline"]),
        vs_passive=difference(passive["net"], daily["passive"]),
        vs_baseline_at_gte_margin=difference(matched["net"], None),
    )


def _gate(models, matched, comparisons):
    def positive(value):
        return value is not None and value > 0

    criteria = dict(
        at_least_30_gte_trades=models["gte"]["trades"] >= 30,
        no_unpriced_active_exits=all(
            not row["unpriced_exits"] for row in [*models.values(), matched]
        ),
        positive_gte_lower=positive(comparisons["gte"]["lower"]),
        positive_vs_baseline_lower=positive(comparisons["vs_baseline"]["lower"]),
        positive_vs_passive_lower=positive(comparisons["vs_passive"]["lower"]),
        positive_at_common_margin=positive(
            comparisons["vs_baseline_at_gte_margin"]["value"]
        ),
        positive_at_25_bp=positive(models["gte"]["net_by_fee_bp"]["25"]),
    )
    return {"pass": all(criteria.values()), "criteria": criteria}


def evaluate(predictions: pd.DataFrame, close: pd.Series) -> dict:
    """Return JSON-safe aggregate results only, with no raw predictions or marks.

    The full Jan–Nov 2026 six-hour decision grid is required. Counts include
    missing observations. Forecast quality uses rows with every forecast and
    both marks. Trading decisions never depend on future mark availability.
    Drawdown uses cumulative P&L at successive scheduled exits, starting at zero.
    """
    frame = _panel(predictions, close)
    validation = _select(_Period(frame.loc[frame.index + EXIT < SPLIT]))
    report = _Period(frame.loc[frame.index >= SPLIT])
    models, daily = {}, {}
    for model, rule in validation["models"].items():
        result, daily[model] = report.trade(model, rule["margin_bp"])
        models[model] = result | report.accuracy(model)
    matched, _ = report.trade("baseline", models["gte"]["margin_bp"])
    passive, daily["passive"] = report.passive(models["gte"])
    comparisons = _comparisons(models, daily, passive, matched)
    return dict(
        validation=validation,
        report=dict(calendar=report.calendar, models=models),
        baseline_at_gte_margin=matched,
        passive=passive,
        comparisons=comparisons,
        gate=_gate(models, matched, comparisons),
    )
