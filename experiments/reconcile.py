"""Independent numerical audit of both BTC/USD experiments. Run from the root:

    uv run python experiments/reconcile.py

Read only the two private OHLC-derived panels and their manifests. Compare
against aggregate benchmarks *after* all fits and trading simulations. No
model package imports, saved forecasts, feature files or observation outputs.
In particular, this verifies arithmetic given the archived marks. It cannot
verify when an exchange first published a close or whether a fill was possible.
"""

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.linalg import solve
from scipy.special import entr

ROOT = Path(__file__).resolve().parents[1]
PILOT = ("coinbase", "bitstamp", "kraken")
FOLLOW = ("bitstamp", "bitfinex", "coinbase")
START, SPLIT, END = pd.to_datetime(["2026-01-01", "2026-06-01", "2026-12-01"], utc=True)
HOUR = pd.Timedelta(hours=1)
FEE = 0.001


def panel(directory, start, stop):
    manifest = json.loads((directory / "manifest.json").read_bytes())
    csv = directory / "bars.csv"
    if hashlib.sha256(csv.read_bytes()).hexdigest() != manifest["bars_sha256"]:
        raise ValueError("Panel digest mismatch")
    data = pd.read_csv(csv, index_col="start", parse_dates=True)
    required = pd.date_range(start, stop, freq="h", inclusive="left", tz="UTC")
    if not data.index.equals(required):
        raise ValueError("Expected a dense UTC calendar, including missing marks")
    return data


def _sums(values, n):
    prefix = np.cumsum(values, axis=0)
    return prefix[n - 1 :] - np.concatenate((np.zeros_like(prefix[:1]), prefix[:-n]))


def _information(source, target, t):
    # Entropy identity H(X,Z)+H(Z,Y)-H(Z)-H(X,Z,Y), where Z is lagged Y.
    codes = source[:-1] * 4 + target[:-1] * 2 + target[1:]
    counts = _sums(np.eye(8)[codes], 47)[t - 47].reshape(-1, 2, 2, 2)

    def entropy(cells):
        return entr(cells / 47).reshape(len(t), -1).sum(axis=1) / np.log(2)

    return (
        entropy(counts.sum(axis=3))
        + entropy(counts.sum(axis=1))
        - entropy(counts.sum(axis=(1, 3)))
        - entropy(counts)
    )


def inputs(data, venues, compressed):
    prices = data[list(venues)].to_numpy()
    volume = data[[f"{v}_volume" for v in venues]].to_numpy()
    if (
        np.isinf(prices).any()
        or np.isinf(volume).any()
        or (prices <= 0).any()
        or (volume < 0).any()
    ):
        raise ValueError("Invalid market observation")
    complete = np.isfinite(prices).all(axis=1)
    if not compressed:
        complete &= np.isfinite(volume).all(axis=1)
    t = np.flatnonzero(_sums(complete, 60) == 60) + 59
    t = t[np.isfinite(volume[t]).all(axis=1)]
    if not len(t):
        raise ValueError("No complete histories")
    logp = np.log(prices)
    returns = np.stack(
        [
            np.pad(logp[h:] - logp[:-h], ((h, 0), (0, 0)), constant_values=np.nan)
            for h in (1, 4, 12)
        ],
        axis=2,
    )
    categories = np.searchsorted([-0.0005, 0.0005], returns, side="right")
    bins = _sums(np.eye(3)[categories], 48)[t - 47]
    coordinates = np.sqrt((bins + 0.5) / 49.5 / 6).reshape(len(t), 3, 9)
    if compressed:  # Uncentered venue-mode SVD, as in the original pilot.
        left, scales, _ = np.linalg.svd(coordinates, full_matrices=False)
        coordinates = left[:, :, :2] * scales[:, None, :2]
    edges = coordinates[:, [0, 0, 1]] - coordinates[:, [1, 2, 2]]
    distances = np.linalg.norm(edges, axis=2)
    spread = logp[t, :2].mean(axis=1) - logp[t, 2]
    pair = distances[:, 1:].mean(axis=1)
    copy = np.maximum(0, pair - distances[:, 0] / 2)
    signs = (returns[:, :, 0] > 0).astype(int)
    info = [
        _information(signs[:, i], signs[:, j], t)
        for i in range(3)
        for j in range(3)
        if i != j
    ]
    # 19 controls, 3 distances, pair score, shared score. Compute the
    # adjustments directly to avoid subtracting two near-equal log prices.
    values = np.column_stack(
        [
            returns[t].reshape(-1, 9),
            np.log1p(volume[t]),
            spread,
            *info,
            distances,
            spread / (1 + np.exp(8 * pair)),
            spread / (1 + np.exp(8 * copy)),
        ]
    )
    result = np.full((len(data), values.shape[1]), np.nan)
    result[t] = values
    return result


def _fit(x, y, test, residualize):
    # Standardize the training sample using population variance. Centering
    # y implements an unpenalized intercept in the standardized coordinates.
    center = x.mean(axis=0)
    scale = x.std(axis=0)
    scale[scale == 0] = 1
    a, b = (x - center) / scale, (test - center) / scale
    if residualize:
        # Project the raw score onto the affine span before scaling the residual.
        projection = np.linalg.lstsq(a[:, :-1], x[:, -1] - center[-1], rcond=None)[0]
        residual = x[:, -1] - center[-1] - a[:, :-1] @ projection
        future = test[:, -1] - center[-1] - b[:, :-1] @ projection
        if residual.std() < 1e-10:
            a, b = a[:, :-1], b[:, :-1]
        else:
            a[:, -1] = (residual - residual.mean()) / residual.std()
            b[:, -1] = (future - residual.mean()) / residual.std()

    def ridge(width):
        z = a[:, :width]
        coefficient = solve(
            z.T @ z + 10 * np.eye(z.shape[1]), z.T @ (y - y.mean()), assume_a="pos"
        )
        return y.mean() + b[:, :width] @ coefficient

    direct = x[:, -1]
    denom = direct @ direct
    return dict(
        gte=ridge(a.shape[1]),
        baseline=ridge(23),
        plain=ridge(19),
        direct=test[:, -1],
        pair_direct=test[:, -2],
        calibrated=test[:, -1] * ((direct @ y) / denom if denom else 0),
        zero=np.zeros(len(test)),
    )


def forecast(x, target, pilot):
    """All eligible past hourly labels for fitting, disjoint future holdings."""
    grid = target.index
    step = 2 if pilot else 7
    if not np.all(np.diff(grid) == HOUR):
        raise ValueError("Expected consecutive hours")
    entry, exit_ = target.shift(-1), target.shift(-step)
    labels = (exit_ / entry - 1).to_numpy()
    live = np.isfinite(x).all(axis=1)
    positions = np.arange(len(target))
    if pilot:
        folds = np.arange(336, len(grid) - step, 48)
        decisions = positions[336:-step]
    else:
        folds = grid.get_indexer(pd.date_range(START, END, freq="MS", inclusive="left"))
        decisions = positions[
            (grid >= START) & (grid.hour % 6 == 0) & (positions + step < len(grid))
        ]
    output = pd.DataFrame(dict(entry=entry, exit=exit_, y=labels), index=grid)
    output["momentum"] = (target / target.shift(step - 1) - 1).where(live)
    ages, sizes = [], []
    for first, stop in zip(folds, np.r_[folds[1:], len(target) - step], strict=True):
        train = np.flatnonzero(live & np.isfinite(labels) & (positions + step < first))
        test = decisions[(decisions >= first) & (decisions < stop) & live[decisions]]
        if not len(train):
            raise ValueError("No mature labels")
        ages.append(first - train[-1] - step)
        sizes.append(len(train))
        if len(test):
            for name, values in _fit(
                x[train], labels[train], x[test], not pilot
            ).items():
                output.loc[grid[test], name] = values
    result = output.iloc[decisions]
    if not np.array_equal(result.gte.notna(), live[decisions]) or min(ages) < 1:
        raise ValueError("Calendar masks or label maturity changed")
    return result, dict(
        refits=len(folds),
        min_exit_age_hours=int(min(ages)),
        training_counts=sizes,
        decisions=len(decisions),
        skipped_inputs=int((~live[decisions]).sum()),
        entry_lag_hours=1,
        holding_hours=step - 1,
    )


def accuracy(y, f):
    mask = np.isfinite(y) & np.isfinite(f)
    err = 10_000 * (y[mask] - f[mask])
    direction = np.sign(y[mask]) * np.sign(f[mask])
    votes = direction[direction != 0]
    return dict(
        n=int(mask.sum()),
        mse_bp2=float(np.mean(err**2)),
        hit_n=len(votes),
        hit=float((votes > 0).mean()) if len(votes) else None,
    )


def _interval(values, width, draws, *, average=False):
    n = len(values)
    offsets = np.random.default_rng(1729).integers(n, size=(draws, -(-n // width)))
    locations = np.repeat(offsets, width, axis=1)[:, :n] + np.arange(n) % width
    samples = np.take(values, locations, mode="wrap")
    totals = np.nanmean(samples, axis=1) if average else samples.sum(axis=1)
    return np.quantile(totals, [0.025, 0.975]).tolist()


def hourly(position, y):
    """Rebalance against prior marked notional, including final liquidation."""
    marked = position * (1 + y)
    delta = position.copy()
    delta[..., 1:] -= marked[..., :-1]
    turnover = np.abs(delta).sum(axis=-1) + np.abs(marked[..., -1])
    gross = (position * y).sum(axis=-1)
    return dict(
        gross=gross, turnover=turnover, cost=FEE * turnover, net=gross - FEE * turnover
    )


def pilot_result(frame):
    y = frame.y.to_numpy()
    if not np.isfinite(y).all():
        raise ValueError("Incomplete pilot target")
    models, omissions = {}, {}
    for name in ("gte", "baseline", "plain", "direct", "pair_direct", "zero"):
        f = frame[name].to_numpy()
        target = np.clip(np.nan_to_num(f) / 0.002, -0.5, 0.5)
        models[name] = accuracy(y, f) | hourly(target, y)
        if name in ("gte", "baseline"):
            # Set one decision flat in each row, charging both adjacent rebalances.
            omit = np.broadcast_to(target, (len(y), len(y))).copy()
            np.fill_diagonal(omit, 0)
            omissions[name] = hourly(omit, y)["net"][np.isfinite(f)]
    delta = omissions["gte"] - omissions["baseline"]
    loss = 1e8 * ((frame.gte - y) ** 2 - (frame.baseline - y) ** 2)
    omitted_loss = (loss.sum() - loss.dropna()) / (loss.count() - 1)
    return dict(
        models=models,
        delta_bp2=loss.mean(),
        interval=_interval(loss.to_numpy(), 24, 2000, average=True),
        folds=[
            dict(n=int(g.count()), loss_diff_bp2=g.mean())
            for _, g in loss.groupby(np.arange(len(loss)) // 48)
        ],
        leave_one_hour_out=dict(
            min_net_delta=delta.min(),
            max_net_delta=delta.max(),
            nonpositive=int((delta <= 0).sum()),
            min_loss_delta_bp2=omitted_loss.min(),
            max_loss_delta_bp2=omitted_loss.max(),
            nonnegative_loss_delta=int((omitted_loss >= 0).sum()),
            n=len(delta),
        ),
    )


def longs(frame, name, margin):
    """Fixed initial-capital budget, buying and selling actual BTC units."""
    f = frame[name].to_numpy()
    request = (
        np.zeros(len(frame), bool)
        if margin is None
        else f > 2 * FEE / (1 - FEE) + margin / 10_000
    )
    buy, sell = frame.entry.to_numpy(), frame.exit.to_numpy()
    gross, volume = np.zeros((2, len(frame)))
    cash, unfunded, unfilled = 1.0, 0, 0
    for k in np.flatnonzero(request):
        if cash < 0.5 * (1 + FEE):
            unfunded += 1
        elif not np.isfinite(buy[k]):
            unfilled += 1
        elif not np.isfinite(sell[k]):
            raise ValueError("Cannot verify P&L with an unpriced active exit")
        else:
            proceeds = (0.5 / buy[k]) * sell[k]
            gross[k], volume[k] = proceeds - 0.5, proceeds + 0.5
            cash += proceeds * (1 - FEE) - 0.5 * (1 + FEE)
    pnl = gross - FEE * volume
    net_by_fee_bp = {}
    for bp in [0, 5, 10, 25]:
        scenario = (gross - bp / 1e4 * volume)[volume > 0]
        before = 1 + np.r_[0.0, scenario.cumsum()][: len(scenario)]
        net_by_fee_bp[str(bp)] = (
            scenario.sum() if (before >= 0.5 * (1 + bp / 1e4)).all() else None
        )
    filled = volume > 0
    return (
        dict(
            margin_bp=margin,
            signals=int(request.sum()),
            trades=int(filled.sum()),
            unfilled=unfilled,
            unfunded=unfunded,
            unpriced_exits=0,
            gross=gross.sum(),
            turnover=volume.sum(),
            cost=FEE * volume.sum(),
            net=pnl.sum(),
            net_by_fee_bp=net_by_fee_bp,
        ),
        filled,
        pnl,
    )


def select(frame, name):
    trials = [longs(frame, name, m)[0] for m in (0, 10, 30, 60)]
    eligible = [(r["net"], r["margin_bp"]) for r in trials if r["trades"] >= 10]
    return max(eligible)[1] if eligible else None


def _trades(gte, baseline):
    _, g, gp = gte
    _, b, bp = baseline
    extra = (gp - bp)[g != b]
    omitted = extra.sum() - extra
    return dict(
        common=int((g & b).sum()),
        added=int((g & ~b).sum()),
        removed=int((b & ~g).sum()),
        added_net=gp[g & ~b].sum(),
        removed_net=bp[b & ~g].sum(),
        delta=(gp - bp).sum(),
        min_delta_omitting_one_change=omitted.min() if len(omitted) else None,
        max_delta_omitting_one_change=omitted.max() if len(omitted) else None,
    )


def _period(frame, margins):
    days = (frame.index + 7 * HOUR).normalize()
    times, models = {}, {}
    for name, m in margins.items():
        times[name] = longs(frame, name, m)
        models[name] = times[name][0] | accuracy(
            frame.y.to_numpy(), frame[name].to_numpy()
        )
    mask = frame[list(margins)].notna()
    if not mask.all(axis=1).equals(mask.any(axis=1)):
        raise ValueError("Inconsistent forecast masks")
    calendar = dict(
        decisions=len(frame),
        days=days.nunique(),
        matched_forecasts=int(mask.all(axis=1).sum()),
        matched_labels=int((mask.all(axis=1) & frame.y.notna()).sum()),
        missing_entries=int(frame.entry.isna().sum()),
        missing_exits=int(frame.exit.isna().sum()),
    )
    return dict(calendar=calendar, models=models), times


def follow_result(frame):
    validation = frame[frame.index + 7 * HOUR < SPLIT]
    test = frame[frame.index >= SPLIT]
    margins = {
        name: select(validation, name)
        for name in (
            "gte",
            "baseline",
            "direct",
            "calibrated",
            "plain",
            "momentum",
            "zero",
        )
    }
    v, val_trades = _period(validation, margins)
    r, trades = _period(test, margins)
    pair_at_shared = longs(test, "baseline", margins["gte"])
    changes = dict(
        validation=_trades(val_trades["gte"], val_trades["baseline"]),
        report=_trades(trades["gte"], trades["baseline"]),
        common_margin=_trades(trades["gte"], pair_at_shared),
    )
    days = (test.index + 7 * HOUR).normalize()
    daily = {
        k: pd.Series(row[2], index=days).groupby(level=0).sum().to_numpy()
        for k, row in trades.items()
    }
    exposure = 0.5 * trades["gte"][1].mean()
    close = test.exit[~days.duplicated(keep="last")].to_numpy()
    passive_marks = exposure * close / test.entry.iloc[0]
    if not np.isfinite(passive_marks).all():
        raise ValueError("Cannot verify passive comparison with missing marks")
    passive = np.diff(np.r_[exposure, passive_marks])
    passive[0] -= exposure * FEE
    passive[-1] -= passive_marks[-1] * FEE
    comparisons = {}
    for key, values in {
        "gte": daily["gte"],
        "vs_baseline": daily["gte"] - daily["baseline"],
        "vs_passive": daily["gte"] - passive,
    }.items():
        lo, hi = _interval(values, 7, 5000)
        comparisons[key] = dict(value=values.sum(), lower=lo, upper=hi)
    stress = r["models"]["gte"]["net_by_fee_bp"]["25"]
    criteria = dict(
        at_least_30_gte_trades=r["models"]["gte"]["trades"] >= 30,
        no_unpriced_active_exits=all(
            not row["unpriced_exits"]
            for row in [*r["models"].values(), pair_at_shared[0]]
        ),
        positive_gte_lower=comparisons["gte"]["lower"] > 0,
        positive_vs_baseline_lower=comparisons["vs_baseline"]["lower"] > 0,
        positive_vs_passive_lower=comparisons["vs_passive"]["lower"] > 0,
        positive_at_common_margin=bool(changes["common_margin"]["delta"] > 0),
        positive_at_25_bp=stress is not None and bool(stress > 0),
    )
    return dict(
        validation=v,
        report=r,
        comparisons=comparisons,
        baseline_at_gte_margin=pair_at_shared[0],
        passive=dict(exposure=exposure, net=passive.sum()),
        gate={"pass": all(criteria.values()), "criteria": criteria},
    ), changes


def _pilot_reference(directory):
    metrics = pd.read_csv(directory / "metrics.csv", index_col=0)
    diagnostics = json.loads((directory / "diagnostics.json").read_bytes())
    pair = json.loads((directory / "placement.json").read_bytes())["direct_pair"]
    models = {}
    for model, alias in [
        ("gte", "shared"),
        ("baseline", "pair"),
        ("direct", "pricing"),
        ("pair_direct", None),
        ("plain", "plain"),
        ("zero", "zero"),
    ]:
        row = pair if alias is None else metrics.loc[alias].to_dict()
        models[model] = row | dict(
            mse_bp2=row["mse"] * 1e8, hit=None if pd.isna(row["hit"]) else row["hit"]
        )
    return dict(
        models=models,
        delta_bp2=diagnostics["delta_bp2"],
        interval=diagnostics["intervals"]["24"],
        folds=pd.read_csv(directory / "folds.csv", index_col=0).to_dict("records"),
    )


def audit(actual, reference):
    """Compare the independently generated subset to reported aggregate fields."""
    maxima = {}
    mismatches = []
    count = 0

    def compare(value, expected, key):
        nonlocal count
        if isinstance(value, dict):
            for k, v in value.items():
                compare(v, expected[k], f"{key}.{k}")
            return
        if isinstance(value, list):
            for i, (v, ref) in enumerate(zip(value, expected, strict=True)):
                compare(v, ref, f"{key}[{i}]")
            return
        count += 1
        if isinstance(value, (float, np.floating)) and expected is not None:
            kind = (
                "mse_bp2"
                if "bp2" in key or "interval[" in key
                else "turnover"
                if key.endswith(".turnover")
                else "net"
                if key.endswith(".net")
                else "other"
            )
            tolerance = {"mse_bp2": 1e-6, "turnover": 1e-8}.get(kind, 1e-9)
            error = abs(value - expected)
            maxima[kind] = max(error, maxima.get(kind, 0.0))
            matched = error <= tolerance
        else:
            matched = value == expected
        if not matched:
            mismatches.append({"field": key, "computed": value, "benchmark": expected})

    compare(actual, reference, "results")
    return dict(checked=count, max_abs_error=maxima, mismatches=mismatches)


def run(root=ROOT):
    raw = root / "data/raw"
    original = panel(root / "data/pilot", "2026-12-01", "2026-12-29")
    later = panel(raw / "validation", "2025-01-01", "2026-12-01")
    one, clock1 = forecast(inputs(original, PILOT, True), original.kraken, True)
    six, clock6 = forecast(inputs(later, FOLLOW, False), later.coinbase, False)
    pilot = pilot_result(one)
    omitted = pilot.pop("leave_one_hour_out")
    follow, changes = follow_result(six)

    # Benchmark access begins here. No pointwise prediction or return is read.
    bench = root / "benchmarks"
    ref = json.loads((bench / "validation/report.json").read_bytes())
    manifest = json.loads((root / "data/pilot/manifest.json").read_bytes())
    for path, expected in [
        (root / "data/pilot/bars.csv", manifest["bars_sha256"]),
        (raw / "validation/bars.csv", ref["panel_sha256"]),
    ]:
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Benchmark used a different panel for {path}")
    checks = dict(
        pilot=audit(pilot, _pilot_reference(bench)), followup=audit(follow, ref)
    )
    return dict(
        checks=checks,
        clocks=dict(pilot=clock1, followup=clock6),
        pilot=pilot,
        followup=follow,
        trade_changes=changes,
        leave_one_hour_out=omitted,
        note="Small numerical differences can arise from entropy identities, direct log-gap "
        "adjustments, linear solvers, and BTC-unit accounting. The omission diagnostic "
        "sets one eligible pilot decision flat without refitting.",
    )


if __name__ == "__main__":
    report = run()
    print(json.dumps(report, indent=2, allow_nan=False))
    if any(row["mismatches"] for row in report["checks"].values()):
        raise SystemExit("Replication outside tolerance")
