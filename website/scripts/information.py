"""Project verified, public campaign aggregates into the static reader."""

import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = Path("benchmarks/v2")
RUNS = ("first", "second")
sys.path.insert(0, str(ROOT))

from experiments import public_check, quality_brief, v2_repeat, v2_report  # noqa: E402


def present(run, name):
    path = ROOT / BASE / run / (name + ".json")
    if path.resolve() != path:
        raise ValueError("Unexpected aggregate link")
    try:
        path.stat()
    except FileNotFoundError:
        return False
    return True


def fields(row, names):
    return {name: row[name] for name in names.split()}


def read_study(run, seals):
    if not present(run, "report"):
        return None
    # An invalid report fails the build. It must never become a pending result.
    verified = json.loads(
        subprocess.check_output(
            [sys.executable, "-m", "experiments.public_check", "--run", run], cwd=ROOT
        )
    )
    if verified["status"] != "consistent" or verified["run"] != run:
        raise ValueError("Unexpected verification result")
    # Use the same checked snapshot as the Markdown report and bind it to
    # the CLI digest and the seal observed before either report was loaded.
    ok, seal, _, _, evaluation, data = v2_report._load(
        ROOT, run, verified["report_sha256"]
    )
    if ok != verified or public_check._digest(seals[run]) != ok["seal_sha256"]:
        raise ValueError("Aggregate changed during site generation")
    quality = data["quality"]
    start = datetime.fromtimestamp(quality["start_utc_ns"] // 10**9, UTC)
    # Export only the fields used on the page. Never embed the source documents.
    comparisons = {}
    for block in ("60", "120", "300"):
        tests = data["tests"][block]
        comparisons[block] = {}
        for key, row in tests["joint"].items():
            own = tests["information" if key in tests["information"] else "engine"]
            comparisons[block][key] = {
                **fields(row, "mean lower upper status p_raw p_holm significant"),
                "family_p": own[key]["p_holm"],
            }
    execution = data["execution"]
    scores = {
        target: {
            h: {k: fields(r, "mse_bp2 hit hit_n") for k, r in models.items()}
            for h, models in horizons.items()
        }
        for target, horizons in data["scores"].items()
    }
    return {
        **fields(verified, "report_sha256 scheduled eligible scored gating"),
        "start": start.strftime("%d %b %Y · %H:%M:%S UTC"),
        "valid": quality["status"]["ok"],
        "clocks": {
            name: {
                "age_ms": venue["coverage"]["receipt_age_at_use_ms"]["p95"],
                "bounded": venue["scores"]["quote_age_bounded"]["fraction"],
            }
            for name, venue in evaluation["venues"].items()
        },
        "winners": seal["winners"],
        "scores": scores,
        "tests": comparisons,
        "diagnostics": {
            key: fields(row, "mean lower upper")
            for key, row in data["tests"]["diagnostic_intervals"].items()
        },
        "paper": {
            key: {
                **fields(row, "attempts filled unfilled unresolved"),
                "net": row["usd"]["10"],
            }
            for key, row in execution["direction"].items()
            if key in ("A", "B", "C", "D", "linear", "gte")
        },
        "arbitrage": fields(
            execution["arbitrage"]["10"], "eligible committed full partial net_usd"
        ),
    }


def read_quality(seals, simulated):
    """A missing optional measurement stays absent. Reject a changed seal."""
    if simulated or "first" not in seals:
        return None
    for folder, names in (
        (
            quality_brief.DEV,
            (
                "development",
                "development-clock",
                "development-measurement",
                "development-bounds",
            ),
        ),
        (quality_brief.PATHS, ("report", "deadlines")),
    ):
        for name in names:
            path = ROOT / folder / (name + ".json")
            if path.resolve() != path:
                raise ValueError("Unexpected aggregate link")
            try:
                path.stat()
            except FileNotFoundError:
                return None
    return quality_brief.brief(
        ROOT, expected_seal_sha256=public_check._digest(seals["first"])
    )


def read_bundle():
    seals = {
        run: public_check._read(ROOT, BASE / run, "seal")
        for run in RUNS
        if present(run, "seal")
    }
    simulated = (ROOT / "SYNTHETIC_ONLY").is_file() or any(
        seal["development"].startswith("simulation_") for seal in seals.values()
    )
    design = None
    if len(seals) == 2:
        # This check needs only the two seals and the public design commitment,
        # methods note and first request. It never needs a live recording.
        design = v2_repeat.design(root=ROOT)
        commitment = public_check._read(ROOT, BASE / "second", "design")
        if commitment["seals"] != {
            run: public_check._digest(seal) for run, seal in seals.items()
        }:
            raise ValueError("Commitment changed during site generation")
        public_check._int(design["scheduled_each"], 1)
    studies = {run: read_study(run, seals) for run in RUNS}
    comparison = None
    if all(studies.values()):
        if design is None:
            raise ValueError("Missing repeat design")
        pair = v2_repeat.compare(
            root=ROOT,
            expected_first=studies["first"]["report_sha256"],
            expected_second=studies["second"]["report_sha256"],
        )
        if (
            pair["status"] != "consistent"
            or pair["synthetic"] != simulated
            or any(
                pair[k] != design[k]
                for k in ("shared_fit_sha256", "note_sha256", "scheduled_each")
            )
            or any(
                pair[run + "_report_sha256"] != studies[run]["report_sha256"]
                for run in RUNS
            )
        ):
            raise ValueError("Comparison and displayed evidence differ")
        comparison = {
            **fields(
                pair,
                "delayed timing_status crossed_utc_date volatility_five_seconds "
                "criteria_met_in_both monte_carlo_flags",
            ),
            "request_gap_s": pair["closure_to_request_ns"] / 1e9,
            "receipt_gap_s": pair["last_to_first_receipt_ns"] / 1e9,
            "signs": {
                key: row["repeated"] for key, row in pair["five_second_median"].items()
            },
        }
    return {
        "synthetic": simulated,
        "quality": read_quality(seals, simulated),
        "scheduled_each": design["scheduled_each"] if design else None,
        "studies": studies,
        "comparison": comparison,
    }


if __name__ == "__main__":
    print(json.dumps(read_bundle(), allow_nan=False, sort_keys=True))
