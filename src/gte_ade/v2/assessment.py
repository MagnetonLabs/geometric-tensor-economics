"""Score paired forecasts after the fixed test ends. No training on evaluation outcomes."""

from collections import Counter

import numpy as np
import pandas as pd

from .execution import FEES
from .panel import HORIZONS, TARGETS
from .statistics import net_summary, paired, score
from .study import ALL, contrasts_v2, losses, mean
from .value import attribution, contrasts, gains


def _strict_mean(x):
    return float(np.mean(x)) if len(x) else None


def residual_law(train, q):
    """Pooled development residual calibration. No prospective label input."""
    err = np.asarray(train, dtype=float)
    err = np.sort(err[np.isfinite(err)])
    q = np.asarray(q, float)
    if not len(err):
        raise ValueError("No purged errors for calibration")
    up = 1 - np.searchsorted(err, -q, side="right") / len(err)
    down = np.searchsorted(err, -q, side="left") / len(err)
    a, b = np.quantile(err, [0.05, 0.95])
    up[~np.isfinite(q)] = np.nan
    down[~np.isfinite(q)] = np.nan
    return up, down, q + a, q + b


def _bins(p, actual):
    valid = np.isfinite(p) & np.isfinite(actual)
    n = int(valid.sum())
    return dict(
        n=n,
        predicted=_strict_mean(p[valid]),
        observed=_strict_mean(actual[valid]),
        brier=_strict_mean((p[valid] - actual[valid]) ** 2),
    )


def probabilities(dev, frame, key):
    q = frame[key].to_numpy()
    return residual_law((dev.y - dev[key]).to_numpy(), q)


def model_scores(dev, frame, key):
    up, down, lower, upper = probabilities(dev, frame, key)
    y = frame.y.to_numpy()
    previous = frame.previous.to_numpy()
    reversal = np.where(previous > 0, down, np.where(previous < 0, up, np.nan))
    realized = np.where(
        np.isfinite(y) & (previous != 0), (previous * y < 0).astype(float), np.nan
    )
    stats = score(y, frame[key].to_numpy(), p_up=up, lower=lower, upper=upper)
    stats["reversal"] = _bins(reversal, realized)
    return stats


def eligible_variation(frame):
    """Mask by available predictions, never by the future move."""
    return np.where(
        np.isfinite(frame.linear.to_numpy()), frame.variation.to_numpy(), np.nan
    )


def high_threshold(dev):
    values = eligible_variation(dev)
    if not np.isfinite(values).any():
        raise ValueError("No observed volatility on development")
    return float(np.nanmedian(values))


def passage_bins(dev, threshold):
    """Proportions with missing follow-up an explicit fifth state."""
    variation = eligible_variation(dev)
    valid = np.isfinite(variation)
    code = dev.passage.fillna(4).to_numpy(dtype=int)

    def law(mask):
        chosen = valid & mask
        if not chosen.any():
            chosen = valid
        count = np.bincount(code[chosen], minlength=5)
        if not len(code[chosen]) or len(count) != 5:
            raise ValueError("Unusable timing categories")
        return count / count.sum()

    return np.stack([law(variation <= threshold), law(variation > threshold)])


def passage_score(dev, frame, threshold):
    table = passage_bins(dev, threshold)
    v = eligible_variation(frame)
    actual = frame.passage.fillna(4).to_numpy(dtype=int)
    by_regime = {}
    for i, name in enumerate(("low", "high")):
        subset = (v <= threshold) if i == 0 else (v > threshold)
        events = actual[subset]
        outcomes = np.eye(5)[events]
        frequency = np.bincount(events, minlength=5)
        by_regime[name] = dict(
            n=len(events),
            observed=frequency.tolist(),
            predicted=table[i].tolist(),
            brier=_strict_mean(((outcomes - table[i]) ** 2).sum(axis=1)),
        )
    return dict(labels=["1s", "2-5s", "6-30s", "no_hit", "unresolved"], **by_regime)


def regimes(frame, threshold):
    loss = losses(frame)
    v = eligible_variation(frame)
    result = {}
    for label, valid in (("low", v <= threshold), ("high", v > threshold)):
        keep = valid & np.isfinite(loss["linear"])
        result[label] = dict(
            n=int(keep.sum()), mse_bp2={k: mean(z[keep]) for k, z in loss.items()}
        )
    return result


def directional_result(panel, forecast):
    """Full spread once. No conditioning on whether a future label will exist."""
    if len(panel) != len(forecast):
        raise ValueError("Expected one forecast per scheduled second")
    if set(panel.slots) != set(range(0, len(panel), 10)):
        raise ValueError("Missing execution slot")
    ledger = []
    counts = Counter()
    issues = Counter()
    for i, by_side in sorted(panel.slots.items()):
        q = forecast[i]
        spread = panel.base.spread0.iloc[i]
        if not (np.isfinite(q) and np.isfinite(spread)) or abs(q) <= 22 + spread:
            counts[
                "unavailable"
                if not np.isfinite(q) or not np.isfinite(spread)
                else "flat"
            ] += 1
            ledger.append(
                {
                    **{str(f): 0.0 for f in FEES},
                    "gross": 0.0,
                    "turnover": 0.0,
                    "fees": 0.0,
                    "adverse": 0.0,
                }
            )
            continue
        side = 1 if q > 0 else -1
        row = by_side[side]
        counts["attempts"] += 1
        counts["buys" if side > 0 else "sales"] += 1
        counts[row["status"]] += 1
        if row["reason"]:
            issues[row["reason"]] += 1
        amount = 0.01 * (row["entry_vwap"] or 0.0)

        def usd(value):
            return value * amount if value is not None else np.nan

        ledger.append(
            {
                **{k: usd(v) for k, v in row["net_by_fee_bp"].items()},
                **{k: usd(row[k]) for k in ("gross", "turnover", "fees", "adverse")},
            }
        )
    amounts = pd.DataFrame(ledger)
    fees = {
        str(k): net_summary(
            amounts[str(k)].to_numpy() / 5000,
            10,
            turnover=amounts.turnover.to_numpy() / 5000,
        )
        for k in FEES
    }
    totals = {
        k: float(v.sum()) if v.notna().all() else None for k, v in amounts.items()
    }
    return dict(
        slots=len(ledger),
        **{
            k: counts[k]
            for k in (
                "attempts",
                "buys",
                "sales",
                "filled",
                "unfilled",
                "unresolved",
                "unavailable",
                "flat",
            )
        },
        reasons=dict(issues),
        usd=totals,
        by_fee_bp=fees,
    )


def execution(panel, frame):
    estimates = {k: directional_result(panel, frame[k].to_numpy()) for k in ALL}

    def change(left, right):
        x = estimates[left]["usd"]["10"]
        y = estimates[right]["usd"]["10"]
        return None if x is None or y is None else y - x

    return dict(
        direction=estimates,
        arbitrage=panel.arbitrage,
        cash_difference_before_acquisition_usd={
            "simple_information": change("A", "C"),
            "advanced_information": change("B", "D"),
            "representation_rich": change("C", "D"),
            **{k: change(k, "C") for k in ALL if k.startswith("without_")},
        },
    )


def inference(frames, winners):
    """Two declared families and a joint sensitivity using shared starts."""
    main = contrasts_v2(frames, winners)
    five = losses(frames["consensus", 5])
    info = contrasts(five)
    result = {}
    for b in (60, 120, 300):
        result[str(b)] = {
            "engine": paired(main, block=b),
            "information": paired(info, block=b),
            "joint": paired({**main, **info}, block=b),
        }
    impact = {k: mean(v) for k, v in attribution(five).items()}
    result["factorial_bp2"] = impact
    result["information_gain_bp2"] = {k: mean(v) for k, v in gains(five).items()}
    result["diagnostic_intervals"] = paired(gains(five))
    return result


def gates(tests, scores, plan, n):
    primary = tests["120"]

    def passes(family, names):
        return all(bool(primary[family][k]["improved"]) for k in names)

    base = scores["consensus"]["5"]["linear"]["mse_bp2"]
    delta = primary["engine"]["5_combined"]["mean"]
    ratio = delta / base if base and delta is not None else None
    controls = ("5_combined", "5_zero", "5_winner")
    primary_gate = passes("engine", controls) and ratio is not None and ratio >= 0.01
    combined = primary_gate and passes("joint", (*controls, "representation_rich"))
    need = plan["primary"]["required_seconds"]
    return dict(
        primary_relative_gain=ratio,
        original_gate=bool(primary_gate),
        jointly_supported_representation=bool(combined),
        tensor_increment=bool(combined and passes("joint", ("5_tensor",))),
        across_learner_families=bool(combined and passes("joint", ("5_trees",))),
        primary_shortfall_seconds=max(0, need - n) if need is not None else None,
        information_shortfall_seconds={
            k: (
                max(0, v["required_seconds"] - n)
                if v["required_seconds"] is not None
                else None
            )
            for k, v in plan["information"].items()
        },
    )


def assess(panel, dev, final, edges, details):
    scores, intervals, timing = {}, {}, {}
    threshold = high_threshold(dev["consensus", 5])
    for t in TARGETS:
        scores[t] = {}
        intervals[t] = {}
        timing[t] = passage_score(dev[t, 5], final[t, 5], threshold)
        for h in HORIZONS:
            x = final[t, h]
            if len(x) != len(panel) or not np.array_equal(
                x.second, np.arange(len(panel))
            ):
                raise ValueError("Incomplete or out of order final rows")
            scores[t][str(h)] = {k: model_scores(dev[t, h], x, k) for k in ALL}
            intervals[t][str(h)] = regimes(x, threshold)
    tests = inference(final, details["winners"])
    return dict(
        scores=scores,
        edge_diagnostics=edges,
        gating=gates(tests, scores, details["planning"], len(panel)),
        tests=tests,
        time_to_movement=timing,
        volatility_threshold_bp=threshold,
        regimes=intervals,
        execution=execution(panel, final["coinbase", 5]),
    )
