"""Receipt-time study statistics. See docs/v2-statistics.md for estimands."""

import json
from functools import wraps
from math import ceil, isfinite, sqrt
from numbers import Integral, Real
from statistics import NormalDist

import numpy as np

# A resolution guard, not a claim that ten blocks suffice for power.
MIN_BLOCKS = 10


def _checked(estimator):
    """Fail on overflow instead of writing an invalid numeric research report."""

    @wraps(estimator)
    def run(*args, **kwargs):
        try:
            with np.errstate(over="raise", invalid="raise", divide="raise"):
                result = estimator(*args, **kwargs)
        except (OverflowError, FloatingPointError) as exc:
            raise ValueError("Inputs exceed the available numeric range") from exc
        json.dumps(result, allow_nan=False)
        return result

    return run


def _integer(value, name, minimum=1):
    if isinstance(value, bool) or not isinstance(value, Integral) or value < minimum:
        raise ValueError(f"Expected integer {name} >= {minimum}")
    return int(value)


def _number(value, name):
    if isinstance(value, bool) or not isinstance(value, Real) or not isfinite(value):
        raise ValueError(f"Expected finite {name}")
    return float(value)


def _vector(values, length=None):
    if np.iscomplexobj(values):
        raise ValueError("Complex measurements are unsupported")
    v = np.ma.asarray(values, dtype=float).filled(np.nan)
    if v.ndim != 1 or (length is not None and len(v) != length):
        raise ValueError("Expected aligned one-dimensional scheduled observations")
    if np.isinf(v).any():
        raise ValueError("Use NaN for missing observations, never infinity")
    return v


def _pilot(x, block):
    """Keep the scheduled timeline even when the contrast is unobserved."""
    valid = np.isfinite(x)
    observed = x[valid]
    total, n = len(x), len(observed)
    complete = total // block
    active = valid & (x != 0)
    count = (
        int(active[: complete * block].reshape(complete, block).any(axis=1).sum())
        if complete
        else 0
    )
    mean = float(np.mean(observed)) if n else None
    result = dict(
        scheduled=total,
        n=n,
        coverage=n / total if total else None,
        mean=mean,
        block=block,
        full_blocks=complete,
        active_blocks=count,
        status="ok",
    )
    if not n:
        result["status"] = "no_pairs"
    elif observed.min() == observed.max():
        result["status"] = "constant"
    elif count < MIN_BLOCKS:
        result["status"] = "insufficient_blocks"
    return result


def _resample(x, mean, block, draws, seed):
    """Resample sums and counts, retaining a partial final circular block."""
    valid = np.isfinite(x)
    centered = np.where(valid, x - mean, 0.0)
    scale = np.max(np.abs(centered))
    total = len(x)
    full, tail = divmod(total, block)
    width = full + int(tail != 0)
    rng = np.random.default_rng(seed)

    def sums(data):
        padded = np.concatenate(([0], data, data[: block - 1]))
        prefix = np.cumsum(padded)
        return (
            prefix[block:] - prefix[:total],
            prefix[tail : tail + total] - prefix[:total] if tail else None,
        )

    values, remainder = sums(centered / scale)
    counts, trailing = sums(valid.astype(np.int64))
    if np.ptp(values) <= 64 * np.finfo(float).eps * block:
        return None
    shifts = np.empty(draws)
    batch = max(1, 500_000 // width)
    for start in range(0, draws, batch):
        stop = min(draws, start + batch)
        indices = rng.integers(total, size=(stop - start, width))
        num = values[indices[:, :full]].sum(axis=1)
        den = counts[indices[:, :full]].sum(axis=1)
        if tail:
            num += remainder[indices[:, -1]]
            den += trailing[indices[:, -1]]
        if not den.all():
            return None
        shifts[start:stop] = num / den * scale
    if np.ptp(shifts) <= 64 * np.finfo(float).eps * scale:
        return None
    return shifts


@_checked
def paired(panel, *, block=120, draws=4999, seed=1729, family_alpha=0.05):
    """Paired loss differences on equal timelines. Positive favors the candidate.

    Use every planned family member, including all-missing contrasts. The
    percentile limits are 95% pointwise. The two-sided bootstrap tests use
    the centered differences and Holm family-wise correction.
    """
    block = _integer(block, "block")
    draws = _integer(draws, "draws", minimum=2)
    seed = _integer(seed, "seed", minimum=0)
    family_alpha = _number(family_alpha, "family_alpha")
    if not 0 < family_alpha < 1:
        raise ValueError("Expected 0 < family_alpha < 1")
    if (
        not isinstance(panel, dict)
        or not panel
        or not all(isinstance(key, str) and key for key in panel)
    ):
        raise ValueError("Supply a named contrast for each planned hypothesis")
    result = {}
    length = None
    for name, series in panel.items():
        x = _vector(series, length)
        length = len(x)
        row = _pilot(x, block)
        row.update(
            lower=None,
            upper=None,
            p_raw=None,
            p_holm=None,
            significant=False,
            improved=False,
            family=len(panel),
            family_alpha=family_alpha,
            draws=draws,
            seed=seed,
        )
        result[name] = row
        if row["status"] != "ok":
            continue
        # Reset to the same seed on every contrast, including different masks.
        center = row["mean"]
        shifts = _resample(x, center, block, draws, seed)
        if shifts is None:
            row["status"] = "unusable_resamples"
            continue
        low, high = np.quantile(shifts + center, [0.025, 0.975])
        # Centering and prefix differences can move exact ties just below
        # the threshold, especially for discrete hit-rate contrasts.
        tolerance = 64 * np.finfo(float).eps * sqrt(len(x)) * np.nanmax(np.abs(x))
        extreme = int(np.count_nonzero(np.abs(shifts) >= abs(center) - tolerance))
        row.update(
            lower=float(low),
            upper=float(high),
            p_raw=(1 + extreme) / (draws + 1),
        )

    # Untestable hypotheses retain their place in the family at the tail.
    ranked = sorted(
        (r for r in result.values() if r["p_raw"] is not None),
        key=lambda r: r["p_raw"],
    )
    running = 0.0
    for k, row in enumerate(ranked):
        running = min(1.0, max(running, (len(panel) - k) * row["p_raw"]))
        row["p_holm"] = running
        row["significant"] = running <= family_alpha
        row["improved"] = row["significant"] and row["mean"] > 0
    return result


@_checked
def power_plan(development, effect, *, block=120, family=18, alpha=0.05, power=0.8):
    """Approximate two-sided planning on development loss differences only.

    Effect is the absolute improvement in the same units as the contrast.
    Inputs are one scheduled row per second, regardless of missing observations.
    """
    x = _vector(development)
    effect = _number(effect, "effect")
    alpha = _number(alpha, "alpha")
    power = _number(power, "power")
    block = _integer(block, "block")
    family = _integer(family, "family")
    if not (effect > 0 and 0 < alpha < 1 and 0.5 < power < 1):
        raise ValueError("Need positive effect, 0 < alpha < 1 and 0.5 < power < 1")
    row = _pilot(x, block)
    row.update(
        effect=effect,
        family=family,
        alpha=alpha,
        power=power,
        iid_variance=None,
        long_run_variance=None,
        planning_variance=None,
        effective_n=None,
        required_seconds=None,
        minimum_detectable_effect=None,
    )
    if row["status"] != "ok":
        return row
    # Influence function of sum(mask * x) / sum(mask) on the original clock.
    z = np.where(np.isfinite(x), x - row["mean"], 0.0) / row["coverage"]
    iid = float(np.mean(z * z))
    # Zero-padded rolling sums square to the Bartlett kernel with lags 0..L-1.
    cs = np.cumsum(np.pad(z, (block, block - 1)))
    windows = cs[block:] - cs[:-block]
    hac = float(np.sum(windows**2) / (len(x) * block))
    if not iid > 0 or not hac > 0:
        row["status"] = "singular_variance"
        return row
    variance = max(iid, hac)
    normal = NormalDist()
    quantile = normal.inv_cdf(power) - normal.inv_cdf(alpha / (2 * family))
    required = ceil(variance * (quantile / effect) ** 2)
    # Round up to full blocks and allow for the observed active-block fraction.
    support = ceil(MIN_BLOCKS * row["full_blocks"] / row["active_blocks"])
    row.update(
        iid_variance=iid,
        long_run_variance=hac,
        planning_variance=variance,
        effective_n=row["n"] * iid / variance,
        required_seconds=block * max(support, ceil(required / block)),
        minimum_detectable_effect=quantile * sqrt(variance / len(x)),
    )
    return row


@_checked
def score(y, prediction, *, p_up=None, lower=None, upper=None):
    """Forecast error in basis points, reliability and interval coverage.

    Directional hits exclude ties. Probabilities forecast the event y > 0,
    so an observed zero is a non-event in the Brier score. Additional scores
    apply to the finite point-forecast sample with that extra field present.
    """
    actual = _vector(y)
    total = len(actual)
    pred = _vector(prediction, total)
    valid = np.isfinite(actual) & np.isfinite(pred)
    error = pred[valid] - actual[valid]
    n = len(error)
    signed = valid & (pred != 0) & (actual != 0)
    hit_n = int(signed.sum())
    result = dict(
        scheduled=total,
        n=n,
        coverage=n / total if total else None,
        mse_bp2=float(np.mean(error**2)) if n else None,
        rmse_bp=float(np.sqrt(np.mean(error**2))) if n else None,
        mae_bp=float(np.mean(np.abs(error))) if n else None,
        bias_bp=float(np.mean(error)) if n else None,
        hit_n=hit_n,
        ties=n - hit_n,
        hit=float(np.mean((actual[signed] > 0) == (pred[signed] > 0)))
        if hit_n
        else None,
        brier=None,
        brier_n=0,
        calibration=[],
        ece=None,
        interval_n=0,
        interval_coverage=None,
        interval_width_bp=None,
    )
    if p_up is not None:
        prob = _vector(p_up, total)
        if ((prob < 0) | (prob > 1)).any():
            raise ValueError("Probability outside [0, 1]")
        keep = valid & np.isfinite(prob)
        p = prob[keep]
        obs = actual[keep] > 0
        result["brier_n"] = len(p)
        result["brier"] = float(np.mean((p - obs) ** 2)) if len(p) else None
        bins = np.minimum((10 * p).astype(int), 9)
        weighted = 0.0
        for i in range(10):
            mask = bins == i
            count = int(mask.sum())
            predicted = float(p[mask].mean()) if count else None
            realized = float(obs[mask].mean()) if count else None
            if count:
                weighted += count * abs(predicted - realized)
            result["calibration"].append(
                dict(
                    low=i / 10,
                    high=(i + 1) / 10,
                    n=count,
                    predicted=predicted,
                    realized=realized,
                )
            )
        result["ece"] = weighted / len(p) if len(p) else None
    if (lower is None) != (upper is None):
        raise ValueError("Provide both interval bounds or neither")
    if lower is not None:
        lo = _vector(lower, total)
        hi = _vector(upper, total)
        if (lo > hi).any():
            raise ValueError("Lower bound exceeds upper bound")
        keep = valid & np.isfinite(lo) & np.isfinite(hi)
        result["interval_n"] = int(keep.sum())
        if keep.any():
            inside = (lo[keep] <= actual[keep]) & (actual[keep] <= hi[keep])
            result["interval_coverage"] = float(inside.mean())
            result["interval_width_bp"] = float(np.mean(hi[keep] - lo[keep]))
    return result


@_checked
def net_summary(returns, cadence_seconds, *, turnover=None):
    """Fixed-notional fractional net P&L per scheduled nonoverlapping interval.

    Idle intervals count as zero, unresolved outcomes as missing. Any missing
    return invalidates path-dependent statistics. Turnover can be either the
    total traded notional or its nonnegative increments in matching units.
    """
    v = _vector(returns)
    cadence = _number(cadence_seconds, "cadence_seconds")
    if cadence <= 0:
        raise ValueError("Expected a positive cadence")
    volume = None
    if turnover is not None:
        if np.isscalar(turnover):
            volume = _number(turnover, "turnover")
            if volume < 0:
                raise ValueError("Negative turnover")
        else:
            path = _vector(turnover, len(v))
            if (path < 0).any():
                raise ValueError("Negative turnover")
            if np.isfinite(path).all():
                volume = float(path.sum())
    missing = int(np.isnan(v).sum())
    result = dict(
        scheduled=len(v),
        n=len(v) - missing,
        missing=missing,
        cadence_seconds=cadence,
        turnover=volume,
        status="unresolved" if missing else ("ok" if len(v) else "empty"),
        net=None,
        mean=None,
        sharpe=None,
        sortino=None,
        drawdown=None,
    )
    if missing or not len(v):
        return result
    cumulative = np.r_[0.0, np.cumsum(v)]
    average = float(v.mean())
    sd = float(v.std(ddof=1)) if np.ptp(v) > 0 else 0.0
    downside = float(np.sqrt(np.mean(np.minimum(v, 0.0) ** 2)))
    result.update(
        net=float(cumulative[-1]),
        mean=average,
        sharpe=average / sd if sd else None,
        sortino=average / downside if downside else None,
        drawdown=float(np.max(np.maximum.accumulate(cumulative) - cumulative)),
    )
    return result
