"""Check that a repeated study used the same fit on separate, later observations."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from datetime import UTC, datetime
from pathlib import Path

from experiments import public_check, v2_report

ROOT = Path(__file__).resolve().parents[1]
DECISIONS = (
    "original_gate",
    "jointly_supported_representation",
    "tensor_increment",
    "across_learner_families",
)
VARIES = {"run", "final", "prepared_utc_ns"}
NOTE = Path("experiments/v2-repeat.md")
SECOND = 10**9


def _identity(first, second):
    if (
        not all(
            isinstance(name, str) and public_check.NAME.fullmatch(name)
            for name in (first, second)
        )
        or first == second
    ):
        raise ValueError("Use two distinct campaign names")


def _same_design(left, right):
    # Canonical encoding keeps booleans, integers and floats distinct.
    constant_left = {k: v for k, v in left.items() if k not in VARIES}
    constant_right = {k: v for k, v in right.items() if k not in VARIES}
    if public_check._digest(constant_left) != public_check._digest(constant_right):
        raise ValueError("Repeat changes the design or fitted parameters")
    _identity(left["run"], right["run"])
    _identity(left["final"], right["final"])
    if (
        not all(
            type(x["prepared_utc_ns"]) is int and x["prepared_utc_ns"] > 0
            for x in (left, right)
        )
        or not left["prepared_utc_ns"] < right["prepared_utc_ns"]
    ):
        raise ValueError("Preparation order does not match the design")


def _verify_design(root, a, b, request, first, second):
    _same_design(a, b)
    folder = Path("benchmarks/v2") / second
    meta = public_check._read(root, folder, "design")
    note = public_check._file(root, NOTE)
    hashes = {first: public_check._digest(a), second: public_check._digest(b)}
    if (
        a["run"] != first
        or b["run"] != second
        or meta["seals"] != hashes
        or meta["note"] != NOTE.as_posix()
        or meta["note_sha256"] != hashlib.sha256(note.read_bytes()).hexdigest()
        or request["seal_sha256"] != hashes[first]
    ):
        raise ValueError("Repeat commitment differs from the methods, names or seals")
    if (
        type(meta["recorded_utc_ns"]) is not int
        or type(request["requested_utc_ns"]) is not int
        or not a["prepared_utc_ns"]
        < request["requested_utc_ns"]
        < b["prepared_utc_ns"]
        <= meta["recorded_utc_ns"]
    ):
        raise ValueError("Inconsistent commitment time")
    return meta


def design(first="first", second="second", *, root=ROOT):
    """Check the commitment without opening either evaluation or reading live stats."""
    root = Path(root).resolve()
    _identity(first, second)
    with public_check._section("repeat design"):
        base = Path("benchmarks/v2")
        a, b = (public_check._read(root, base / k, "seal") for k in (first, second))
        request = public_check._read(root, base / first, "request")
        meta = _verify_design(root, a, b, request, first, second)
        return dict(
            status="matching design",
            first=first,
            second=second,
            shared_fit_sha256=a["fitted_sha256"],
            note_sha256=meta["note_sha256"],
            scheduled_each=a["seconds"],
            scope="Commitment only. Evaluation records were not inspected.",
        )


def _timeline(a, b):
    """Inputs are verified receipt chains, not arbitrary user-supplied start times."""
    first, start_a, end_a, qa = a
    second, start_b, end_b, qb = b
    _same_design(first, second)
    if not (
        start_a["requested_utc_ns"]
        <= qa["first_receipt_utc_ns"]
        < second["prepared_utc_ns"]
        < qa["last_receipt_utc_ns"]
        <= end_a["closed_utc_ns"]
        < start_b["requested_utc_ns"]
        <= qb["first_receipt_utc_ns"]
        < qb["last_receipt_utc_ns"]
        <= end_b["closed_utc_ns"]
    ):
        raise ValueError(
            "Repeat was not sealed during the first acquisition or recordings overlap"
        )
    if qa["sha256"] == qb["sha256"]:
        raise ValueError("Reused evaluation tape")
    return qb["first_receipt_utc_ns"] - qa["last_receipt_utc_ns"]


def _read(root, run, expected):
    ok, seal, _, _, q, report = v2_report._load(root, run, expected)
    folder = Path("benchmarks/v2") / run
    start = public_check._read(root, folder, "request")
    end = public_check._read(root, folder, "recorded")
    if (
        public_check._digest(end) != report["receipt_sha256"]
        or public_check._digest(start) != end["request_sha256"]
    ):
        raise ValueError("Receipt changed during verification")
    return ok, (seal, start, end, q), report


def _direction(comparison):
    if not comparison["significant"]:
        return 0
    gain = comparison["mean"]
    return int(gain > 0) - int(gain < 0)


def _repeat(left, right):
    a, b = _direction(left), _direction(right)
    if not a or not b:
        return "unresolved"
    if a != b:
        return "reversed"
    return "positive" if a > 0 else "negative"


def _boundary_flags(joint):
    if len(joint) != 23:
        raise ValueError("Expected 23 joint contrasts")
    ranked = sorted(
        (r["p_raw"], key) for key, r in joint.items() if r["p_raw"] is not None
    )
    flags = {}
    for i, (p, key) in enumerate(ranked):
        critical = 0.05 / (23 - i)
        se = math.sqrt(critical * (1 - critical) / 4999)
        if abs(p - critical) <= 2 * se:
            flags[key] = dict(rank=i + 1, p_raw=p, critical=critical, monte_carlo_se=se)
    return flags


def _strata(report):
    rows = report["regimes"]["consensus"]["5"]
    counts = {k: rows[k]["n"] for k in ("low", "high")}
    total = sum(counts.values())
    return {k: dict(n=n, share=n / total if total else None) for k, n in counts.items()}


def _one(report, key):
    tests = report["tests"]["120"]
    r = tests["joint"][key]
    return dict(
        mean_bp2=r["mean"],
        pointwise=[r["lower"], r["upper"]],
        p_holm_5=tests["information"][key]["p_holm"],
        p_holm_23=r["p_holm"],
    )


def _handoff(closed, requested, first_receipt):
    """Timing diagnostic only. A missed handoff cannot create a new primary test."""
    # Fixed in step 2 of v2-repeat.md. Other study dates require a new protocol.
    deadline = int(datetime(2026, 12, 30, 15, 25, tzinfo=UTC).timestamp()) * SECOND
    hard = min(deadline, closed + 300 * SECOND)
    target_missed = requested - closed > 120 * SECOND
    request_late = requested > hard
    late_start = first_receipt > hard
    return dict(
        closure_to_request_ns=requested - closed,
        closure_to_first_receipt_ns=first_receipt - closed,
        deadline_utc_ns=hard,
        missed_target=target_missed,
        request_exceeded_hard_bound=request_late,
        startup_crossed_hard_bound=late_start and not request_late,
        delayed=target_missed or request_late or late_start,
        timing_status=(
            "outside planned repeat"
            if request_late
            else "delayed descriptive comparison"
            if late_start or target_missed
            else "within handoff target"
        ),
    )


def compare(
    first="first",
    second="second",
    *,
    root=ROOT,
    expected_first=None,
    expected_second=None,
):
    """A conjunction of fixed within-period decisions, without pooling p-values."""
    root = Path(root).resolve()
    _identity(first, second)
    with public_check._section("repeat"):
        a, ca, x = _read(root, first, expected_first)
        b, cb, y = _read(root, second, expected_second)
        commitment = _verify_design(root, ca[0], cb[0], ca[1], first, second)
        gap = _timeline(ca, cb)
        if commitment["recorded_utc_ns"] >= ca[3]["last_receipt_utc_ns"]:
            raise ValueError("Commitment must precede the end of the first acquisition")
        day = datetime.fromtimestamp(ca[1]["requested_utc_ns"] // SECOND, UTC)
        timing = _handoff(
            ca[2]["closed_utc_ns"],
            cb[1]["requested_utc_ns"],
            cb[3]["first_receipt_utc_ns"],
        )
        if timing["request_exceeded_hard_bound"]:
            raise ValueError(
                "Second request outside planned repeat. Inspect each period separately."
            )
        data = {}
        for k in v2_report.INFO:
            left = x["tests"]["120"]["joint"][k]
            right = y["tests"]["120"]["joint"][k]
            data[k] = dict(
                first=_one(x, k),
                second=_one(y, k),
                repeated=_repeat(left, right),
            )
        common = {k: x["gating"][k] and y["gating"][k] for k in DECISIONS}
        return dict(
            status="consistent",
            first=first,
            second=second,
            synthetic=(root / "SYNTHETIC_ONLY").is_file()
            or ca[0]["development"].startswith("simulation_"),
            first_report_sha256=a["report_sha256"],
            second_report_sha256=b["report_sha256"],
            shared_fit_sha256=ca[0]["fitted_sha256"],
            scheduled_each=a["scheduled"],
            **timing,
            last_to_first_receipt_ns=gap,
            crossed_utc_date=day.date()
            != datetime.fromtimestamp(
                cb[3]["last_receipt_utc_ns"] // SECOND, UTC
            ).date(),
            note_sha256=commitment["note_sha256"],
            volatility_five_seconds=dict(first=_strata(x), second=_strata(y)),
            monte_carlo_flags=dict(
                first=_boundary_flags(x["tests"]["120"]["joint"]),
                second=_boundary_flags(y["tests"]["120"]["joint"]),
            ),
            five_second_median=data,
            decisions={
                role: {k: r["gating"][k] for k in DECISIONS}
                for role, r in (("first", x), ("second", y))
            },
            criteria_met_in_both=common,
            scope="Two windows, shared training and receiver. Descriptive repetition only. No pooled test.",
        )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--first", default="first")
    p.add_argument("--second", default="second")
    p.add_argument("--expect-first")
    p.add_argument("--expect-second")
    p.add_argument("--design-only", action="store_true")
    args = p.parse_args()
    try:
        if args.design_only:
            if args.expect_first or args.expect_second:
                p.error("Report fingerprints require completed reports")
            out = design(args.first, args.second)
        else:
            out = compare(
                args.first,
                args.second,
                expected_first=args.expect_first,
                expected_second=args.expect_second,
            )
    except (ValueError, OSError, TypeError, ArithmeticError, KeyError) as error:
        p.error(str(error))
    print(json.dumps(out, allow_nan=False, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
