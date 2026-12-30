"""Compare replay artifacts with a saved baseline, allowing numerical noise."""

import json
import math
import sys
from pathlib import Path

import pandas as pd


def compare_json(actual, expected, path):
    if isinstance(expected, dict):
        if not isinstance(actual, dict) or actual.keys() != expected.keys():
            raise ValueError(f"Different fields at {path}")
        for key, value in expected.items():
            compare_json(actual[key], value, f"{path}.{key}")
    elif isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            raise ValueError(f"Different list at {path}")
        for i, value in enumerate(expected):
            compare_json(actual[i], value, f"{path}[{i}]")
    elif isinstance(expected, float):
        if not math.isclose(actual, expected, rel_tol=1e-7, abs_tol=1e-8):
            raise ValueError(f"{path}: {actual} vs {expected}")
    elif actual != expected:
        raise ValueError(f"{path}: {actual} vs {expected}")


def compare(actual, expected):
    names = {p.name for p in expected.iterdir() if p.is_file()}
    generated = {p.name for p in actual.iterdir() if p.is_file()}
    aggregates = {
        "diagnostics.json",
        "folds.csv",
        "metrics.csv",
        "placement.json",
        "posthoc.json",
        "report.md",
        "sensitivity.csv",
    }
    complete = aggregates | {"predictions.csv", "features.csv", "curves.csv"}
    if names not in (aggregates, complete) or generated != complete:
        raise ValueError("Missing or extra benchmark artifacts")
    for name in sorted(names):
        a, b = actual / name, expected / name
        if a.suffix == ".csv":
            pd.testing.assert_frame_equal(
                pd.read_csv(a), pd.read_csv(b), rtol=1e-7, atol=1e-8
            )
        elif a.suffix == ".json":
            compare_json(json.loads(a.read_bytes()), json.loads(b.read_bytes()), name)
        elif a.read_bytes() != b.read_bytes():
            raise ValueError(f"Report changed: {name}")
    print(f"Matched {len(names)} artifacts")


if __name__ == "__main__":
    compare(Path("benchmarks"), Path(sys.argv[1]))
