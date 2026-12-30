"""Execute the locked industry protocol offline. Write aggregate statistics only."""

import hashlib
import json
from pathlib import Path

from gte_ade.industries import evaluate
from gte_ade.industries_data import DEFAULT_ZIP, URL, load

ROOT = Path(__file__).resolve().parents[1]
DIGEST = "0c26ec29d943a559afe70205947e7053ab5d97687c808dea7da5fb0958c76d08"


def run():
    path = ROOT / DEFAULT_ZIP
    if hashlib.sha256(path.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("Unexpected industry archive SHA-256")
    panel = load(path).loc["2000":"2025"]
    if len(panel) != 6539:
        raise ValueError("Unexpected industry session count")
    result = evaluate(panel)
    protocol = Path(__file__).with_name("industries-protocol.md")
    result["source"] = dict(
        url=URL,
        zip_sha256=DIGEST,
        protocol_sha256=hashlib.sha256(protocol.read_bytes()).hexdigest(),
    )
    report = ROOT / "benchmarks" / "industries" / "report.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print(result["gate"])


if __name__ == "__main__":
    run()
