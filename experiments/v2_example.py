"""Offline demonstration with artificial receipts and a simulated observation clock.

This single-process CLI redirects input and output directories, sets a simulated epoch
and uses local test doubles for the clock and collection interface.
The method, duration rule and analysis files come from the current checkout.
"""

from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from experiments import public_check, v2_report
from experiments import v2_rehearsal as simulated
from experiments import v2_study as runner

NAME = "simulation"
START = 1_600_000_000
SECOND = 10**9
DESCRIPTION = (
    "Synthetic BTC/USD demonstration. No market observations or orders.\n"
    "All dates are simulated. Files and digests are for pipeline testing only.\n"
)
RESOURCES = (
    "experiments/public_check.py",
    "experiments/v2_rehearsal.py",
    "experiments/v2_report.py",
    "experiments/v2_example.py",
    "docs/v2-runbook.md",
    "docs/public-check.md",
)


def _setup(home):
    for path in (runner.PRIVATE, runner.REPORT):
        if home.is_relative_to(path.resolve()):
            raise ValueError("Keep this example separate from study files")
    home.mkdir(mode=0o700)
    (home / "SYNTHETIC_ONLY").write_text(DESCRIPTION, encoding="utf-8")
    for name in (*runner.LOCK_FILES, *RESOURCES):
        destination = home / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(runner.ROOT / name, destination)
    (home / "synthetic-fixtures").mkdir(mode=0o700)


def _produce(home):
    """Replace the local runner's recorder with a deterministic offline source."""
    home = home.absolute()
    if home.is_symlink():
        raise ValueError("Use a new output directory")
    home = home.resolve()
    _setup(home)
    tapes = home / "synthetic-fixtures"
    directory = home / "benchmarks" / "v2"
    development = "simulation_dev"
    final = "simulation_eval"
    times = iter((START + 10_000_000, START + 20_000_000, START + 40_000_000))

    def next_time():
        try:
            return next(times) * SECOND
        except StopIteration as exc:
            raise ValueError("Unexpected simulated clock call") from exc

    def offline(name, seconds, folder):
        if name != final or folder != tapes:
            raise ValueError("Unexpected simulated collector path")
        with patch.object(simulated, "EPOCH", (START + 30_000_000) * SECOND):
            simulated.write_tape(runner.tape(name), seconds, 7311)
        return {venue: {"book": seconds} for venue in runner.panel.VENUES}

    with ExitStack() as stack:
        stack.enter_context(patch.object(runner, "PRIVATE", tapes))
        stack.enter_context(patch.object(runner, "REPORT", directory))
        stack.enter_context(
            patch.object(runner, "time", SimpleNamespace(time_ns=next_time))
        )
        stack.enter_context(
            patch.object(runner, "stream", SimpleNamespace(record=offline))
        )
        with patch.object(simulated, "EPOCH", START * SECOND):
            simulated.write_tape(
                runner.tape(development), runner.study.DEVELOPMENT, 7310
            )
        runner.prepare(NAME, development, final, recorder=Path(simulated.__file__))
        runner.collect(NAME)
        runner.score_run(NAME)
    status = public_check.check(NAME, root=home)
    rendered = v2_report.render(NAME, root=home, expected=status["report_sha256"])
    (directory / NAME / "README.md").write_bytes(rendered.encode("utf-8"))
    return {"kind": "artificial", **status}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--keep",
        type=Path,
        help="New directory below an existing parent for the complete demo",
    )
    args = parser.parse_args()
    try:
        if args.keep is not None:
            status = _produce(args.keep)
        else:
            with tempfile.TemporaryDirectory() as directory:
                status = _produce(Path(directory) / "demo")
    except (KeyError, ValueError, TypeError, OSError, ArithmeticError) as error:
        parser.error(str(error))
    print(json.dumps(status, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
