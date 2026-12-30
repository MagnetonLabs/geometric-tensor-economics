"""Exercise Streamlit with public summaries and an isolated synthetic campaign."""

import json
import shutil
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest
from test_public_check import bundle as bundle
from test_public_check import installation as installation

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
    from copy import deepcopy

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
