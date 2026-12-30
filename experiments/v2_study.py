"""Collect no paid feeds. Prepare, record or evaluate one frozen information study."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import tempfile
import time
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

import numpy as np
import pandas as pd

from experiments.v2_reproduce import reconstruct, reconstruct_information
from gte_ade.v2 import panel, quality, stream, study
from gte_ade.v2.assessment import (
    assess,
    eligible_variation,
    high_threshold,
    passage_bins,
    probabilities,
)

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / "data/raw/v2"
REPORT = ROOT / "benchmarks/v2"
SERVICE = (
    "__init__",
    "assessment",
    "execution",
    "information",
    "panel",
    "predict",
    "quality",
    "replay",
    "statistics",
    "stream",
    "study",
    "value",
)
LOCK_FILES = (
    "pyproject.toml",
    "uv.lock",
    "experiments/v2_study.py",
    "experiments/v2_reproduce.py",
    "experiments/v2-protocol.md",
    "experiments/v2-amendment.md",
    "experiments/information-protocol.md",
    "docs/v2-execution.md",
    "docs/v2-math.md",
    "docs/v2-predict.md",
    "docs/v2-statistics.md",
    "src/gte_ade/__init__.py",
    *(f"src/gte_ade/v2/{s}.py" for s in SERVICE),
)


def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def digest_json(data):
    return hashlib.sha256(
        json.dumps(
            data, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def code():
    """Refuse stale installations or mixed source trees at the seal boundary."""
    for name in LOCK_FILES:
        if not name.endswith(".py"):
            continue
        module = name.removeprefix("src/").removesuffix(".py").replace("/", ".")
        module = module.removesuffix(".__init__")
        if module == "experiments.v2_study":
            module = __name__
        origin = getattr(sys.modules.get(module), "__file__", None)
        if not origin or Path(origin).resolve() != ROOT / name:
            raise ValueError(f"Loaded {module} is not the sealed source")
    return {name: digest(ROOT / name) for name in LOCK_FILES}


def runtime():
    """The packages actually imported for acquisition and scoring."""
    return {
        key: version(key)
        for key in (
            "numpy",
            "scipy",
            "scikit-learn",
            "pandas",
            "threadpoolctl",
            "websockets",
            "httpx",
        )
    }


def _name(name):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,65}", name):
        raise ValueError("Use an unused, short alphanumeric campaign name")
    return name


def tape(name):
    return PRIVATE / (_name(name) + ".jsonl.gz")


def exclusive(path, data):
    """Fail rather than overwriting any research record."""
    path.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / "record"
        staged.write_text(
            json.dumps(data, sort_keys=True, allow_nan=False, indent=2) + "\n"
        )
        os.link(staged, path)


def _evidence(path, data):
    """An interrupted evaluation may resume only on identical evidence."""
    try:
        exclusive(path, data)
    except FileExistsError:
        if path.is_symlink() or digest_json(
            json.loads(path.read_text())
        ) != digest_json(data):
            raise ValueError("Existing evidence differs from replay") from None


def _message(text):
    print(datetime.now(UTC).strftime("%FT%TZ"), text, file=sys.stderr, flush=True)


def _check_quality(source, n):
    if (
        source["scheduled_seconds"] != n
        or source["replay_integrity"] != "passed"
        or source["limit"] != n
    ):
        raise ValueError("Incomplete scheduled clock or failed replay")
    if not source["coverage"]["six_mark_seconds"]:
        raise ValueError("No complete forecast observations")
    for venue in panel.VENUES:
        v = source["venues"][venue]
        if not v["book"]["events"] or not v["trade"]["events"]:
            raise ValueError(f"No verified book or trade at {venue}")
        if v["trade"]["repeated_identity"] or v["trade"]["identity_conflict"]:
            raise ValueError(
                f"Resolve duplicate trade identities at {venue} before using the flow"
            )


def observe(path, n, out=None):
    _message(f"Checking provenance, clocks and duplicates for {n} seconds")
    source = quality.audit(path, limit=n)
    # Persist even a negative quality decision.
    if out is not None:
        _evidence(out, source)
    _check_quality(source, n)
    _message(
        "Verifying coverage against a second replay and building price-only and enriched inputs"
    )
    data = panel.replay(path, limit=n)
    if (
        len(data) != n
        or data.quality["observations"] != source["coverage"]["six_mark_seconds"]
        or data.quality["status"].get("ok", 0) != source["coverage"]["valid_seconds"]
        or digest(path) != source["sha256"]
    ):
        raise ValueError(
            "Mismatch between independent coverage and feature construction"
        )
    return data, source


def _fit(panel):
    _message(
        "Running the purged measurement ladder, matched controls and fixed V2 models"
    )
    dev, models, result = study.development(panel)
    result["redundancy"] = study.redundancy(panel)
    # The calibration state is a function of out-of-fold forecasts and marks only.
    result["calibration_sha256"] = hashlib.sha256(
        pd.concat(dev.values()).to_csv(index=False).encode()
    ).hexdigest()
    return dev, models, result


def prepare(run, development, final, *, recorder=None):
    out = REPORT / _name(run)
    if _name(development) == _name(final) or tape(final).exists():
        raise ValueError("Require a completely new final recording")
    if out.exists():
        raise FileExistsError("Use a new run name. Preserve previous evidence.")
    frozen = code()
    data, source = observe(
        tape(development), study.DEVELOPMENT, out / "development-quality.json"
    )
    _, _, result = _fit(data)
    exclusive(out / "development.json", result)
    for name, obj in (("development", result), ("development-quality", source)):
        if digest_json(json.loads((out / (name + ".json")).read_text())) != digest_json(
            obj
        ):
            raise ValueError("Development JSON changed on serialization")
    if code() != frozen or tape(final).exists():
        raise ValueError("Implementation or final file changed during preparation")
    lock = dict(
        schema=1,
        run=run,
        development=development,
        final=final,
        code=frozen,
        development_recorder_sha256=digest(recorder) if recorder else None,
        python=sys.version.split()[0],
        packages=runtime(),
        development_tape_sha256=source["sha256"],
        quality_sha256=digest_json(source),
        development_result_sha256=digest_json(result),
        fitted_sha256=digest_json(result["fitted"]),
        winners=result["winners"],
        calibration_sha256=result["calibration_sha256"],
        seconds=result["planning"]["seconds"],
        prepared_utc_ns=time.time_ns(),
    )
    if source["last_receipt_utc_ns"] >= lock["prepared_utc_ns"]:
        raise ValueError("Timing mismatch on development")
    exclusive(out / "seal.json", lock)
    _message(
        f"Sealed {digest_json(lock)} for {lock['seconds']} scheduled final seconds"
    )
    return lock


def _verify(run):
    out = REPORT / _name(run)
    lock = json.loads((out / "seal.json").read_text())
    if (
        lock["schema"] != 1
        or lock["run"] != run
        or lock["code"] != code()
        or lock["python"] != sys.version.split()[0]
        or lock["packages"] != runtime()
    ):
        raise ValueError(
            "Mismatch in campaign, analytical source, Python or package version"
        )
    source = json.loads((out / "development-quality.json").read_text())
    result = json.loads((out / "development.json").read_text())
    if (
        digest_json(source) != lock["quality_sha256"]
        or digest_json(result) != lock["development_result_sha256"]
        or lock["development_tape_sha256"] != digest(tape(lock["development"]))
    ):
        raise ValueError("Development source or report mismatch")
    if (
        result["planning"]["seconds"] != lock["seconds"]
        or result["winners"] != lock["winners"]
        or lock["fitted_sha256"] != digest_json(result["fitted"])
        or lock["calibration_sha256"] != result["calibration_sha256"]
    ):
        raise ValueError("Inconsistent study parameters")
    return out, lock


def collect(run):
    out, lock = _verify(run)
    receipt = dict(seal_sha256=digest_json(lock), requested_utc_ns=time.time_ns())
    if (
        receipt["requested_utc_ns"] <= lock["prepared_utc_ns"]
        or tape(lock["final"]).exists()
    ):
        raise ValueError("Final tape must start strictly after the seal")
    exclusive(out / "request.json", receipt)
    # The study clock begins at the first integer second after a receipt.
    # Five extra startup/closing seconds cannot enter the fixed forecast grid.
    stats = stream.record(lock["final"], lock["seconds"] + 5, PRIVATE)
    if any(not stats[v]["book"] for v in panel.VENUES):
        raise ValueError("Missing final book feed")
    acquisition = dict(
        seal_sha256=digest_json(lock),
        request_sha256=digest_json(receipt),
        final_tape_sha256=digest(tape(lock["final"])),
        closed_utc_ns=time.time_ns(),
    )
    exclusive(out / "recorded.json", acquisition)
    _message("Closed the new recording. No performance has been calculated.")


def _compare(x, y, key, error):
    if (
        x is None
        or y is None
        or key in {"n", "status", "p_raw", "p_holm", "significant", "improved"}
    ):
        if x != y:
            raise ValueError(f"Independent check failed for {key}: {x} vs {y}")
    else:
        if not math.isclose(x, y, abs_tol=1e-9, rel_tol=1e-10):
            raise ValueError(f"Independent calculation disagrees for {key}")
        error.append(abs(x - y))


def verify_predictions(path, full, winners, n):
    errors = []
    count = 0
    checked = set()
    expected = {
        (t, str(h), k) for t in panel.TARGETS for h in panel.HORIZONS for k in study.ALL
    }
    blocks = {"60", "120", "300"}
    summaries = {"factorial_bp2", "information_gain_bp2", "diagnostic_intervals"}
    scores = full.get("scores", {})
    if (
        set(scores) != set(panel.TARGETS)
        or any(set(v) != {str(h) for h in panel.HORIZONS} for v in scores.values())
        or any(set(m) != set(study.ALL) for v in scores.values() for m in v.values())
    ):
        raise ValueError("Incomplete or unexpected report score coverage")
    if set(full["tests"]) != blocks | summaries or any(
        set(full["tests"][k]) != {"engine", "information", "joint"} for k in blocks
    ):
        raise ValueError("Unexpected report comparison blocks or families")
    for block in (60, 120, 300):
        ordinary = reconstruct(path, winners, block=block)
        info = reconstruct_information(path, winners, block=block)
        seen = set()
        for r in (ordinary, info):
            for t, horizons in r["scores"].items():
                for horizon, models in horizons.items():
                    clock = r["clock"][t][horizon]
                    if clock["scheduled"] != n or clock["partial"]:
                        raise ValueError("Independent clock failed")
                    for name, fields in models.items():
                        case = (t, horizon, name)
                        if case in seen or case not in expected:
                            raise ValueError("Unexpected independent score")
                        for measure in ("mse_bp2", "n"):
                            _compare(
                                fields[measure],
                                full["scores"][t][horizon][name][measure],
                                measure,
                                errors,
                            )
                        seen.add(case)
        if seen != expected:
            raise ValueError("Incomplete independent score coverage")
        checked.update(seen)
        for label, values in (
            ("engine", ordinary["contrasts"]),
            ("information", info["contrasts"]),
            ("joint", info["joint"]),
        ):
            ref = full["tests"][str(block)][label]
            if set(values) != set(ref):
                raise ValueError("Different comparisons")
            for name, row in values.items():
                for key in (
                    "n",
                    "mean",
                    "lower",
                    "upper",
                    "p_raw",
                    "p_holm",
                    "significant",
                    "improved",
                    "status",
                ):
                    _compare(ref[name][key], row[key], key, errors)
                count += 1
    return dict(
        scores=len(checked),
        comparisons_including_joint_and_sensitivity=count,
        status="matched",
        max_abs_discrepancy=max(errors, default=None),
        abs_tol=1e-9,
        rel_tol=1e-10,
        exact_p_values=True,
        scope="Held-out pooled n and MSE, engine, information and joint contrasts",
        not_reconstructed_from_predictions=[
            "calibration",
            "reversal",
            "passage",
            "regimes",
            "execution",
            "gating",
            "factorial_bp2",
            "information_gain_bp2",
            "diagnostic_intervals",
            "law_diagnostics",
            "feature_inputs",
            "fitted_models",
        ],
    )


def _write_private(path, df):
    with open(path, "x", opener=lambda f, flags: os.open(f, flags, 0o600)) as handle:
        df.to_csv(handle, index=False)


def _export(dest, frames, dev):
    dest.mkdir(exist_ok=False, parents=True, mode=0o700)
    tab = pd.concat(frames.values(), ignore_index=True)
    _write_private(dest / "predictions.csv", tab)
    # Separate per-observation probabilistic forecasts stay private as well.
    cut = high_threshold(dev["consensus", 5])
    for (target, h), frame in frames.items():
        d = dev[target, h]
        extras = {"second": frame.second}
        for model in study.ALL:
            p, down, lo, hi = probabilities(d, frame, model)
            previous = frame.previous.to_numpy()
            extras.update(
                {
                    f"{model}_p_up": p,
                    f"{model}_p_reversal": np.where(
                        previous > 0, down, np.where(previous < 0, p, np.nan)
                    ),
                    f"{model}_lo": lo,
                    f"{model}_hi": hi,
                }
            )
        if h == 5:
            v = eligible_variation(frame)
            probabilities_by_regime = passage_bins(d, cut)[(v > cut).astype(int)]
            probabilities_by_regime[~np.isfinite(v)] = np.nan
            extras.update(
                {f"passage_{i}": probabilities_by_regime[:, i] for i in range(5)}
            )
        _write_private(dest / f"uncertainty-{target}-{h}.csv", pd.DataFrame(extras))
    return dest / "predictions.csv"


def _retain_forecasts(source, target):
    """Reuse a completed export after interruption, never amend its contents."""
    if target.is_symlink():
        raise ValueError("Refusing a symlinked forecast destination")
    if not target.exists():
        source.rename(target)
        return
    if not target.is_dir() or {p.name for p in source.iterdir()} != {
        p.name for p in target.iterdir()
    }:
        raise ValueError("Unexpected private forecast destination")
    for p in source.iterdir():
        old = target / p.name
        if old.is_symlink() or not old.is_file() or digest(old) != digest(p):
            raise ValueError("Existing private forecasts differ from replay")


def score_run(run, check=False):
    out, seal = _verify(run)
    if (out / "report.json").exists() and not check:
        raise FileExistsError(
            "The run has a completed report. Use reproduce to verify it."
        )
    if check and not all(
        (out / p).is_file() for p in ("report.json", "final-quality.json")
    ):
        raise FileNotFoundError(
            "Reproduction needs the completed report and quality record"
        )
    request = json.loads((out / "request.json").read_text())
    receipt = json.loads((out / "recorded.json").read_text())
    final_path = tape(seal["final"])
    if (
        request["seal_sha256"] != digest_json(seal)
        or receipt["seal_sha256"] != digest_json(seal)
        or receipt["request_sha256"] != digest_json(request)
    ):
        raise ValueError("Broken recording receipt chain")
    if (
        receipt["final_tape_sha256"] == seal["development_tape_sha256"]
        or digest(final_path) != receipt["final_tape_sha256"]
    ):
        raise ValueError("Non-distinct or modified final recording")
    data, source = observe(tape(seal["development"]), study.DEVELOPMENT)
    dev, models, result = _fit(data)
    if (
        digest_json(source) != seal["quality_sha256"]
        or digest_json(result) != seal["development_result_sha256"]
    ):
        raise ValueError("Could not reproduce sealed development state")
    final, quality_report = observe(
        final_path, seal["seconds"], None if check else out / "final-quality.json"
    )
    if (
        not source["last_receipt_utc_ns"]
        < seal["prepared_utc_ns"]
        < request["requested_utc_ns"]
        <= quality_report["first_receipt_utc_ns"]
        < quality_report["last_receipt_utc_ns"]
        <= receipt["closed_utc_ns"]
    ):
        raise ValueError("Chronology violation across sessions")
    if quality_report["sha256"] != receipt["final_tape_sha256"]:
        raise ValueError("Final input changed")
    _message("Scoring fixed estimators on the separate evaluation clock")
    frames, edges = study.evaluate(final, models)
    if any(m.metadata() != result["fitted"][str(h)] for h, m in models.items()):
        raise ValueError("Fitted state changed on final data")
    full = assess(final, dev, frames, edges, result)
    full.update(
        schema=1,
        quality=final.quality,
        quality_sha256=digest_json(quality_report),
        seal_sha256=digest_json(seal),
        receipt_sha256=digest_json(receipt),
        redundancy=study.redundancy(final),
    )
    with tempfile.TemporaryDirectory(dir=PRIVATE) as tmp:
        path = _export(Path(tmp) / "scores", frames, dev)
        full["forecast_sha256"] = digest(path)
        full["export_sha256"] = {
            f.name: digest(f) for f in sorted(path.parent.iterdir())
        }
        _message(
            "Reconstructing pooled MSEs and the 18, 5 and 23 contrast families from the export"
        )
        full["verification"] = verify_predictions(
            path, full, seal["winners"], len(final)
        )
        if code() != seal["code"]:
            raise ValueError("Locked files changed during replay")
        if check:
            expected = json.loads((out / "report.json").read_text())
            # A clean replay may have only the source recordings. If the
            # earlier export exists, require every retained byte to agree too.
            target = PRIVATE / (run + "-forecasts")
            if target.exists() or target.is_symlink():
                _retain_forecasts(path.parent, target)
            if (
                digest_json(expected) != digest_json(full)
                or digest_json(json.loads((out / "final-quality.json").read_text()))
                != full["quality_sha256"]
            ):
                raise ValueError("Independent rerun differs from published report")
        else:
            _retain_forecasts(path.parent, PRIVATE / (run + "-forecasts"))
            exclusive(out / "report.json", full)
    _message(f"Verified report digest {digest_json(full)}")
    return full


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("operation", choices=["prepare", "collect", "score", "reproduce"])
    p.add_argument("--run", required=True)
    p.add_argument("--development", default="development")
    p.add_argument("--final", default="holdout")
    p.add_argument("--development-recorder", type=Path)
    args = p.parse_args()
    if args.operation == "prepare":
        prepare(
            args.run, args.development, args.final, recorder=args.development_recorder
        )
    elif args.operation == "collect":
        collect(args.run)
    else:
        score_run(args.run, args.operation == "reproduce")


if __name__ == "__main__":
    main()
