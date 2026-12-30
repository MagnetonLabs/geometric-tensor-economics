"""Reconcile public measurement denominators without opening any private records.

This is an arithmetic check of the development and two-delivery diagnostics.
It neither checks market truth nor recomputes exposures from private receipts.
"""

import json
import math
from pathlib import Path

from experiments import median_summary
from experiments import public_check as check

DEV = Path("benchmarks/v2/first")
PATHS = Path("benchmarks/overlap")
CLOCK_NAMES = ("common", "interrupted_peers_only", "coinbase_observable")
DEADLINES = ("0", "250", "1000", "5000", "30000")


def _partition(row, base, reference):
    original, peers, union = (row[name] for name in CLOCK_NAMES)
    check._check(row, scheduled=base["scheduled"], eligible=base["predicted"])
    check._check(original, n=base["n"], mse_bp2=base["mse_bp2"])
    check._check(
        reference,
        inputs=row["eligible"],
        matched=original["n"],
        beyond_end=check._int(row["past_end"]),
        coinbase_path_intact_but_excluded=check._int(peers["n"]),
        interrupted=peers["n"] + check._int(row["interrupted_coinbase"]),
    )
    check._check(
        row,
        eligible=check._int(union["n"], 1)
        + row["past_end"]
        + row["interrupted_coinbase"],
    )
    for part in (original, peers, union):
        n = check._int(part["n"])
        check._check(part, n=sum(check._int(part[k]) for k in ("down", "flat", "up")))
        check._keys(part["mse_bp2"], check.MODELS)
        losses = list(part["mse_bp2"].values())
        if n:
            for value in losses:
                check._num(value, 0)
            delta = check._num(part["mean_abs_bp"], 0)
            check._require(
                delta**2 <= part["mse_bp2"]["zero"] + 1e-9, "Moment inequality"
            )
        else:
            check._require(
                all(v is None for v in losses + [part["mean_abs_bp"]]), "Empty group"
            )
    for key in ("n", "flat", "down", "up"):
        check._check(union, **{key: original[key] + peers[key]})
    pieces = (original, peers)
    check._check(
        union,
        mean_abs_bp=math.fsum(p["mean_abs_bp"] * p["n"] for p in pieces if p["n"])
        / union["n"],
        mse_bp2={k: check._pooled(pieces, k) for k in check.MODELS},
    )
    return {
        name: dict(
            n=p["n"],
            flat=p["flat"],
            mean_abs_bp=p["mean_abs_bp"],
            depth_gain_bp2=(p["mse_bp2"]["A"] - p["mse_bp2"]["prices_depth"])
            if p["n"]
            else None,
        )
        for name, p in zip(CLOCK_NAMES, (*pieces, union), strict=True)
    }


def _deadline_table(rows, total):
    check._keys(rows, DEADLINES)
    before = total
    prior_only = [total, total]
    out = {}
    for lag in DEADLINES:
        r = rows[lag]
        n = check._int(r["eligible"], 0, before)
        check._check(r, censored=total - n)
        before = n
        only = [
            check._int(r[k], 0, prior_only[j])
            for j, k in enumerate(("websocket_only", "rest_only"))
        ]
        prior_only = only
        check._check(r, both=check._int(n - sum(only)))
        out[lag] = dict(eligible=n, both=r["both"], censored=total - n)
    return out


def _delivery(archive, timing):
    plan = archive["plan"]
    check._check(plan, pair="BTC-USD", seconds=180, period=3, trim=15)
    size = check._int(archive["overlap"]["both"], 1)
    check._check(
        timing,
        archive_sha256=check._sha(archive["archive_sha256"]),
        schema=1,
        seconds=plan["seconds"],
        pair=plan["pair"],
        trim_seconds=plan["trim"],
        start_utc=archive["start_utc"],
        both_interior=size,
    )
    a = timing["from_first_receipt_ms"]
    check._check(
        a["0"],
        websocket_only=check._int(archive["first_path"]["websocket"]),
        rest_only=check._int(archive["first_path"]["rest"]),
        both=check._int(archive["first_path"]["tied"]),
        eligible=size,
    )
    b = timing["by_first_seen_ms"]
    total = check._int(b["0"]["eligible"], 1)
    groups = dict(
        matched=_deadline_table(a, size),
        seen=_deadline_table(b, total),
        earlier=_deadline_table(timing["before_last_page_ms"], total),
    )
    for lag in DEADLINES:
        edge = timing["before_last_page_ms"][lag]
        for key in ("eligible", "websocket_only", "rest_only", "both"):
            check._require(edge[key] <= b[lag][key], "Later cutoff lost arrivals")
    check._int(timing["last_page_ns"], 0, plan["seconds"] * 10**9 - 1)
    final = check._int(
        timing["last_page_after_socket_within_second"],
        0,
        b["1000"]["both"] - groups["earlier"]["1000"]["both"],
    )
    ns = timing["elapsed_ns"]
    check._keys(ns, ("same_id", "missing", "different_price", "other_id_same_price"))
    duration = (plan["seconds"] - 2 * plan["trim"]) * 10**9
    check._require(sum(map(check._int, ns.values())) == duration, "Duration partition")
    known = check._int(duration - ns["missing"], 1)
    gap = timing["time_weighted_gap_bp_of_rest"]
    check._check(gap, observable_ns=known)
    maximum = check._num(gap["maximum"], 0)
    check._num(gap["mean"], 0, maximum)
    middle = check._num(gap["median"], 0, check._num(gap["p95"], 0, maximum))
    return dict(
        cohorts=groups,
        final_page_within_second=final,
        comparable_s=known / 1e9,
        different_s=ns["different_price"] / 1e9,
        median_bp=middle,
    )


def brief(root=check.ROOT, *, expected_seal_sha256=None):
    """Validate the quantities displayed in the static measurement explorer."""
    root = Path(root).resolve()
    with check._section("Development"):
        seal = check._read(root, DEV, "seal")
        if expected_seal_sha256 is not None:
            check._require(
                check._digest(seal) == check._sha(expected_seal_sha256),
                "Development seal changed during site generation",
            )
        check._check(seal, run="first", schema=1)
        check._require(
            not seal["development"].startswith("simulation_")
            and not (root / "SYNTHETIC_ONLY").exists(),
            "Synthetic rehearsal is separate",
        )
        dev = check._read(root, DEV, "development")
        check._check(seal, development_result_sha256=check._digest(dev))
        check._development(dev)
        reference = check._read(root, DEV, "development-measurement")
        diag = check._read(root, DEV, "development-clock")
        for source in (reference, diag):
            check._check(source, schema=1, run="first", seal_sha256=check._digest(seal))
        check._check(
            reference,
            stage="development",
            scheduled=dev["quality"]["scheduled"],
            tape_sha256=check._sha(seal["development_tape_sha256"]),
        )
        cohorts = {}
        for h in check.HORIZONS:
            cohorts[h] = _partition(
                diag["coinbase"][h],
                dev["pooled"]["coinbase"][h],
                reference["validation"]["horizons"][h],
            )
    with check._section("Median endpoints"):
        endpoints = median_summary.project(
            check._read(root, DEV, "development-bounds"),
            check._digest(seal),
            dev,
            reference,
        )
    with check._section("Delivery"):
        timing = _delivery(
            check._read(root, PATHS, "report"), check._read(root, PATHS, "deadlines")
        )
    return dict(
        scope="Descriptive controls only. No evaluation period is included.",
        endpoints=endpoints,
        selection=cohorts,
        delivery=timing,
    )


if __name__ == "__main__":
    print(json.dumps(brief(), indent=2, allow_nan=False, sort_keys=True))
