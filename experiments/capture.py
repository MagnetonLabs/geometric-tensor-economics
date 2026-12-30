"""Collect consecutive quote decisions into a new local research tape."""

import argparse
import json
import os
import time
from pathlib import Path

from gte_ade.arbitrage import screen
from gte_ade.books import snapshot
from gte_ade.live_data import _now


def capture(path, samples):
    if not 1 <= samples <= 8640:
        raise ValueError("Require a bounded number of captures")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as output:
        start = time.monotonic()
        for i in range(samples):
            pause = start + 10 * i - time.monotonic()
            if pause > 0:
                time.sleep(pause)
            if pause < -3:
                item = {"index": i, "missed": _now().isoformat()}
            else:
                data = snapshot()
                decision = screen(data, _now())
                item = {
                    "index": i,
                    "books": data,
                    "decision": decision,
                    "recorded": _now().isoformat(),
                }
            output.write(json.dumps(item, allow_nan=False) + "\n")
            output.flush()
            os.fsync(output.fileno())
            if i == 0 or (i + 1) % 30 == 0 or i == samples - 1:
                print(
                    i + 1,
                    item.get("recorded", "missed"),
                    "targets",
                    len(item.get("decision", {}).get("forecasts", {})),
                    flush=True,
                )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=1)
    parser.add_argument(
        "--name", default=None, help="New filename stem inside data/raw/books"
    )
    args = parser.parse_args()
    name = args.name or _now().strftime("%Y%m%dT%H%M%S%fZ")
    if not name.replace("-", "").isalnum():
        parser.error("expected a simple filename stem")
    capture(Path("data/raw/books") / (name + ".jsonl"), args.samples)
