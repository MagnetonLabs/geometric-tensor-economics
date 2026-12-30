"""Post-design diagnostics of observability. No new forecast or execution rule.

The development path uses the sealed primary run. Evaluation requires a
closed, scored and verified campaign before the recording can be opened.
Only aggregate summaries are returned. No recorded dollar price is exported.
"""

from __future__ import annotations

import argparse
import json
from itertools import combinations
from math import ceil, sqrt
from statistics import NormalDist

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from experiments import public_check
from experiments import v2_study as campaign
from gte_ade.v2 import panel, replay, statistics, study

VENUES = panel.VENUES
SECOND = replay.SECOND


def _require(cond, why):
    if not cond:
        raise ValueError(why)


def _frames(tape, limit, availability):
    """Tally each venue separately before the panel collapses all three."""
    parts = 0
    reset = set()
    for frame in replay.frames(tape):
        if len(availability) < limit:
            parts += 1
            reset.update(v for v in VENUES if frame.activity[v].get("gaps", 0))
            if frame.mono_ns % SECOND == 0:

                def usable(v):
                    book = frame.books.get(v)
                    return bool(
                        availability
                        and parts == 4
                        and v not in reset
                        and book
                        and min(len(book["bids"]), len(book["asks"])) >= 10
                        and 0 <= frame.mono_ns - book["mono_ns"] <= SECOND
                        and book.get("exchange_ns") is not None
                        and abs(frame.utc_ns - book["exchange_ns"]) <= 2 * SECOND
                    )

                availability.append([usable(v) for v in VENUES])
                reset.clear()
                parts = 0
        yield frame


def _summary(x):
    v = np.asarray(x, float)
    _require(v.ndim == 1 and np.isfinite(v).all(), "Undefined summary input")
    a, b, c = (
        (float(k) for k in np.quantile(v, [0.05, 0.5, 0.95], method="linear"))
        if len(v)
        else (None,) * 3
    )
    return dict(n=len(v), mean=float(v.mean()) if len(v) else None, p05=a, p50=b, p95=c)


def _median(levels):
    """Split one unit evenly among venues at the observed median."""
    x = np.asarray(levels, float)
    _require(
        x.ndim == 2 and x.shape[1] == 3 and np.isfinite(x).all(), "Missing input quote"
    )
    n = len(x)
    at_center = x == np.median(x, axis=1)[:, None]
    multiplicity = at_center.sum(axis=1)
    weights = at_center / multiplicity[:, None]
    return dict(
        n=n,
        ties=int((multiplicity > 1).sum()),
        unique={
            venue: int((at_center[:, i] & (multiplicity == 1)).sum())
            for i, venue in enumerate(VENUES)
        },
        share={
            venue: float(weights[:, i].mean()) if n else None
            for i, venue in enumerate(VENUES)
        },
    )


def _horizon(data, valid, eligible, h):
    n = len(data)
    available = np.zeros((n, len(VENUES)), bool)
    available[:-h] = sliding_window_view(valid, h + 1, axis=0).all(axis=-1)
    marked = available.all(axis=1) & eligible
    at_end = np.arange(n) >= n - h
    broken = eligible & ~at_end & ~marked
    for target in panel.TARGETS:
        labels = np.isfinite(data.outcome(target, h))
        _require(
            np.array_equal(marked, labels & eligible), "Mismatched path eligibility"
        )
    variation = data.base[[f"variation{i}" for i in range(3)]].to_numpy().sum(axis=1)
    buckets = {}
    for missing in ~available[broken]:
        group = "+".join(v for v, bad in zip(VENUES, missing, strict=True) if bad)
        buckets[group] = buckets.get(group, 0) + 1
    t = np.flatnonzero(marked)
    x = data.levels[t]
    y = data.levels[t + h]
    here = np.median(x, axis=1)
    later = np.median(y, axis=1)
    different = ~((x == here[:, None]) & (y == later[:, None])).any(axis=1)
    return dict(
        inputs=int(eligible.sum()),
        matched=len(t),
        beyond_end=int((eligible & at_end).sum()),
        interrupted=int(broken.sum()),
        interrupted_by=buckets,
        coinbase_path_intact_but_excluded=int((broken & available[:, 0]).sum()),
        variation_bp={
            "matched": _summary(variation[marked]),
            "interrupted": _summary(variation[broken]),
        },
        initial_median=_median(x),
        endpoint_median=_median(y),
        disjoint_median_venues=int(different.sum()),
        flat_median=int((here == later).sum()),
    )


def measurements(data, valid, start=0):
    _require(
        valid.shape == (len(data), 3)
        and valid.dtype == bool
        and 0 <= start < len(data),
        "Invalid venue calendar",
    )
    _require(
        np.array_equal(valid.all(axis=1), np.isfinite(data.levels).all(axis=1)),
        "Venue marks disagree",
    )
    eligible = np.isfinite(data.base.to_numpy()).all(axis=1)
    eligible[:start] = False
    x = data.levels[eligible]
    return dict(
        start_index=start,
        median=_median(x),
        basis_bp={
            f"{VENUES[i]}_minus_{VENUES[j]}": _summary(x[:, i] - x[:, j])
            for i, j in combinations(range(3), 2)
        },
        horizons={str(h): _horizon(data, valid, eligible, h) for h in panel.HORIZONS},
    )


def sensitivity(row, seconds, family):
    if row["status"] != "ok":
        return dict(status="unavailable")
    z = NormalDist()
    q = z.inv_cdf(row["power"]) - z.inv_cdf(row["alpha"] / (2 * family))
    variance = row["planning_variance"]
    mde = q * sqrt(variance / seconds)
    blocks = max(
        ceil(statistics.MIN_BLOCKS * row["full_blocks"] / row["active_blocks"]),
        ceil(ceil(variance * (q / row["effect"]) ** 2) / row["block"]),
    )
    return dict(
        status="ok",
        family=family,
        scheduled=seconds,
        required_seconds=blocks * row["block"],
        detectable_bp2=mde,
        # The registered effect is exactly 1% of the reference MSE.
        detectable_percent_of_reference=mde / row["effect"],
    )


def _triggers(data, folds):
    f = folds["coinbase", 5]
    second = f.second.to_numpy()
    _require(
        np.array_equal(second, np.arange(study.INITIAL, study.DEVELOPMENT)),
        "Unexpected validation slots",
    )
    spread = data.base.spread0.to_numpy()[second]
    scheduled = second % 10 == 0
    result = {}
    for k in study.ALL:
        q = f[k].to_numpy()
        ready = scheduled & np.isfinite(q) & np.isfinite(spread)
        # Independently apply the 22 bp hurdle in the frozen methods amendment.
        trigger = ready & (np.abs(q) > 22 + spread)
        v = q[ready]
        result[k] = dict(
            scheduled=int(scheduled.sum()),
            eligible=len(v),
            attempts=int(trigger.sum()),
            forecast_rms_bp=float(np.sqrt(np.mean(v * v))) if len(v) else None,
            maximum_absolute_bp=float(np.abs(v).max()) if len(v) else None,
        )
    return result


def audit(run, phase):
    if phase not in ("development", "evaluation"):
        raise ValueError("Unknown stage")
    out, seal = campaign._verify(run)
    dev = json.loads((out / "development.json").read_text())
    _require(
        campaign.digest_json(dev) == seal["development_result_sha256"],
        "Changed development file",
    )
    if phase == "development":
        tape = campaign.tape(seal["development"])
        quality = json.loads((out / "development-quality.json").read_text())
        _require(
            campaign.digest_json(quality) == seal["quality_sha256"],
            "Changed input summary",
        )
        n = study.DEVELOPMENT
    else:
        ok = public_check.check(run)
        _require(campaign.digest_json(seal) == ok["seal_sha256"], "Changed seal")
        quality = json.loads((out / "final-quality.json").read_text())
        result = json.loads((out / "report.json").read_text())
        _require(
            campaign.digest_json(result) == ok["report_sha256"]
            and campaign.digest_json(quality) == result["quality_sha256"],
            "Changed evaluation",
        )
        tape = campaign.tape(seal["final"])
        n = seal["seconds"]
    _require(campaign.digest(tape) == quality["sha256"], "Recording differs")
    grid = []
    data = panel.from_frames(_frames(tape, n, grid), limit=n)
    _require(
        len(grid) == len(data) == n and campaign.digest(tape) == quality["sha256"],
        "Recording changed or incomplete",
    )
    valid = np.asarray(grid, bool)
    for j, v in enumerate(VENUES):
        _require(
            int(valid[:, j].sum()) == quality["venues"][v]["coverage"]["valid_seconds"],
            "Mismatched per-venue coverage",
        )
    info = measurements(data, valid)
    _require(
        info["median"]["n"] == quality["coverage"]["six_mark_seconds"],
        "Mismatched input count",
    )
    output = dict(
        schema=1,
        run=run,
        stage=phase,
        seal_sha256=campaign.digest_json(seal),
        tape_sha256=quality["sha256"],
        scheduled=n,
        all_inputs=info,
        scope="Descriptive measurement diagnostics only. No parameter changes or new tests.",
    )
    if phase == "development":
        folds, _, fitted = campaign._fit(data)
        _require(
            campaign.digest_json(fitted) == seal["development_result_sha256"],
            "Development reconstruction differs",
        )
        window = measurements(data, valid, study.INITIAL)
        for h, a in window["horizons"].items():
            _require(
                a["matched"] == dev["pooled"]["consensus"][h]["n"],
                "Development coverage differs",
            )
        plan = dev["planning"]
        rows = {"combined": plan["primary"], **plan["information"]}
        power = {}
        for k, r in rows.items():
            family = 18 if k == "combined" else 5
            power[k] = {
                str(m): sensitivity(r, seal["seconds"], m) for m in (family, 23)
            }
            if r["status"] == "ok":
                _require(
                    power[k][str(family)]["required_seconds"] == r["required_seconds"],
                    "Power convention differs",
                )
        output.update(
            validation=window, power=power, trigger_diagnostics=_triggers(data, folds)
        )
    else:
        for h, x in info["horizons"].items():
            _require(x["matched"] == ok["scored"][h], "Reported score count differs")
        output.update(report_sha256=ok["report_sha256"])
    return output


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--run", required=True)
    cli.add_argument("--phase", required=True, choices=["development", "evaluation"])
    opts = cli.parse_args()
    result = audit(opts.run, opts.phase)
    print(json.dumps(result, sort_keys=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
