"""Offline inventory, origin grouping and failure-mode checks."""

import inspect
import json

import pytest

from gte_ade import books, history, live_data, trade_stream, validation_data
from gte_ade.data import markets, releases
from gte_ade.data.registry import DEFAULT, check_evidence, discover, load_registry, main
from gte_ade.v2 import news, replay, stream


def test_local_sources_and_offline_evidence():
    records = load_registry()
    assert live_data._assemble is validation_data._assemble
    check_evidence(records)
    assert set(discover(records, status="proposed")).isdisjoint(
        k for k, v in records.items() if v["adapter"]
    )
    for source in records.values():
        if source["cost_basis"] == "unknown":
            assert source["cost_usd"] is None


@pytest.mark.parametrize(
    ("prefix", "kind", "providers"),
    [
        ("pilot", "bar", history.VENUES),
        ("validation", "bar", validation_data.PAGES),
        ("forward", "bar", validation_data.PAGES),
        ("l1", "book", live_data.BOOKS),
        ("depth", "book", books.URLS),
        ("flow", "trade", trade_stream.FEEDS),
        ("v2", "book", stream.ENDPOINTS),
        ("v2", "trade", stream.SUBSCRIBE),
        ("v2", "clock", replay.CLOCKS),
    ],
)
def test_inventory_tracks_actual_venue_coverage(prefix, kind, providers):
    expected = {f"{prefix}.{v}.{kind}" for v in providers}
    selected = discover(load_registry(), kind=kind)
    assert {key for key in selected if key.startswith(prefix + ".")} == expected
    for key in expected:
        assert selected[key]["venue"] == key.split(".")[1]
        assert selected[key]["adapter"]


def test_provider_adapters_and_notice_copies():
    records = load_registry()
    notices = discover(records, kind="notice")
    for publisher in news.PAGES:
        venue = publisher.split(".")[1]
        copies = discover(notices, venue=venue)
        assert set(copies) == {f"status.{venue}.{e}" for e in news.ENDPOINTS}
        assert len({v["lineage"] for v in copies.values()}) == 1
    for module in (markets, releases):
        functions = {
            name
            for name, obj in inspect.getmembers(module, inspect.isfunction)
            if obj.__module__ == module.__name__ and not name.startswith("_")
        }
        registered = {
            v["adapter"].split(":")[1]
            for v in records.values()
            if (v["adapter"] or "").startswith(
                "data/" + module.__name__.split(".")[-1] + ".py:"
            )
        }
        assert functions == registered
    assert len(discover(records, venue="massive", kind="trade")) == 2


def test_lineage_search_includes_duplicates_and_derivatives():
    records = load_registry()
    prints = discover(records, lineage="coinbase.btcusd.trade")
    assert {
        "adapter.coinbase.trade",
        "flow.coinbase.trade",
        "v2.coinbase.trade",
        "pilot.coinbase.bar",
    } <= set(prints)
    assert {row["origin"] for row in prints.values()} == {"primary", "derived"}
    assert not discover(records, venue="bitstamp", kind="clock")
    assert not discover(records, kind="option_typo")
    assert set(
        discover(
            prints,
            venue="coinbase",
            kind="trade",
            instrument="BTC/USD",
            status="observed",
        )
    ) == {
        "adapter.coinbase.trade",
        "flow.coinbase.trade",
        "v2.coinbase.trade",
        "overlap.coinbase.rest",
        "overlap.coinbase.websocket",
    }


def dump(tmp_path, records):
    path = tmp_path / "sources.json"
    path.write_text(
        json.dumps(
            {"version": 1, "as_of_utc": "2026-12-30T05:00:00Z", "sources": records}
        )
    )
    return path


@pytest.mark.parametrize(
    "changes",
    [
        {"id": ""},
        {"venue": "x/../foo"},
        {"identity": " "},
        {"kind": 1},
        {"origin": "verified"},
        {"status": "working"},
        {"access": "ok"},
        {"lineage": "a..b"},
        {"evidence": "../other/test.py"},
        {"adapter": "../../danger.py:read"},
        {"reference": "http://example.com"},
        {"reference": "https://example.com/path?query=1"},
        {"reference": "https://user@example.com"},
        {"reference": "https://example.com/#details"},
        {"reference": "https://example.com\\extra"},
        {"cost_usd": 0},
        {"cost_basis": "per request"},
        {"cost_usd": True, "cost_basis": "per request"},
        {"cost_usd": -1, "cost_basis": "per request"},
        {"cost_usd": float("nan"), "cost_basis": "per request"},
        {"cost_usd": float("inf"), "cost_basis": "per request"},
        {"status": "proposed", "access": "unverified"},
        {"unknown_field": 123},
    ],
)
def test_invalid_path_fields(tmp_path, changes):
    row = load_registry()["v2.coinbase.book"] | changes
    with pytest.raises(ValueError):
        load_registry(dump(tmp_path, [row]))


def test_case_insensitive_hostname_leaves_path_unchanged(tmp_path):
    row = load_registry()["v2.coinbase.book"] | {
        "reference": "https://Docs.Example.COM/Books"
    }
    assert load_registry(dump(tmp_path, [row])) == {row["id"]: row}


def test_cost_quote_and_unique_ids(tmp_path):
    row = load_registry()["v2.coinbase.book"] | {
        "cost_usd": 0.0,
        "cost_basis": "per test request, 2026-12-30",
    }
    assert load_registry(dump(tmp_path, [row])) == {row["id"]: row}
    with pytest.raises(ValueError, match="Duplicate feed ID"):
        load_registry(dump(tmp_path, [row, row]))
    path = dump(tmp_path, [row])
    path.write_text(
        path.read_text().replace('"version": 1', '"version": 1, "version": 1')
    )
    with pytest.raises(ValueError, match="Duplicate JSON"):
        load_registry(path)
    del row["coverage"]
    with pytest.raises(ValueError):
        load_registry(dump(tmp_path, [row]))


@pytest.mark.parametrize(
    "change",
    [
        {"version": True},
        {"version": 2},
        {"sources": []},
        {"as_of_utc": "2026-12-01"},
        {"as_of_utc": "2026-13-01T00:00:00Z"},
    ],
)
def test_invalid_manifest(tmp_path, change):
    data = json.loads(DEFAULT.read_text()) | change
    path = tmp_path / "sources.json"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        load_registry(path)


def test_check_is_offline_and_missing_files_fail(tmp_path):
    row = load_registry()["v2.kraken.book"]
    with pytest.raises(ValueError, match="Missing"):
        check_evidence({row["id"]: row}, root=tmp_path)
    with pytest.raises(ValueError, match="Unknown adapter"):
        check_evidence({row["id"]: row | {"adapter": "v2/stream.py:missing"}})


def test_cli_filter_and_validation_error(capsys, tmp_path):
    main(["--kind", "notice", "--venue", "coinbase", "--json", "--check"])
    assert json.loads(capsys.readouterr().out) == discover(
        load_registry(), kind="notice", venue="coinbase"
    )
    main(["--kind", "clock"])
    assert "v2.kraken.clock" in capsys.readouterr().out
    with pytest.raises(SystemExit) as failure:
        main(["--registry", str(tmp_path / "missing.json")])
    assert failure.value.code == 2


def test_overlap_paths_share_primary_lineage_and_have_offline_evidence():
    records = load_registry()
    paired = {k: r for k, r in records.items() if k.startswith("overlap.")}
    assert set(paired) == {"overlap.coinbase.rest", "overlap.coinbase.websocket"}
    assert len({r["channel"] for r in paired.values()}) == 2
    for row in paired.values():
        assert row["status"] == "observed" and row["origin"] == "primary"
        assert row["lineage"] == "coinbase.btcusd.trade"
        assert row["adapter"] == "experiments/receipt_overlap.py:capture"
        assert row["evidence"] == "benchmarks/overlap/report.json"
    check_evidence(paired)
    row = records["v2.coinbase.trade"]
    check_evidence({"trade": row | {"adapter": "src/gte_ade/" + row["adapter"]}})


@pytest.mark.parametrize(
    "path",
    [
        "experiments/../data/blocked.py:fetch",
        "/experiments/blocked.py:fetch",
        "experiments//double.py:fetch",
        "experiments/code.py:obj.run",
        "experiments/safe.py:run:again",
        "experiments/../../outside.py:run",
    ],
)
def test_evidence_check_rejects_unsafe_adapter_even_for_direct_call(path, tmp_path):
    row = load_registry()["overlap.coinbase.rest"]
    with pytest.raises(ValueError, match="adapter"):
        check_evidence({"unsafe": row | {"adapter": path}}, root=tmp_path)


def test_experiment_cannot_escape_via_symlink(tmp_path):
    row = load_registry()["overlap.coinbase.websocket"]
    evidence = tmp_path / row["evidence"]
    evidence.parent.mkdir(parents=True)
    evidence.write_text("{}")
    code = tmp_path / "experiments/receipt_overlap.py"
    code.parent.mkdir()
    other = tmp_path / "other.py"
    other.write_text("async def capture(x): pass")
    code.symlink_to(other)
    with pytest.raises(ValueError, match="indirect"):
        check_evidence({"indirect": row}, root=tmp_path)
