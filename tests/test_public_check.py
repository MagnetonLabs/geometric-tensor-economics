"""Market-free, temporary aggregate bundle with adversarial edits."""

import hashlib
import json
import sys
from copy import deepcopy

import numpy as np
import pandas as pd
import pytest

from experiments import public_check as verify
from gte_ade.v2 import assessment, study

BASE = 1_700_000_000_000_000_000
SECOND = 10**9
MOCK_FILE = "experiments/synthetic.py"
MOCK_MANIFEST = "dependencies.toml"
MOCK_PACKAGES = dict.fromkeys(sorted(verify.PACKAGES), "1.0.0")
DEPENDENCIES = "".join(
    f'[[package]]\nname = "{k}"\nversion = "{v}"\n' for k, v in MOCK_PACKAGES.items()
).encode()


def _digest(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _quality(t, epoch):
    coverage = dict(
        scheduled_seconds=t,
        full_seconds=t - 1,
        reset_seconds=0,
        valid_seconds=t - 1,
        six_mark_seconds=t - 6,
        causes=dict(partial_initial_interval=1),
    )
    venues = {
        v: dict(
            coverage=coverage | {"receipt_age_at_use_ms": dict(n=t - 1, p95=750.0)},
            scores=dict(quote_age_bounded=dict(n=0, denominator=t, fraction=0.0)),
            book=dict(events=t),
            trade=dict(
                events=1, first_seen=1, repeated_identity=0, identity_conflict=0
            ),
            clock=dict(probes=0),
            transport=dict(connections=1, recorder_gaps=0),
        )
        for v in ("kraken", "coinbase", "bitstamp")
    }
    raw = dict(
        schema=1,
        pair="BTC/USD",
        replay_integrity="passed",
        first_receipt_utc_ns=epoch,
        last_receipt_utc_ns=epoch + SECOND * t,
        elapsed_seconds=float(t),
        limit=t,
        scheduled_seconds=t,
        coverage=coverage,
        venues=venues,
        sha256=_digest(epoch),
        records=3 * (t + 3),
    )
    panel = dict(
        scheduled=t,
        observations=t - 6,
        start_utc_ns=epoch,
        end_utc_ns=epoch + SECOND * (t - 1),
        status=dict(partial_initial_interval=1, ok=t - 1),
    )
    return raw, panel


def _fit(end, h):
    total = end - int(h) - 6
    model = dict(
        main_sha256=_digest("main"),
        views_sha256=_digest("views"),
        estimated_on=total - 294,
    )
    support = {
        k: dict(contexts=54, observations=total, outcome_counts=[0, 0, total])
        for k in "012"
    }
    laws = {
        k: dict(sha256=_digest([k, h]), support=support) for k in ("price", "micro")
    }
    return dict(laws=laws, models={k: model for k in ("consensus", "coinbase")})


def _predictions(t, initial):
    """Canned numerical scores, without quotes, market access or model fitting."""
    frames = {}
    for target in ("coinbase", "consensus"):
        for h in (1, 5, 30):
            second = np.arange(t)
            y = 1.0 + 0.002 * np.sin(second)
            y[-h:] = np.nan
            frame = pd.DataFrame({k: np.zeros(t) for k in study.ALL})
            for name, value in dict(
                linear=0.02,
                gte=0.85,
                boost_gte=0.6,
                geometry=0.45,
                tensor=0.2,
                A=0.05,
                B=0.1,
                C=0.15,
                D=0.9,
            ).items():
                frame[name] = value
            frame.iloc[:initial, :] = np.nan
            frame["y"] = y
            frame["variation"] = np.where(second < initial, np.nan, second % 2)
            frame["previous"] = 1.0
            frame["passage"] = np.zeros(t)
            frame["second"] = second
            frames[target, h] = frame
    return frames


class _Simulated:
    def __init__(self, n):
        self.slots = dict.fromkeys(range(0, n, 10), {})
        self.base = pd.DataFrame({"spread0": np.ones(n)})
        self.arbitrage = {
            k: dict(
                decisions=n,
                routes=6 * n,
                pending_checks=0,
                blocked_checks=0,
                eligible=0,
                rejections=dict(clock=6 * n),
                pending=False,
                committed=0,
                priced=0,
                unobservable=0,
                full=0,
                partial=0,
                unfilled=0,
                mismatched=0,
                turnover_usd=0.0,
                fees_usd=0.0,
                adverse_usd=0.0,
                net_usd=0.0,
                complete=True,
                closed_pnl_usd=0.0,
            )
            for k in ("0", "5", "10", "25")
        }

    def __len__(self):
        return len(self.base)


def _connect(bundle):
    seal, dev = bundle["seal"], bundle["development"]
    req, receipt = bundle["request"], bundle["recorded"]
    seal.update(
        quality_sha256=_digest(bundle["development-quality"]),
        development_result_sha256=_digest(dev),
        fitted_sha256=_digest(dev["fitted"]),
    )
    req.update(seal_sha256=_digest(seal))
    receipt.update(seal_sha256=_digest(seal), request_sha256=_digest(req))
    bundle["report"].update(
        seal_sha256=_digest(seal),
        receipt_sha256=_digest(receipt),
        quality_sha256=_digest(bundle["final-quality"]),
    )


@pytest.fixture(scope="module")
def bundle():
    # Use actual aggregate writers on artificial numbers to catch schema drift.
    # The checker itself is independent of these modules.
    folds = []
    dev = _predictions(3600, 0)
    for i in range(4):
        start = 1800 + i * 900
        horizons = {
            str(h): dict(
                fit=_fit(start, h),
                scores={
                    target: study._mse(dev[target, h].iloc[i * 900 : (i + 1) * 900])
                    for target in ("consensus", "coinbase")
                },
            )
            for h in (1, 5, 30)
        }
        folds.append(dict(start=start, end_exclusive=start + 900, horizons=horizons))
    raw, quality = _quality(5400, BASE)
    plan = dict(
        quality=quality,
        folds=folds,
        planning=study.planning(dev),
        winners=study.pooled_winners(dev),
        calibration_sha256=_digest("calibration"),
        pooled={
            k: {str(h): study._mse(dev[k, h]) for h in (1, 5, 30)}
            for k in ("consensus", "coinbase")
        },
        fitted={h: _fit(5400, h) for h in ("1", "5", "30")},
    )
    n = plan["planning"]["seconds"]
    assert n == 7200
    final, final_summary = _quality(n, BASE + 6000 * SECOND)
    report = assessment.assess(_Simulated(n), dev, _predictions(n, 6), {}, plan)
    exports = {f"uncertainty-{k}-{h}.csv": _digest([k, h]) for k, h in dev}
    exports["predictions.csv"] = _digest("forecast")
    report.update(
        schema=1,
        quality=final_summary,
        forecast_sha256=_digest("forecast"),
        export_sha256=exports,
        verification=dict(
            max_abs_discrepancy=0.0,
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
            scores=156,
            comparisons_including_joint_and_sensitivity=138,
            status="matched",
            abs_tol=1e-9,
            rel_tol=1e-10,
            exact_p_values=True,
        ),
    )
    seal = dict(
        schema=1,
        run="mock",
        code={
            MOCK_FILE: hashlib.sha256(b"mock").hexdigest(),
            MOCK_MANIFEST: hashlib.sha256(DEPENDENCIES).hexdigest(),
        },
        python="3.12.4",
        packages=MOCK_PACKAGES,
        development="development",
        final="later",
        development_recorder_sha256=None,
        development_tape_sha256=raw["sha256"],
        calibration_sha256=plan["calibration_sha256"],
        winners=plan["winners"],
        seconds=n,
        prepared_utc_ns=BASE + 5500 * SECOND,
    )
    data = {
        "seal": seal,
        "development": plan,
        "development-quality": raw,
        "request": dict(requested_utc_ns=BASE + 5600 * SECOND),
        "recorded": dict(
            final_tape_sha256=final["sha256"],
            closed_utc_ns=final["last_receipt_utc_ns"] + SECOND,
        ),
        "final-quality": final,
        "report": report,
    }
    _connect(data)
    return data


@pytest.fixture
def installation(tmp_path, monkeypatch, bundle):
    monkeypatch.setattr(verify, "SEALED", {MOCK_FILE, MOCK_MANIFEST})
    monkeypatch.setattr(verify, "DEPENDENCY_MANIFEST", MOCK_MANIFEST)
    (tmp_path / MOCK_MANIFEST).write_bytes(DEPENDENCIES)
    code = tmp_path / MOCK_FILE
    code.parent.mkdir()
    code.write_bytes(b"mock")
    folder = tmp_path / "benchmarks/v2/mock"
    folder.mkdir(parents=True)
    for name, value in bundle.items():
        (folder / (name + ".json")).write_text(json.dumps(value, allow_nan=False))
    return folder


def test_real_aggregate_schema_with_synthetic_numbers(installation, tmp_path, bundle):
    checked = verify.check(
        "mock", root=tmp_path, expected_report_sha256=_digest(bundle["report"])
    )
    assert checked["status"] == "consistent"
    assert checked["scores"] == 156
    assert checked["scored"] == {"1": 7193, "5": 7189, "30": 7164}
    assert checked["gating"]["original_gate"]
    assert checked["gating"]["jointly_supported_representation"]
    assert "No private" in checked["scope"]
    with pytest.raises(ValueError, match="report digest mismatch"):
        verify.check("mock", root=tmp_path, expected_report_sha256=_digest("other"))


def test_sealed_file_manifest_matches_runner():
    from experiments.v2_study import LOCK_FILES, runtime

    assert verify.SEALED == set(LOCK_FILES)
    assert verify.PACKAGES == set(runtime())
    assert verify.DEPENDENCY_MANIFEST in verify.SEALED


def test_synthetic_venue_event_accounting(tmp_path):
    from test_v2_quality import B, K, S, T, book, clock, connect, trade, write

    from gte_ade.v2 import panel, quality

    stream = [connect(v) for v in panel.VENUES] + [clock(), clock(K)]
    stream.extend(trade(v) for v in panel.VENUES)
    for i in range(12):
        stream.extend(book(v, T + i * S, initial=not i or v == B) for v in panel.VENUES)
    path = write(tmp_path / "simulated.gz", stream, end=T + 12 * S)
    measurements = quality.audit(path, limit=10)
    rebuilt = panel.replay(path, limit=10)
    assert verify._quality(measurements, rebuilt.quality, 10) == 4
    verify._execution(
        assessment.execution(
            rebuilt, pd.DataFrame({k: np.zeros(10) for k in study.ALL})
        ),
        10,
    )


@pytest.mark.parametrize(
    ("name", "field"),
    [
        ("seal", "development_tape_sha256"),
        ("request", "seal_sha256"),
        ("recorded", "request_sha256"),
        ("final-quality", "sha256"),
        ("report", "receipt_sha256"),
        ("report", "forecast_sha256"),
    ],
)
def test_broken_links(installation, tmp_path, bundle, name, field):
    target = installation / (name + ".json")
    edited = {**bundle[name], field: _digest("unexpected")}
    target.write_text(json.dumps(edited))
    with pytest.raises(ValueError, match="public files"):
        verify.check("mock", root=tmp_path)


def test_pinned_source_drift_and_paths(installation, tmp_path):
    (tmp_path / MOCK_FILE).write_text("changed")
    with pytest.raises(ValueError, match="synthetic.py"):
        verify.check("mock", root=tmp_path)
    with pytest.raises(ValueError, match="identifier"):
        verify.check("../outside", root=tmp_path)
    target = installation / "report.json"
    target.unlink()
    target.symlink_to(installation / "development.json")
    with pytest.raises(ValueError, match="linked"):
        verify.check("mock", root=tmp_path)


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ('{"k":1,"k":2}', "duplicate JSON key"),
        ('{"n":NaN}', "invalid number"),
        ('{"n":1e999}', "invalid number"),
    ],
)
def test_json_ambiguity(installation, tmp_path, text, error):
    (installation / "report.json").write_text(text)
    with pytest.raises(ValueError, match=error):
        verify.check("mock", root=tmp_path)


@pytest.mark.parametrize(
    ("key", "value", "why"),
    [
        ("seal.python", "3.7.9", "Python version"),
        ("seal.packages.scipy", True, "scipy version"),
        ("seal.packages.pandas", "9.9.9", "pandas version"),
        ("seal.packages.numpy", None, "missing keys"),
        ("request.requested_utc_ns", BASE, "chronology"),
        ("development.folds.0.start", 1799, "start"),
        ("development.pooled.coinbase.30.mse_bp2.gte", 100.0, "gte"),
        ("development.planning.primary.required_seconds", 100000, "required_seconds"),
        (
            "final-quality.coverage.valid_seconds",
            7198,
            "unaccounted seconds|invalid count",
        ),
        ("final-quality.venues.kraken.trade.repeated_identity", 1, "repeated_identity"),
        ("report.quality.observations", 500, "observations"),
        ("report.scores.coinbase.5.A.n", False, "n differs"),
        ("report.scores.consensus.5.C.rmse_bp", 3.3, "rmse_bp"),
        ("report.regimes.consensus.5.high.mse_bp2.B", 1.05, "mse_bp2"),
        ("report.scores.coinbase.30.without_trades", None, "without_trades"),
        ("report.tests.120.information.data_simple.mean", 0.123, "mean"),
        ("report.tests.240", {}, "unexpected or missing keys"),
        ("report.tests.120.information.interaction.p_raw", 0.00101, "grid"),
        ("report.tests.120.joint.interaction.p_holm", 0.5, "Holm"),
        ("report.tests.120.engine.5_combined.improved", False, "improved"),
        ("report.tests.60.joint.5_winner.seed", 22, "seed"),
        ("report.tests.300.joint.representation_rich.upper", 200.0, "upper"),
        ("report.tests.factorial_bp2.average_data", 1.0, "average_data"),
        ("report.tests.information_gain_bp2.liquidity", 2.0, "liquidity"),
        ("report.gating.unchecked", True, "unexpected or missing keys"),
        ("report.verification.unchecked", True, "unexpected or missing keys"),
        ("report.verification.max_abs_discrepancy", -0.01, "invalid number"),
        ("report.gating.original_gate", False, "original_gate"),
        ("report.gating.primary_shortfall_seconds", 1, "primary_shortfall"),
        ("report.execution.direction.zero.usd.10", 0.5, "10"),
        (
            "report.execution.cash_difference_before_acquisition_usd.simple_information",
            0.5,
            "simple_information",
        ),
        ("report.execution.arbitrage.10.eligible", 5, "eligible"),
        ("report.execution.arbitrage.0.rejections", [], "rejections must be an object"),
        ("report.verification.scores", 78, "scores"),
        ("report.verification.abs_tol", 0.0, "abs_tol differs"),
        ("report.verification.abs_tol", 1.0000000000000003e-9, "abs_tol differs"),
        ("report.verification.rel_tol", 0.0, "rel_tol differs"),
        ("report.verification.rel_tol", -1e-10, "rel_tol differs"),
    ],
)
def test_semantic_errors_with_internally_recomputed_digests(
    installation, tmp_path, bundle, key, value, why
):
    edited = deepcopy(bundle)
    fields = key.split(".")
    node = edited
    for f in fields[:-1]:
        node = node[int(f)] if isinstance(node, list) else node[f]
    if value is None:
        del node[fields[-1]]
    else:
        node[fields[-1]] = value
    _connect(edited)
    for name, content in edited.items():
        (installation / (name + ".json")).write_text(json.dumps(content))
    with pytest.raises(ValueError, match=why):
        verify.check("mock", root=tmp_path)


def test_null_outcomes_and_no_signal_are_different(bundle):
    # A forecast can be present even if its future mark is unavailable.
    # Marked but constant contrasts have a mean and no test.
    dev = _predictions(3600, 0)
    final = _predictions(1800, 1544)
    for frame in final.values():
        frame["y"] = np.nan
    report = assessment.assess(_Simulated(1800), dev, final, {}, bundle["development"])
    report["quality"] = {"status": {"ok": 1538}}
    counts, scores = verify._scores(report, 1800, 256)
    assert all(n == 0 for n in counts.values())
    verify._tests(
        report["tests"], counts, scores, bundle["development"]["winners"], 1800
    )
    verify._gates(report, bundle["development"]["planning"], 1800)
    assert report["gating"]["primary_relative_gain"] is None
    assert not report["gating"]["original_gate"]
    assert report["tests"]["120"]["information"]["interaction"]["status"] == "no_pairs"
    zero_gain = bundle["report"]["tests"]["diagnostic_intervals"][
        "quote_flow_after_liquidity"
    ]
    assert (
        zero_gain["status"] == "constant"
        and zero_gain["mean"] == 0
        and zero_gain["p_raw"] is None
    )


def test_fee_stress_and_unresolved_paper_exit(bundle):
    execution = deepcopy(bundle["report"]["execution"])
    row = execution["direction"]["B"]
    row.update(attempts=1, buys=1, unresolved=1, flat=row["flat"] - 1)
    row["usd"] = dict.fromkeys(row["usd"])
    for fee in row["by_fee_bp"].values():
        fee.update(
            status="unresolved",
            missing=1,
            n=fee["n"] - 1,
            net=None,
            mean=None,
            drawdown=None,
        )
    difference = execution["cash_difference_before_acquisition_usd"]
    difference["advanced_information"] = None
    verify._execution(execution, 7200)
    difference["advanced_information"] = 0.0
    with pytest.raises(ValueError, match="advanced_information"):
        verify._execution(execution, 7200)


@pytest.mark.parametrize("complete", [False, True])
@pytest.mark.parametrize("fake", ["x", True, [], {}, None])
def test_closed_profit_must_be_numeric_even_when_repeated_or_unresolved(
    installation, tmp_path, bundle, complete, fake
):
    report = deepcopy(bundle["report"])
    row = report["execution"]["arbitrage"]["10"]
    row.update(
        complete=complete,
        closed_pnl_usd=fake,
        net_usd=fake if complete else None,
        committed=int(not complete),
        unobservable=int(not complete),
    )
    (installation / "report.json").write_text(json.dumps(report))
    with pytest.raises(ValueError, match="paper execution / invalid number"):
        verify.check("mock", root=tmp_path)


def test_boolean_does_not_impersonate_numeric_directional_gross(
    installation, tmp_path, bundle
):
    report = deepcopy(bundle["report"])
    row = report["execution"]["direction"]["gte"]
    row.update(attempts=1, buys=1, filled=1, flat=row["flat"] - 1)
    row["usd"].update(gross=1.0, turnover=200.0, fees=0.2, adverse=0.02)
    for fee, summary in row["by_fee_bp"].items():
        value = 1.0 - 200 * (int(fee) + 1) / 10000
        row["usd"][fee] = value
        summary.update(
            net=value / 5000, mean=value / 5000 / row["slots"], turnover=0.04
        )
    (installation / "report.json").write_text(json.dumps(report))
    assert verify.check("mock", root=tmp_path)["status"] == "consistent"
    row["usd"]["gross"] = True
    (installation / "report.json").write_text(json.dumps(report))
    with pytest.raises(ValueError, match="paper execution / gte / invalid number"):
        verify.check("mock", root=tmp_path)


@pytest.mark.parametrize("nested", [False, True])
def test_malformed_report_is_a_clean_cli_error(
    installation, tmp_path, bundle, monkeypatch, capsys, nested
):
    if nested:
        depth = sys.getrecursionlimit() + 1
        text = '{"deep":' + "[" * depth + "0" + "]" * depth + "}"
        expected = "public files"
    else:
        report = deepcopy(bundle["report"])
        report["execution"]["arbitrage"]["25"]["rejections"] = ["clock"]
        text = json.dumps(report)
        expected = "rejections must be an object"
    (installation / "report.json").write_text(text)
    real = verify.check
    monkeypatch.setattr(verify, "check", lambda *a, **kw: real(*a, root=tmp_path, **kw))
    monkeypatch.setattr(sys, "argv", ["public_check", "--run", "mock"])
    with pytest.raises(SystemExit) as exc:
        verify.main()
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert err.startswith("Public check failed:") and expected in err
    assert "Traceback" not in err


@pytest.mark.parametrize("dtype", ["development", "final"])
def test_rejection_cannot_override_valid_coverage(
    installation, tmp_path, bundle, dtype
):
    edited = deepcopy(bundle)
    # This changes neither the sum of the causes nor any digest relationship.
    # The attempt to redefine valid seconds by naming an "ok" rejection must fail.
    edited[dtype + "-quality"]["coverage"]["causes"]["ok"] = 0
    measure = edited["development" if dtype == "development" else "report"]
    measure["quality"]["status"]["ok"] = 0
    _connect(edited)
    for name, content in edited.items():
        (installation / (name + ".json")).write_text(json.dumps(content))
    with pytest.raises(ValueError, match="invalid coverage causes"):
        verify.check("mock", root=tmp_path)


@pytest.mark.parametrize("value", [None, 42, "broken"])
def test_export_digest_names_and_format_are_required(
    installation, tmp_path, bundle, value
):
    report = deepcopy(bundle["report"])
    export_filename = "uncertainty-consensus-5.csv"
    if value is None:
        del report["export_sha256"][export_filename]
    else:
        report["export_sha256"][export_filename] = value
    (installation / "report.json").write_text(json.dumps(report))
    with pytest.raises(ValueError, match="missing keys|invalid SHA-256"):
        verify.check("mock", root=tmp_path)
