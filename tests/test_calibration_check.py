"""Constructed inputs only. The offline checker never imports the study."""

import csv
import hashlib
import json
import sys

import numpy as np
import pandas as pd
import pytest

from experiments import calibration_check as audit
from experiments.v2_study import _export
from gte_ade.v2 import assessment, study
from gte_ade.v2.panel import Panel


def _frames(n, shift=0, *, constant=False, sparse=False):
    # All signed moves are exact binary fractions. The table exercises
    # endpoint ties, flat runs, interruptions, reversals and all hit times.
    t = np.arange(n)
    gap = t % 7 == 0 if sparse else t % 75 == 0
    step = np.zeros(n)
    step[[9, 11, 14, 15, 20, 27, 39, 89, 91, 95]] = [
        -1,
        1,
        -0.5,
        -0.5,
        2,
        2,
        -1,
        -1,
        1,
        -2,
    ]
    level = 100000.0 + np.cumsum(step)
    columns = np.column_stack([level, level - 1, level + 1])
    columns[gap] = np.nan
    clocks = pd.DataFrame({"segment": np.cumsum(gap)})
    panel = Panel(pd.DataFrame(), pd.DataFrame(), columns, clocks, {}, {}, {})
    eligible = pd.Series(~gap).rolling(6).sum().to_numpy() == 6
    values = {}
    for target, h in audit.PANELS:
        frame = pd.DataFrame(
            {
                key: np.where(
                    eligible,
                    0.0 if key == "zero" else ((t + i + shift + h) % 9 - 4) / 4,
                    np.nan,
                )
                for i, key in enumerate(study.ALL)
            }
        )
        frame["second"] = t
        frame["horizon"] = h
        frame["target"] = target
        frame["y"] = panel.outcome(target, h)
        frame["previous"] = panel.moves(target)
        frame["variation"] = np.where(
            eligible, 0.0 if constant else (t + shift) % 5, np.nan
        )
        frame["passage"] = panel.first_passage(target)
        values[target, h] = frame
    return values


@pytest.fixture(scope="module")
def training():
    return _frames(118, 1)


def _bundle(tmp_path, dev, **options):
    # Use the existing export writer only on generated in-memory fixtures.
    n = 131
    frames = _frames(n, 2, **options)
    exports = tmp_path / "synthetic"
    _export(exports, frames, dev)
    digests = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in exports.iterdir()
    }
    threshold = assessment.high_threshold(dev["consensus", 5])
    scores, regimes, timing = {}, {}, {}
    for (target, h), frame in frames.items():
        calibration = dev[target, h]
        scores.setdefault(target, {})[str(h)] = {
            k: assessment.model_scores(calibration, frame, k) for k in study.ALL
        }
        regimes.setdefault(target, {})[str(h)] = assessment.regimes(frame, threshold)
        if h == 5:
            timing[target] = assessment.passage_score(calibration, frame, threshold)
    report = {
        "schema": 1,
        "quality": {
            "scheduled": n,
            "observations": int(frames["consensus", 5].linear.count()),
        },
        "forecast_sha256": digests["predictions.csv"],
        "export_sha256": digests,
        "volatility_threshold_bp": threshold,
        "scores": scores,
        "regimes": regimes,
        "time_to_movement": timing,
    }
    path = tmp_path / "synthetic.json"
    path.write_text(json.dumps(report, allow_nan=False))
    return path, exports


@pytest.fixture(scope="module")
def source(tmp_path_factory, training):
    return _bundle(tmp_path_factory.mktemp("calibration"), training)


@pytest.fixture
def files(tmp_path, source):
    report, folder = source
    dest = tmp_path / "csv"
    dest.mkdir()
    for f in folder.iterdir():
        (dest / f.name).write_bytes(f.read_bytes())
    path = tmp_path / "input.json"
    path.write_bytes(report.read_bytes())
    return path, dest


def _mutate(files, filename, change):
    path, folder = files
    csv_file = folder / filename
    with csv_file.open(newline="") as stream:
        reader = csv.DictReader(stream)
        rows = list(reader)
        fields = reader.fieldnames
    change(rows)
    with csv_file.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    # Repair the declared digests to force testing beyond the hash gate.
    report = json.loads(path.read_text())
    value = hashlib.sha256(csv_file.read_bytes()).hexdigest()
    report["export_sha256"][filename] = value
    if filename == "predictions.csv":
        report["forecast_sha256"] = value
    path.write_text(json.dumps(report, allow_nan=False))


def test_export_reconstruction_and_cli(files, monkeypatch, capsys):
    report, exports = files
    expected = json.loads(report.read_text())
    assert all(
        sum(
            expected["time_to_movement"]["consensus"][k]["observed"][j]
            for k in ("low", "high")
        )
        for j in range(5)
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["calibration_check", "--report", str(report), "--exports", str(exports)],
    )
    audit.main()
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "matched"
    assert result["eligible"] == 119
    assert result["scored"] == {"1": 117, "5": 109, "30": 59}
    assert result["model_scores"] == 156
    assert result["regime_losses"] == 312
    assert result["calibration_bins"] == 1560
    assert result["passage_groups"] == 4
    assert not result["unverified_passage_laws"]
    assert result["max_abs_discrepancy"] < 1e-12


@pytest.mark.parametrize(
    "position,reason", [(0, "first scheduled mark"), (-1, "outside the session")]
)
def test_forward_changes_reject_partial_start_and_missing_end(position, reason):
    changes = np.array([np.nan, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, np.nan])
    changes[position] = 0.1
    with pytest.raises(ValueError, match=reason):
        audit._paths({("consensus", 1): {"y": changes, "variation": np.ones(8)}})


def test_calibration_and_interval_endpoint_conventions():
    q = np.array([-0.5, 0.0, 0.25, 1.25])
    table = {
        "X": q,
        "previous": np.array([1.0, 0.0, -1.0, 1.0]),
        "y": np.array([-1.0, 0.0, 1.0, 0.0]),
    }
    extra = {
        "X_p_up": np.array([0.0, 0.1, 0.55, 1.0]),
        "X_p_reversal": np.array([1.0, np.nan, 0.55, 0.0]),
        "X_lo": q - 0.5,
        "X_hi": q + 0.75,
    }
    r = audit._score(table, extra, "X", np.ones(4, dtype=bool))
    assert (r["n"], r["ties"], r["hit_n"], r["hit"]) == (4, 2, 2, 1.0)
    assert r["mse_bp2"] == 2.375 / 4
    assert r["bias_bp"] == 0.25
    assert r["mae_bp"] == 0.625
    assert r["interval_width_bp"] == 1.25
    assert r["interval_coverage"] == 0.75
    assert r["brier"] == pytest.approx(0.303125)
    assert r["ece"] == pytest.approx(0.3875)
    assert r["reversal"]["n"] == 3
    assert r["reversal"]["brier"] == pytest.approx(0.0675)
    assert [x["n"] for x in r["calibration"]] == [1, 1, 0, 0, 0, 1, 0, 0, 0, 1]
    assert r["calibration"][2]["predicted"] is None


def test_missing_regime_and_unresolved_future(tmp_path, training):
    path, exports = _bundle(tmp_path, training, constant=True, sparse=True)
    report = json.loads(path.read_text())
    assert report["scores"]["consensus"]["1"]["linear"]["mse_bp2"] is None
    assert report["time_to_movement"]["consensus"]["low"]["observed"][-1] > 0
    result = audit.check(path, exports)
    assert result["unverified_passage_laws"] == ["consensus.high", "coinbase.high"]
    assert set(result["scored"].values()) == {0}
    report["time_to_movement"]["consensus"]["high"]["predicted"] = [0.0] * 5
    path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="invalid unused passage law"):
        audit.check(path, exports)


def test_digest_and_file_guards(files):
    path, folder = files
    peer = folder / "uncertainty-coinbase-1.csv"
    peer.write_bytes(peer.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="digest mismatch"):
        audit.check(path, folder)
    peer.unlink()
    with pytest.raises(ValueError, match="missing or linked"):
        audit.check(path, folder)
    peer.symlink_to(folder / "predictions.csv")
    with pytest.raises(ValueError, match="missing or linked"):
        audit.check(path, folder)


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("gte", "", "forecast mask"),
        ("B", "NaN", "only an empty"),
        ("D", "1e999", "only an empty"),
        ("horizon", "3", "unknown target"),
        ("target", "kraken", "unknown target"),
        ("second", "10", "invalid calendar"),
        ("y", "99", "5s changes"),
        ("previous", "1", "previous move"),
        ("passage", "3", "first passage"),
        ("variation", "-1", "variation across panels"),
        ("zero", "1", "no-change"),
    ],
)
def test_prediction_tampering_with_refreshed_file_digest(files, field, value, error):
    def change(rows):
        row = next(
            r
            for r in rows
            if (r["target"], r["horizon"], r["second"]) == ("consensus", "5", "9")
        )
        assert row[field] != value
        row[field] = value

    _mutate(files, "predictions.csv", change)
    with pytest.raises(ValueError, match=error):
        audit.check(*files)


@pytest.mark.parametrize(
    ("second", "field", "value", "error"),
    [
        (1, "linear_p_up", 0.1, "uncertainty mask"),
        (6, "linear_p_reversal", 0.5, "reversal mask"),
        (9, "linear_p_reversal", "", "reversal mask"),
        (10, "linear_p_up", 1.2, "outside"),
        (15, "linear_lo", 100, "inverted interval"),
        (18, "linear_hi", 100, "residual interval offsets"),
        (18, "A_p_up", "Inf", "only an empty"),
        (20, "second", "19", "invalid calendar"),
        (22, "passage_2", "", "passage probability mask"),
        (23, "passage_1", 2.0, "outside"),
    ],
)
def test_uncertainty_tampering_with_refreshed_file_digest(
    files, second, field, value, error
):
    def change(rows):
        rows[second][field] = value

    _mutate(files, "uncertainty-consensus-5.csv", change)
    with pytest.raises(ValueError, match=error):
        audit.check(*files)


def test_reversal_direction_and_missing_previous(files):
    def change(rows):
        p = float(rows[9]["A_p_up"])
        rows[9]["A_p_reversal"] = float(p == 0)

    _mutate(files, "uncertainty-coinbase-1.csv", change)
    with pytest.raises(ValueError, match="after a decline"):
        audit.check(*files)


def test_positive_and_negative_mass_cannot_exceed_one(files):
    def change(rows):
        rows[11]["A_p_reversal"] = 1.0
        rows[11]["A_p_up"] = 0.5

    _mutate(files, "uncertainty-coinbase-30.csv", change)
    with pytest.raises(ValueError, match="incompatible up and down"):
        audit.check(*files)


def test_passage_distribution_must_be_frozen_within_regime(files):
    def change(rows):
        rows[12].update({f"passage_{i}": float(i == 0) for i in range(5)})

    _mutate(files, "uncertainty-consensus-5.csv", change)
    with pytest.raises(ValueError, match="varies within a regime"):
        audit.check(*files)


@pytest.mark.parametrize("name", ["predictions.csv", "uncertainty-consensus-1.csv"])
def test_missing_tail_is_not_an_empty_mark(files, name):
    _mutate(files, name, lambda rows: rows.pop())
    with pytest.raises(ValueError, match="incomplete"):
        audit.check(*files)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("quality.scheduled", 130),
        ("quality.observations", 3),
        ("schema", True),
        ("scores.coinbase.5.B.reversal.brier", 0.8321),
        ("scores.coinbase.1.A.n", False),
        ("scores.coinbase.1.A.coverage", 111),
        ("scores.coinbase.1.zero.hit", 0.0),
        ("scores.consensus.5.zero.ties", -1),
        ("scores.consensus.30.gte.interval_coverage", 0.4321),
        ("scores.consensus.30.gte.interval_width_bp", 0.4321),
        ("scores.consensus.30.gte.bias_bp", 0.4321),
        ("scores.consensus.30.gte.calibration.1.n", 100000),
        ("scores.consensus.30.gte.ece", 0.123456789),
        ("scores.consensus.30.gte.rmse_bp", 10),
        ("scores.consensus.1.D.brier", 0.6666),
        ("regimes.consensus.1.low.mse_bp2.tensor", 42),
        ("regimes.coinbase.5.high.n", 99),
        ("time_to_movement.coinbase.low.observed.4", 999),
        ("time_to_movement.consensus.labels.0", "fast"),
        ("time_to_movement.coinbase.low.predicted.2", None),
        ("time_to_movement.consensus.high.brier", 1.781),
    ],
)
def test_mismatched_report_fields_fail(files, key, value):
    path, _ = files
    report = json.loads(path.read_text())
    where = report
    *keys, field = key.split(".")
    for part in keys:
        where = where[int(part)] if isinstance(where, list) else where[part]
    if isinstance(where, list):
        field = int(field)
    assert type(where[field]) is not type(value) or where[field] != value
    where[field] = value
    path.write_text(json.dumps(report))
    with pytest.raises(ValueError):
        audit.check(*files)


def test_residual_probability_must_agree_at_equal_predictions(files):
    def change(rows):
        rows[6]["zero_p_up"] = float(float(rows[6]["zero_p_up"]) == 0)

    _mutate(files, "uncertainty-consensus-1.csv", change)
    with pytest.raises(ValueError, match="residual probabilities"):
        audit.check(*files)


def test_identical_provenance_across_targets_does_not_allow_ragged_marks(files):
    def change(rows):
        row = next(
            r
            for r in rows
            if (r["target"], r["horizon"], r["second"]) == ("coinbase", "1", "7")
        )
        row["y"] = ""

    _mutate(files, "predictions.csv", change)
    with pytest.raises(ValueError, match="masks across targets"):
        audit.check(*files)


def test_duplicate_column_and_incomplete_export_mapping(files):
    path, directory = files
    filename = "uncertainty-coinbase-5.csv"
    destination = directory / filename
    data = destination.read_bytes().replace(b"D_hi", b"D_lo", 1)
    destination.write_bytes(data)
    report = json.loads(path.read_text())
    report["export_sha256"][filename] = hashlib.sha256(data).hexdigest()
    path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="unexpected columns"):
        audit.check(*files)
    del report["export_sha256"][filename]
    path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="export digests"):
        audit.check(*files)
