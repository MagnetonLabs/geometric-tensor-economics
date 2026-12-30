"""Reconstruct the private follow-up panel and evaluate the fixed research rules."""

import hashlib
import json
from pathlib import Path

import pandas as pd

from gte_ade.discovery import build_features, forecast
from gte_ade.validation_data import verify

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/raw/validation"
DIGEST = "ef0ecd3291d65a9b6e96436ecd0f7c6ece76735f7ef9a84fdb05c41cddee59e6"


def training_panel():
    if hashlib.sha256((DATA / "bars.csv").read_bytes()).hexdigest() != DIGEST:
        raise ValueError("Input differs from the archived validation panel")
    return verify(DATA)


def run():
    frame = training_panel()
    x = build_features(frame)
    decisions = forecast(x, frame.coinbase, pd.Timestamp("2026-01-01", tz="UTC"))
    decisions.to_csv(DATA / "decisions.csv")
    from gte_ade.evaluation import evaluate

    result = evaluate(decisions, frame.coinbase)
    result["panel_sha256"] = DIGEST
    output = ROOT / "benchmarks" / "validation"
    output.mkdir(parents=True, exist_ok=True)
    (output / "report.json").write_text(json.dumps(result, allow_nan=False, indent=2) + "\n")
    print(result["gate"])


if __name__ == "__main__":
    run()
