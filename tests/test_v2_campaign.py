"""Exercise every campaign step with local generated tapes and a simulated calendar."""

from pathlib import Path

import pytest

from experiments import v2_rehearsal as rehearsal
from experiments import v2_study as runner
from gte_ade.v2 import study


def test_synthetic_campaign_lifecycle(monkeypatch, tmp_path):
    # A shortened final clock bounds test runtime. No production campaign changes.
    monkeypatch.setattr(study, "MAXIMUM", 1800)
    monkeypatch.setattr(study, "MINIMUM", 1800)
    monkeypatch.setattr(runner, "PRIVATE", tmp_path / "recordings")
    monkeypatch.setattr(runner, "REPORT", tmp_path / "summaries")
    runner.PRIVATE.mkdir(mode=0o700)
    rehearsal.write_tape(runner.tape("dev"), study.DEVELOPMENT, 7310)
    times = iter([1_610_000_000, 1_620_000_000, 1_640_000_000])

    class Time:
        @staticmethod
        def time_ns():
            return next(times) * 10**9

    monkeypatch.setattr(runner, "time", Time)

    def offline(name, seconds, folder):
        assert name == "eval" and seconds == 1805 and folder == runner.PRIVATE
        monkeypatch.setattr(rehearsal, "EPOCH", 1_630_000_000 * 10**9)
        rehearsal.write_tape(runner.tape(name), seconds, 7311)
        return {v: {"book": seconds} for v in study.VENUES}

    monkeypatch.setattr(runner.stream, "record", offline)
    seal = runner.prepare("test", "dev", "eval", recorder=Path(rehearsal.__file__))
    assert seal["development_recorder_sha256"] == runner.digest(rehearsal.__file__)
    assert seal["packages"]["numpy"] and seal["packages"]["scikit-learn"]
    with monkeypatch.context() as env:
        env.setattr(runner, "runtime", lambda: dict(seal["packages"], numpy="changed"))
        with pytest.raises(ValueError, match="package version"):
            runner._verify("test")
    with pytest.raises(FileNotFoundError, match="completed report"):
        runner.score_run("test", check=True)
    runner.collect("test")
    # Break once just before report creation, after both quality and export writes.
    real_write = runner.exclusive

    def broken_write(path, obj):
        if path.name == "report.json":
            raise OSError("test interruption")
        real_write(path, obj)

    with monkeypatch.context() as isolated:
        isolated.setattr(runner, "exclusive", broken_write)
        with pytest.raises(OSError, match="test interruption"):
            runner.score_run("test")
    report = runner.score_run("test")
    assert len(report["export_sha256"]) == 7
    assert report["verification"]["scores"] == 156
    assert report["verification"]["status"] == "matched"
    assert runner.score_run("test", check=True) == report
    with pytest.raises(FileExistsError):
        runner.score_run("test")
    with runner.tape("eval").open("ab") as stream:
        stream.write(b"corrupt")
    with pytest.raises(ValueError, match="modified final"):
        runner.score_run("test", check=True)


def test_reject_cross_checkout_import(monkeypatch, tmp_path):
    assert "src/gte_ade/__init__.py" in runner.code()
    monkeypatch.setattr(runner.study, "__file__", str(tmp_path / "study.py"))
    with pytest.raises(ValueError, match="not the sealed"):
        runner.code()
