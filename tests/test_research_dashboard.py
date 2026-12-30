"""Exercise Streamlit with public summaries and an isolated synthetic campaign."""

import hashlib
import json
import shutil
from copy import deepcopy
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest
from test_public_check import bundle as bundle
from test_public_check import installation as installation

from dashboard.information import WINDOWS
from experiments import v2_repeat

ROOT = Path(__file__).resolve().parents[1]


def start(path, run="first"):
    return AppTest.from_string(
        f"""
from dashboard.information import choose_and_render
from pathlib import Path
choose_and_render(Path({str(path)!r}), {run!r})
""",
        default_timeout=20,
    ).run()


def clean(app):
    assert not app.exception
    assert not app.error


def test_awaiting_report_and_missing_files(tmp_path):
    app = start(tmp_path)
    clean(app)
    assert "Awaiting" in app.info[0].value
    assert list(app.dataframe[0].value.Cell) == list("ABCD")
    assert "MSE (bp²)" not in app.dataframe[0].value
    assert not app.metric
    for name in ("Source registry", "Same-trade timing", "Quote screens"):
        app.radio[0].set_value(name).run()
        clean(app)
        assert "unavailable" in app.info[0].value


def test_dashboard_aggregate_sources_and_pilot(tmp_path):
    # Mirror only release inputs. This test cannot read recording-level pilot data.
    for file in (
        "dashboard/research.py",
        "config/information-sources.json",
        "benchmarks/books/report.json",
        "benchmarks/overlap/report.json",
        "benchmarks/metrics.csv",
        "benchmarks/sensitivity.csv",
    ):
        (tmp_path / file).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / file, tmp_path / file)
    app = AppTest.from_file(
        str(tmp_path / "dashboard/research.py"), default_timeout=20
    ).run()
    clean(app)
    app.radio[0].set_value("Source registry").run()
    clean(app)
    app.text_input[0].set_value("Kraken trade").run()
    assert "kraken" in app.selectbox[2].value
    app.selectbox[0].select("proposed").run()
    clean(app)
    assert "No matching" in app.info[0].value
    app.radio[0].set_value("Same-trade timing").run()
    clean(app)
    overlap = json.loads((tmp_path / "benchmarks/overlap/report.json").read_text())
    assert app.metric[1].value == f"{overlap['overlap']['both']:,}"
    app.radio[0].set_value("Quote screens").run()
    clean(app)
    app.radio[1].set_value("net").run()
    books = json.loads((tmp_path / "benchmarks/books/report.json").read_text())
    assert (
        app.dataframe[0].value.Positive.sum()
        == books["routes"]["all"]["net"]["positive"]
    )
    app.radio[0].set_value("Hourly pilot").run()
    clean(app)
    assert app.title[0].value == "BTC/USD hourly pilot"
    assert len(app.tabs) == 2


def test_development_cannot_expose_unchecked_final_scores(installation, tmp_path):
    (installation / "report.json").unlink()
    (installation / "final-quality.json").write_text("deliberately unreadable")
    app = start(tmp_path, "mock")
    clean(app)
    assert "Awaiting" in app.info[0].value
    assert app.metric[0].value == "5,400"
    assert "MSE (bp²)" not in app.dataframe[0].value
    (installation / "development-quality.json").write_text("{}")
    app.run()
    assert app.error and not app.dataframe


def test_only_checked_final_aggregates_render(installation, tmp_path):
    app = start(tmp_path, "mock")
    clean(app)
    assert "MSE (bp²)" in app.dataframe[0].value
    assert app.metric[0].value == "7,200"
    assert app.dataframe[0].value["Scored seconds"].tolist() == [7189] * 4
    assert len(app.tabs) == 3
    app.radio[1].set_value("300").run()
    app.selectbox[0].select("coinbase").run()
    app.selectbox[1].select("30").run()
    app.select_slider[0].set_value("25").run()
    clean(app)
    assert any("Sensitivity" in c.value for c in app.caption)
    assert any(
        "Scored" in t.value and t.value.Scored.eq(7164).all() for t in app.dataframe
    )
    report = installation / "report.json"
    changed = json.loads(report.read_text())
    changed["scores"]["consensus"]["5"]["A"]["n"] -= 1
    report.write_text(json.dumps(changed))
    app.run()
    assert app.error and not app.dataframe


def test_incomplete_final_evidence_is_invalid(installation, tmp_path):
    (installation / "final-quality.json").unlink()
    app = start(tmp_path, "mock")
    assert app.error and not app.info and not app.dataframe


def test_unresolved_simulation_hides_numeric_totals_even_without_integrity_check():
    app = AppTest.from_string(
        """
from dashboard.information import _paper, CELLS
row = dict(attempts=1, filled=0, unfilled=0, unresolved=1, usd={"10": 42})
directions = dict.fromkeys([*CELLS, "linear", "gte", "boost", "boost_gte", "zero"], row)
routes = {"10": dict(complete=False, eligible=5, committed=1, full=0, net_usd=42)}
_paper({"execution": {"direction": directions, "arbitrage": routes}})
"""
    ).run()
    clean(app)
    assert app.dataframe[0].value["Net (USD)"].isna().all()
    assert app.warning and app.metric[-1].value == "—"


@pytest.mark.parametrize(
    "text", ["[]", "{", '{"a":1,"a":2}', '{"a":1e400}', '{"a":NaN}']
)
def test_reject_ambiguous_json(tmp_path, text):
    from dashboard.information import _read

    (tmp_path / "test.json").write_text(text)
    with pytest.raises(ValueError):
        _read(tmp_path, "test.json")


@pytest.mark.parametrize("duration", [True, 43_300, 1, 7300, "7200"])
def test_seal_duration_is_checked(tmp_path, installation, duration):
    (installation / "report.json").unlink()
    seal = installation / "seal.json"
    data = json.loads(seal.read_text())
    data["seconds"] = duration
    seal.write_text(json.dumps(data))
    app = start(tmp_path, "mock")
    assert app.error and not app.info and not app.dataframe


@pytest.mark.parametrize(
    "age,fraction", [(-1, 0), (1001, 0), (False, 0), (2, 1.7), (2, None), (2, 0.1)]
)
def test_ages_and_clock_rates_validated_before_display(
    tmp_path, installation, bundle, age, fraction
):
    from test_public_check import _connect

    bad = deepcopy(bundle)
    venue = bad["final-quality"]["venues"]["coinbase"]
    venue["coverage"]["receipt_age_at_use_ms"]["p95"] = age
    venue["scores"]["quote_age_bounded"]["fraction"] = fraction
    _connect(bad)
    for name, content in bad.items():
        (installation / (name + ".json")).write_text(json.dumps(content))
    app = start(tmp_path, "mock")
    assert app.error and not app.metric and not app.dataframe


@pytest.fixture
def paired(tmp_path, installation, bundle):
    """Two isolated windows with one fitted design and distinct artificial clocks."""
    from test_public_check import BASE, SECOND, _connect, _digest

    note = tmp_path / v2_repeat.NOTE
    note.write_bytes(b"Test commitment")
    (tmp_path / "SYNTHETIC_ONLY").touch()
    seals = {}
    base = installation.parent
    for run in WINDOWS:
        sample = deepcopy(bundle)
        seal = sample["seal"]
        seal.update(run=run, final="holdout" if run == "first" else "replication")
        report = sample["report"]
        quality = sample["final-quality"]
        if run == "second":
            seal["prepared_utc_ns"] = BASE + 6500 * SECOND
            # Request 121 seconds after the 13,201 s closure, within the hard bound.
            sample["request"]["requested_utc_ns"] = BASE + 13322 * SECOND
            for record, keys in [
                (sample["recorded"], ("closed_utc_ns",)),
                (quality, ("first_receipt_utc_ns", "last_receipt_utc_ns")),
                (report["quality"], ("start_utc_ns", "end_utc_ns")),
            ]:
                for key in keys:
                    record[key] += 7323 * SECOND
            quality["sha256"] = _digest(run)
            sample["recorded"]["final_tape_sha256"] = quality["sha256"]
            quality["venues"]["coinbase"]["coverage"]["receipt_age_at_use_ms"][
                "p95"
            ] = 951.0
        else:
            # A later favorable decision must never repair a primary failure.
            for family in report["tests"]["120"].values():
                for row in family.values():
                    if row["status"] == "ok":
                        row.update(
                            p_raw=1.0, p_holm=1.0, improved=False, significant=False
                        )
            report["gating"].update(dict.fromkeys(v2_repeat.DECISIONS, False))
        # The paired report checker also validates extra display diagnostics.
        for q in (sample["development-quality"], quality):
            q["coverage"]["trade_seconds"] = 1
            for venue in q["venues"].values():
                venue["book"]["unchanged"] = 0
                venue["trade"]["repeated_trade_print"] = 0
        for row in report["execution"]["arbitrage"].values():
            row.update(gross_crosses=0, net_candidates=0)
        report["edge_diagnostics"]["5"] = {
            str(i): dict(
                n=report["scores"]["consensus"]["5"]["linear"]["n"],
                joint_gain_nats=0.0,
                **{
                    str(j): dict(avg_conditional_kl_nats=0.0, observed_gain_nats=0.0)
                    for j in range(3)
                    if i != j
                },
            )
            for i in range(3)
        }
        _connect(sample)
        seals[run] = _digest(seal)
        (base / run).mkdir()
        for name, data in sample.items():
            (base / run / (name + ".json")).write_text(
                json.dumps(data, allow_nan=False)
            )
    design = dict(
        seals=seals,
        note=v2_repeat.NOTE.as_posix(),
        note_sha256=hashlib.sha256(note.read_bytes()).hexdigest(),
        recorded_utc_ns=BASE + 6600 * SECOND,
    )
    (base / "second/design.json").write_text(json.dumps(design))
    return base


def test_repeat_uses_verified_snapshots_and_primary_decisions(
    tmp_path, paired, monkeypatch
):
    from test_public_check import _digest

    compare = v2_repeat.compare
    expected = {
        k: _digest(json.loads((paired / k / "report.json").read_text()))
        for k in WINDOWS
    }
    calls = []

    def bound(**kwargs):
        calls.append(kwargs)
        return compare(**kwargs)

    monkeypatch.setattr(v2_repeat, "compare", bound)
    app = start(tmp_path)
    clean(app)
    assert calls == [
        dict(
            root=tmp_path,
            expected_first=expected["first"],
            expected_second=expected["second"],
        )
    ]
    assert app.selectbox[0].value == WINDOWS["first"]
    assert any("Synthetic" in w.value for w in app.warning)
    assert any("Delayed" in w.value for w in app.warning)
    assert any(
        "Repetition" in t.value and t.value.Repetition.eq("unresolved").all()
        for t in app.dataframe
    )
    assert any("Holm p (18)" in t.value and len(t.value) == 18 for t in app.dataframe)
    for k, age in [("first", 750.0), ("second", 951.0)]:
        if k == "second":
            app.selectbox[0].select(WINDOWS[k]).run()
            clean(app)
        assert any(
            "Venue" in t.value and t.value["95th age (ms)"].max() == age
            for t in app.dataframe
        )
        gates = next(t.value for t in app.dataframe if "Both" in t.value)
        assert not gates["First (primary)"].any()
        assert gates["Second (stress)"].iloc[0]
        assert not gates.Both.any()
    assert len(calls) == 2


def test_commitment_does_not_read_unfinished_evidence(tmp_path, paired, monkeypatch):
    monkeypatch.setattr(
        v2_repeat, "compare", lambda **kw: pytest.fail("premature comparison")
    )
    for name in WINDOWS:
        (paired / name / "report.json").unlink()
        for file in ("recorded", "final-quality"):
            (paired / name / f"{file}.json").write_text("never read")
    app = start(tmp_path)
    for name in WINDOWS:
        app.selectbox[0].select(WINDOWS[name]).run()
        clean(app)
        assert any("both windows" in x.value for x in app.info)
        assert app.metric[0].value == "5,400"
        assert "MSE (bp²)" not in app.dataframe[0].value


def test_invalid_or_absent_second_does_not_replace_primary(tmp_path, paired):
    (paired / "second/report.json").write_text("{}")
    app = start(tmp_path)
    clean(app)
    assert any("unassessed" in x.value for x in app.warning)
    assert "MSE (bp²)" in app.dataframe[0].value
    assert not any("Both" in t.value for t in app.dataframe)
    app.selectbox[0].select(WINDOWS["second"]).run()
    assert app.error and not app.dataframe
    (paired / "second/report.json").unlink()
    app.run()
    clean(app)
    assert any("the second window" in x.value for x in app.info)
    assert "MSE (bp²)" not in app.dataframe[0].value
    (tmp_path / v2_repeat.NOTE).write_text("altered")
    app.run()
    clean(app)
    assert any("could not be matched" in w.value for w in app.warning)
    assert "MSE (bp²)" in app.dataframe[0].value
    assert not any(s.label == "Evaluation window" for s in app.selectbox)
    shutil.rmtree(paired / "second")
    app.run()
    clean(app)
    assert not any("could not be matched" in w.value for w in app.warning)
    assert "MSE (bp²)" in app.dataframe[0].value


def test_missing_primary_indicates_descriptive_only(tmp_path, paired):
    (paired / "first/report.json").unlink()
    app = start(tmp_path)
    clean(app)
    assert "MSE (bp²)" not in app.dataframe[0].value
    app.selectbox[0].select(WINDOWS["second"]).run()
    clean(app)
    assert any("the first window" in x.value for x in app.info)
    assert "MSE (bp²)" in app.dataframe[0].value
    assert any("cannot replace" in x.value for x in app.caption)
    assert not any("Both" in t.value for t in app.dataframe)


def test_changed_second_snapshot_blocks_repetition(tmp_path, paired, monkeypatch):
    compare = v2_repeat.compare

    def replace_after_read(**kwargs):
        path = paired / "second/report.json"
        contents = json.loads(path.read_text())
        # Preserve all arithmetic while changing the fingerprint.
        contents["extra"] = True
        path.write_text(json.dumps(contents))
        return compare(**kwargs)

    monkeypatch.setattr(v2_repeat, "compare", replace_after_read)
    app = start(tmp_path)
    clean(app)
    assert any("unassessed" in x.value for x in app.warning)
    assert not any("Repetition" in t.value for t in app.dataframe)
    assert "MSE (bp²)" in app.dataframe[0].value


@pytest.mark.parametrize("completed", [False, True])
def test_simulated_source_warning_without_marker(installation, tmp_path, completed):
    from test_public_check import _connect

    data = {p.stem: json.loads(p.read_bytes()) for p in installation.glob("*.json")}
    data["seal"]["development"] = "simulation_artificial"
    _connect(data)
    for k, v in data.items():
        (installation / (k + ".json")).write_text(json.dumps(v), encoding="utf-8")
    if not completed:
        (installation / "report.json").unlink()
    app = start(tmp_path, "mock")
    clean(app)
    assert any("Synthetic" in row.value for row in app.warning)
