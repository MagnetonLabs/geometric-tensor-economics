"""Market-free rehearsal and guards for the locked information study."""

import json

import numpy as np
import pandas as pd
import pytest
from panel_fixture import example

from experiments import v2_study as run
from gte_ade.v2 import assessment, study


def test_complete_four_fold_rehearsal_and_independent_reconstruction(tmp_path):
    panel = example()
    dev, models, plan = study.development(panel)
    assert len(plan["folds"]) == 4
    assert plan["planning"]["primary"]["scheduled"] == 3600
    assert plan["planning"]["primary"]["family"] == 18
    assert plan["planning"]["information"]["interaction"]["family"] == 5
    assert set(plan["winners"].values()) <= set(study.ORDINARY)
    for (target, h), frame in dev.items():
        assert list(frame.second) == list(range(1800, 5400))
        assert frame.y.iloc[-h:].isna().all()
        assert all(frame[k].isna().equals(frame.A.isna()) for k in study.ALL)
    final = example(1660, 118)
    preds, edges = study.evaluate(final, models)
    assert all(m.metadata() == plan["fitted"][str(h)] for h, m in models.items())
    report = assessment.assess(final, dev, preds, edges, plan)
    assert report["tests"]["120"]["joint"]["interaction"]["scheduled"] == 1660
    path = run._export(tmp_path / "private", preds, dev)
    assert path.stat().st_mode & 0o077 == 0
    independent = run.verify_predictions(path, report, plan["winners"], 1660)
    assert independent["scores"] == 156
    assert independent["comparisons_including_joint_and_sensitivity"] == 138
    assert independent["exact_p_values"]
    assert independent["max_abs_discrepancy"] < 1e-9
    assert report["scores"]["consensus"]["1"]["linear"]["brier_n"] > 0
    assert report["scores"]["consensus"]["1"]["zero"]["hit"] is None
    assert report["execution"]["direction"]["zero"]["attempts"] == 0
    assert report["execution"]["direction"]["zero"]["usd"]["10"] == 0.0
    json.dumps(report, allow_nan=False)


def test_first_passage_counts_and_incomplete_followup():
    d = pd.DataFrame(
        dict(
            variation=[1.0, 1.0, 1.0, 2.0, 2.0, np.nan],
            linear=[0.0] * 6,
            passage=[0, 1, 2, 3, np.nan, np.nan],
        )
    )
    q = assessment.passage_score(d, d, 1.0)
    np.testing.assert_allclose(q["low"]["predicted"], [1 / 3, 1 / 3, 1 / 3, 0, 0])
    assert q["high"]["observed"] == [0, 0, 0, 1, 1]
    assert q["high"]["brier"] == 0.5
    assert q["low"]["n"] + q["high"]["n"] == 5


def test_empirical_calibration_strict_ties_and_no_lookahead():
    d = np.array([-1, 0, 1, np.nan])
    q = np.array([-2.0, 0.0, 1.0, np.nan])
    up, down, lower, upper = assessment.residual_law(d, q)
    np.testing.assert_allclose(up, [0, 1 / 3, 2 / 3, np.nan])
    np.testing.assert_allclose(down, [1, 1 / 3, 0, np.nan])
    np.testing.assert_allclose(upper - lower, [1.8] * 3 + [np.nan])
    with pytest.raises(ValueError):
        assessment.residual_law([], q)


def test_moving_an_outcome_after_cutoff_cannot_change_fit_or_its_prior_predictions():
    p = example(600)
    q = example(600)
    q.levels[460:] *= 1.3
    a, b = study.train(p, 420, 5), study.train(q, 420, 5)
    assert a.metadata() == b.metadata()
    x, _ = study.segment(p, a, 420, 510)
    y, _ = study.segment(q, b, 420, 510)
    assert not np.allclose(x["consensus"].y, y["consensus"].y, equal_nan=True)
    for target in x:
        np.testing.assert_allclose(
            x[target].iloc[:40][list(study.ALL)], y[target].iloc[:40][list(study.ALL)]
        )


def test_duration_rule_including_hard_ceiling():
    assert [study.duration(k) for k in [1, 5400, 5401, 7200, 7380, 999999, None]] == [
        7200,
        7200,
        9000,
        9000,
        10800,
        43200,
        43200,
    ]
    for k in (False, -1, 0, 10.3):
        with pytest.raises(ValueError):
            study.duration(k)


def test_receipt_coverage_gate_and_integrity():
    metrics = {
        "replay_integrity": "passed",
        "scheduled_seconds": 50,
        "limit": 50,
        "coverage": {"six_mark_seconds": 12},
        "venues": {
            v: {
                "book": {"events": 251},
                "trade": {"events": 2, "identity_conflict": 0, "repeated_identity": 0},
            }
            for v in ("coinbase", "kraken", "bitstamp")
        },
    }
    run._check_quality(metrics, 50)
    with pytest.raises(ValueError):
        run._check_quality(metrics, 49)
    metrics["venues"]["kraken"]["trade"]["repeated_identity"] = 1
    with pytest.raises(ValueError, match="duplicate"):
        run._check_quality(metrics, 50)


def test_matched_directional_slot_cash_denominator_including_unresolved():
    p = example(20)
    spread = p.base.spread0.iloc[10]
    a = np.zeros(len(p))
    a[10] = 22 + spread
    assert assessment.directional_result(p, a)["attempts"] == 0
    a[10] += 1
    row = p.slots[10][1]
    value = assessment.directional_result(p, a)
    assert value["buys"] == 1 and value["filled"] == 1
    assert value["usd"]["10"] == pytest.approx(row["net"] * row["entry_vwap"] * 0.01)
    assert value["by_fee_bp"]["10"]["net"] == pytest.approx(value["usd"]["10"] / 5000)
    p.slots[10][1] = dict(
        status="unresolved",
        reason="exit_depth",
        entry_vwap=10000,
        gross=None,
        fees=None,
        adverse=None,
        turnover=None,
        net_by_fee_bp={k: None for k in ("0", "5", "10", "25")},
    )
    value = assessment.directional_result(p, a)
    assert value["unresolved"] == 1 and value["usd"]["10"] is None
    assert value["by_fee_bp"]["10"]["net"] is None


def test_preparation_blocks_existing_tape_and_reuse(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "PRIVATE", tmp_path)
    monkeypatch.setattr(run, "REPORT", tmp_path / "results")
    run.tape("holdout").touch()
    for bad in ("", "bad/name", "../run", "run name", ".foo"):
        with pytest.raises(ValueError):
            run.tape(bad)
    with pytest.raises(ValueError, match="new final"):
        run.prepare("rehearsal", "development", "holdout")
    run.exclusive(tmp_path / "test.json", dict(tape=1))
    with pytest.raises(FileExistsError):
        run.exclusive(tmp_path / "test.json", dict(tape=2))
    assert json.loads((tmp_path / "test.json").read_text()) == {"tape": 1}


def test_mismatched_prediction_mask_is_an_error():
    df = pd.DataFrame({k: np.zeros(90) for k in study.ALL} | {"y": np.ones(90)})
    df.loc[0, "A"] = np.nan
    with pytest.raises(ValueError, match="Unmatched"):
        study.losses(df)


def test_resume_is_identical_or_fails_closed(tmp_path):
    evidence = tmp_path / "quality.json"
    run._evidence(evidence, {"status": "A"})
    run._evidence(evidence, {"status": "A"})
    with pytest.raises(ValueError, match="differs"):
        run._evidence(evidence, {"status": "B"})
    assert json.loads(evidence.read_text()) == {"status": "A"}
    src, dest = tmp_path / "new", tmp_path / "old"
    for _ in range(2):
        src.mkdir()
        (src / "predictions.csv").write_text("abc")
        (src / "uncertainty.csv").write_text("def")
        run._retain_forecasts(src, dest)
    (src / "uncertainty.csv").write_text("xyz")
    with pytest.raises(ValueError, match="differ"):
        run._retain_forecasts(src, dest)
    assert (dest / "uncertainty.csv").read_text() == "def"
    (src / "predictions.csv").unlink()
    with pytest.raises(ValueError, match="destination"):
        run._retain_forecasts(src, dest)


def test_partial_independent_scores_cannot_pass(monkeypatch):
    for name in ("reconstruct", "reconstruct_information"):
        monkeypatch.setattr(run, name, lambda *a, **kw: {"scores": {}})
    scores = {
        t: {str(h): dict.fromkeys(study.ALL) for h in run.panel.HORIZONS}
        for t in run.panel.TARGETS
    }
    blocks = {
        k: dict.fromkeys(("engine", "information", "joint"))
        for k in ("60", "120", "300")
    } | dict.fromkeys(("factorial_bp2", "information_gain_bp2", "diagnostic_intervals"))
    full = {"scores": scores, "tests": blocks}
    with pytest.raises(ValueError, match="coverage"):
        run.verify_predictions(None, full, {}, 100)
    full["tests"]["600"] = {}
    with pytest.raises(ValueError, match="blocks"):
        run.verify_predictions(None, full, {}, 100)
    full["scores"]["coinbase"]["1"]["unverified"] = {}
    with pytest.raises(ValueError, match="report score coverage"):
        run.verify_predictions(None, full, {}, 100)


def test_timing_keeps_unresolved_paths_and_excludes_missing_forecasts():
    d = pd.DataFrame(
        {
            "variation": [1.0, 3.0, 99.0, 99.0],
            "linear": [0.0, 0.0, np.nan, np.nan],
            "passage": [0, np.nan, 1, 2],
        }
    )
    cut = assessment.high_threshold(d)
    assert cut == 2
    score = assessment.passage_score(d, d, cut)
    assert score["low"]["n"] == score["high"]["n"] == 1
    assert score["high"]["observed"] == [0, 0, 0, 0, 1]


def test_attribution_cannot_use_raw_shape_alone():
    tests = {"120": {"engine": {}, "joint": {}}}
    for k in (
        "5_combined",
        "5_zero",
        "5_winner",
        "5_tensor",
        "5_trees",
        "representation_rich",
    ):
        tests["120"]["engine"][k] = {"improved": True, "mean": 1.0}
        tests["120"]["joint"][k] = {"improved": k != "representation_rich"}
    result = assessment.gates(
        tests,
        {"consensus": {"5": {"linear": {"mse_bp2": 10}}}},
        {"primary": {"required_seconds": 1500}, "information": {}},
        1600,
    )
    assert result["original_gate"]
    assert not result["tensor_increment"] and not result["across_learner_families"]
