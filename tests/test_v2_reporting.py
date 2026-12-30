"""The reporting path can run to completion without market access."""

import json
import os
import subprocess
import sys
from shutil import copytree

import pytest

from experiments import public_check, v2_example, v2_report
from experiments import v2_study as runner


@pytest.fixture(scope="module")
def artificial(tmp_path_factory):
    home = tmp_path_factory.mktemp("example") / "sample"
    actual = (runner.PRIVATE, runner.REPORT, runner.time, runner.stream)
    with pytest.MonkeyPatch.context() as mp:

        def forbidden(*args, **kwargs):
            pytest.fail("Network recording attempted")

        mp.setattr(runner.stream, "record", forbidden)
        result = v2_example._produce(home)
    assert result["kind"] == "artificial"
    assert result["status"] == "consistent"
    assert (runner.PRIVATE, runner.REPORT, runner.time, runner.stream) == actual
    return home, result


def test_example_tables_and_identity(artificial):
    home, result = artificial
    folder = home / "benchmarks/v2/simulation"
    report = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    text = v2_report.render("simulation", root=home, expected=result["report_sha256"])
    assert (folder / "README.md").read_text(encoding="utf-8") == text
    assert "Synthetic pipeline demonstration" in text
    assert str(home) not in text and result["report_sha256"] in text
    assert set(v2_report.METHODS) == set(public_check.MODELS)
    for key, label in v2_report.METHODS.items():
        losses = [
            report["scores"][target][h][key]["mse_bp2"]
            for target in ("consensus", "coinbase")
            for h in ("1", "5", "30")
        ]
        assert (
            "| " + " | ".join([label, *(v2_report.number(x) for x in losses)]) + " |"
            in text
        )
    for k, label in v2_report.INFO.items():
        x = report["tests"]["120"]["joint"][k]
        assert (
            f"| {label} | {v2_report.effect(x['mean'])} | {v2_report.interval(x)} |"
            in text
        )
    assert (
        len(list((home / "synthetic-fixtures/simulation-forecasts").glob("*.csv"))) == 7
    )
    with pytest.raises(ValueError, match="digest mismatch"):
        v2_report.render("simulation", root=home, expected="f" * 64)


def test_isolated_example_check_without_site_packages(artificial, tmp_path):
    home, _ = artificial
    args = [
        sys.executable,
        "-S",
        "-m",
        "experiments.v2_report",
        "--run",
        "simulation",
        "--check",
    ]
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    response = subprocess.run(args, cwd=home, capture_output=True, text=True, env=env)
    assert response.returncode == 0, response.stderr
    assert "Matched published" in response.stdout
    # Keep the shared example intact while testing a modified output.
    clone = tmp_path / "modified"
    copytree(home, clone, ignore=lambda *_: ["synthetic-fixtures"])
    (clone / "benchmarks/v2/simulation/README.md").write_text("Edited interpretation")
    response = subprocess.run(args, cwd=clone, capture_output=True, text=True, env=env)
    assert response.returncode != 0 and "document differs" in response.stderr


def test_reject_unsafe_destinations(tmp_path, monkeypatch):
    empty = tmp_path / "keep"
    empty.mkdir()
    with pytest.raises(FileExistsError):
        v2_example._produce(empty)
    link = tmp_path / "alias"
    link.symlink_to(empty, target_is_directory=True)
    with pytest.raises(ValueError, match="new output"):
        v2_example._produce(link)
    for name in ("PRIVATE", "REPORT"):
        with monkeypatch.context() as mp:
            mp.setattr(runner, name, empty)
            with pytest.raises(ValueError, match="separate"):
                v2_example._produce(empty / "unsafe")
    assert not list(empty.iterdir())


def test_no_zero_ambiguity():
    assert v2_report.number(None) == "—" and v2_report.number(0) == "0"
    assert v2_report.effect(-0.000000099).startswith("-")
    assert v2_report.effect(0.000000099).startswith("+")
    assert v2_report.count(7201) == "7,201"
    with pytest.raises(ValueError):
        v2_report.number(False)
    with pytest.raises(ValueError):
        v2_report.table(["a"], [["injected|field"]])
    with pytest.raises(ValueError):
        v2_report.count(-1)
    with pytest.raises(ValueError, match="finite"):
        v2_report.number(float("inf"))
    with pytest.raises(ValueError, match="timestamp"):
        v2_report.when(10**32)


@pytest.mark.parametrize(
    "path, value",
    [
        ("dq.venues.coinbase.scores.quote_age_bounded.fraction", 1.01),
        ("dq.venues.coinbase.coverage.receipt_age_at_use_ms.p95", -0.5),
        ("fq.venues.bitstamp.coverage.receipt_age_at_use_ms.p95", 1001.0),
        ("fq.venues.kraken.book.unchanged", -1),
        ("fq.coverage.trade_seconds", 10**8),
        ("rep.volatility_threshold_bp", -0.1),
        ("rep.execution.arbitrage.10.gross_crosses", 10**8),
        ("rep.edge_diagnostics.5.0.1.avg_conditional_kl_nats", -0.01),
        ("rep.execution.direction.zero.by_fee_bp.10.sharpe", 1.0),
    ],
)
def test_diagnostic_boundaries(artificial, path, value):
    home, _ = artificial
    data = home / "benchmarks/v2/simulation"
    dq, fq, rep = (
        json.loads((data / name).read_text(encoding="utf-8"))
        for name in ("development-quality.json", "final-quality.json", "report.json")
    )
    where = {"dq": dq, "fq": fq, "rep": rep}
    *keys, field = path.split(".")
    for key in keys:
        where = where[key]
    where[field] = value
    with pytest.raises(ValueError):
        v2_report._display_checks(dq, fq, rep)


def test_shallow_book_never_reaches_a_campaign_report(tmp_path):
    import gzip

    from experiments import v2_rehearsal as simulated
    from gte_ade.v2 import replay

    tape = tmp_path / "toy.jsonl.gz"
    simulated.write_tape(tape, 10, 7311)
    with gzip.open(tape, "rt", encoding="utf-8") as f:
        lines = [json.loads(row) for row in f]
    next(item for item in lines if item["kind"] == "book")["asks"].pop()
    with gzip.open(tape, "wt", encoding="utf-8") as f:
        for row in lines:
            f.write(json.dumps(row) + "\n")
    with pytest.raises(ValueError, match="depth ten"):
        list(replay.frames(tape))


def test_public_report_cannot_display_unavailable_power_as_a_number():
    empty = dict(
        status="unavailable_reference",
        effect=7777,
        effective_n=4444,
        required_seconds=None,
    )
    dev = dict(
        planning=dict(primary=empty, information=dict.fromkeys(v2_report.INFO, empty))
    )
    g = dict(
        primary_shortfall_seconds=None,
        information_shortfall_seconds=dict.fromkeys(v2_report.INFO, None),
    )
    view = "\n".join(v2_report._power(dev, g))
    assert "7777" not in view and "4444" not in view and view.count("—") == 24


def test_example_handles_incompatible_clock(tmp_path, monkeypatch):
    def ask_time(*args, **kwargs):
        for _ in range(4):
            runner.time.time_ns()

    monkeypatch.setattr(runner, "prepare", ask_time)
    monkeypatch.setattr(v2_example.simulated, "write_tape", lambda *args: None)
    with pytest.raises(ValueError, match="clock call"):
        v2_example._produce(tmp_path / "example")
