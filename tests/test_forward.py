"""Synthetic observations only. No public data, orders, or real waiting."""

import hashlib
import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace

import httpx
import numpy as np
import pandas as pd
import pytest

from gte_ade import forward as fw
from gte_ade.discovery import MODELS, VENUES

T = pd.Timestamp("2026-01-01", tz="UTC")
H = pd.Timedelta(hours=1)
SEC = pd.Timedelta(seconds=1)


def _panel():
    idx = pd.date_range(T - 400 * H, periods=550, freq="h", name="start")
    rng = np.random.default_rng(351)
    frame = pd.DataFrame(index=idx)
    for name in VENUES:
        frame[name] = 10000 * np.exp(rng.normal(0, 0.002, len(frame)).cumsum())
        frame[name + "_volume"] = rng.uniform(2, 100, len(frame))
    return frame


@pytest.fixture
def run(monkeypatch, tmp_path):
    frame = _panel()
    panel = frame.iloc[:250]
    report = dict(
        panel_sha256=hashlib.sha256(panel.to_csv().encode()).hexdigest(),
        validation=dict(
            models=dict(gte=dict(margin_bp=0), baseline=dict(margin_bp=10))
        ),
    )
    case = SimpleNamespace(
        time=T + H + 2 * SEC,
        book={},
        frame=frame,
        panel=panel,
        report=report,
        study=fw.Study(panel, report),
        db=tmp_path / "db.sqlite3",
        calls=[],
    )

    def quote(venue):
        case.calls.append(venue)
        stamp = case.time.isoformat()
        return (
            dict(
                bid=9999.0,
                ask=10000.0,
                bid_size=2,
                ask_size=1,
                requested_at=stamp,
                received_at=stamp,
                exchange_time=stamp,
                stale=False,
            )
            | case.book
        )

    def bars(asof):
        case.calls.append(asof)
        sample = case.frame.loc[asof - 96 * H : asof - H].copy()
        sample.attrs["receipts"] = {"coinbase": {"received_at": case.time.isoformat()}}
        return sample

    def capture(i, delay=2):
        case.time = T + (i + 1) * H + delay * SEC
        return case.study.capture(case.db)

    def events(kind):
        with closing(sqlite3.connect(case.db)) as db:
            return [
                (pd.Timestamp(t), json.loads(p))
                for t, p in db.execute(
                    "SELECT stamp, payload FROM events WHERE kind=? ORDER BY seq",
                    (kind,),
                )
            ]

    monkeypatch.setattr(fw, "_now", lambda: case.time)
    monkeypatch.setattr(fw.live_data, "top_of_book", quote)
    monkeypatch.setattr(fw.live_data, "latest_bars", bars)
    case.capture, case.events = capture, events
    return case


def _force_signal(monkeypatch):
    # 25 bp exceeds the 10 bp fee hurdle alone but misses the extra 10 bp margin.
    monkeypatch.setattr(
        fw, "predict_live", lambda model, row: dict.fromkeys(MODELS, 0.0025)
    )


def test_restart_and_audit(run):
    assert {"backtest.py", "uv.lock"} <= run.study.config["code_sha256"].keys()
    first = run.capture(0)
    expected = first["forecast"]
    run.study = fw.Study(run.panel, run.report)
    second = run.capture(0)
    assert second["repeated"] and second["forecast"] == expected
    assert run.calls == ["coinbase", T + H]
    assert run.events("forecast") == [(T, expected)]
    assert run.events("candles")[0][1]["receipts"]["coinbase"]
    assert set(expected["scores"]["adaptive"]) == set(MODELS)
    assert set(expected["targets"]) == {
        "frozen.gte",
        "adaptive.gte",
        "frozen.baseline",
        "adaptive.baseline",
    }
    with closing(sqlite3.connect(run.db)) as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM events")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("UPDATE events SET recorded_at='x'")
    run.study.config["version"] += 1
    with pytest.raises(ValueError, match="configuration"):
        run.capture(1)
    with pytest.raises(ValueError, match="report differ"):
        fw.Study(run.panel, run.report | {"panel_sha256": ""})


def test_maturation_before_learning_and_frozen_control(run):
    first = run.capture(0)["forecast"]
    for i in range(1, 7):
        assert bool(run.capture(i)["forecast"]["targets"]) == (i == 6)
    assert not run.events("label")
    matured = run.capture(7)
    assert matured["labels_added"] == 1
    [(decision, label)] = run.events("label")
    marks = run.frame.coinbase
    assert decision == T
    assert label["y"] == pytest.approx(marks[T + 7 * H] / marks[T + H] - 1)
    assert matured["forecast"]["fits"]["adaptive"] == first["fits"]["frozen"]
    after = run.capture(8)["forecast"]
    assert after["fits"]["frozen"] == first["fits"]["frozen"]
    assert (
        after["fits"]["adaptive"]["n_train"] == first["fits"]["frozen"]["n_train"] + 1
    )
    assert after["fits"]["adaptive"]["last_exit"] == (T + 7 * H).isoformat()
    assert after["scores"]["adaptive"]["gte"] != after["scores"]["frozen"]["gte"]
    assert len(run.events("forecast")) == 9
    assert len(run.events("label")) == 2


def test_book_paper_path_and_no_reconstructed_entries(run, monkeypatch):
    _force_signal(monkeypatch)
    run.capture(0)
    entry = run.capture(1)["paper"]
    key = "adaptive.gte"
    assert entry["accounts"][key]["cash"] == pytest.approx(4995)
    assert entry["actions"][key][0]["btc"] == 0.5
    assert entry["actions"][key][0]["side"] == "buy"
    assert not entry["actions"]["frozen.baseline"]
    # Intervening missed hours never synthesize signals or fills.
    run.capture(6)
    exit_ = run.capture(7)["paper"]
    sell, buy = exit_["actions"][key]
    assert sell["side"] == "sell" and buy["side"] == "buy"
    assert sell["price"] == 9999 and buy["price"] == 10000
    assert sell["net_usd"] == pytest.approx(0.5 * 9999 * 0.999 - 5000 * 1.001)
    assert exit_["accounts"][key]["closed"] == 1
    assert len(run.events("missed")) == 4
    assert len(run.events("forecast")) == 4
    # An unobserved exit prevents inferring future funding.
    run.capture(18)
    blocked = run.capture(19)["paper"]
    assert blocked["accounts"][key]["blocked"]
    assert all(a["status"] == "blocked" for a in blocked["actions"][key])
    assert run.events("paper")[2][1]["actions"][key][0]["reason"] == "missed_hour"


@pytest.mark.parametrize(
    "book, delay,reason",
    [
        (dict(stale=True), 2, "stale"),
        (dict(ask_size=0.499), 2, "insufficient_size"),
        (dict(ask=10200), 2, "wide_spread"),
        ({}, 31, "late"),
        (dict(exchange_time=(T + 2 * H - SEC).isoformat()), 2, "pre_boundary"),
    ],
)
def test_invalid_boundary_quote_never_fills(run, monkeypatch, book, delay, reason):
    _force_signal(monkeypatch)
    run.capture(0)
    run.book = book
    event = run.capture(1, delay)["paper"]
    [action] = event["actions"]["frozen.gte"]
    assert (action["status"], action["reason"]) == ("unfilled", reason)
    assert event["accounts"]["frozen.gte"]["cash"] == fw.CAPITAL


def test_missed_entry_and_book_failure(run, monkeypatch):
    _force_signal(monkeypatch)
    run.capture(0)
    run.capture(6)
    first = run.events("paper")[0][1]
    assert first["actions"]["adaptive.gte"][0]["reason"] == "missed_hour"

    def unavailable(*args):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(fw.live_data, "top_of_book", unavailable)
    monkeypatch.setattr(fw.live_data, "latest_bars", unavailable)
    status = run.capture(7)
    assert status["hour"]["problem"] == "missing_book"
    assert status["paper"]["actions"]["adaptive.gte"][0]["reason"] == "missing_book"
    assert status["forecast"]["status"] == "bars_unavailable"
    assert not run.events("label")


def test_missing_marks_and_later_first_observed_label(run):
    run.capture(0)
    original = run.frame.at[T + H, "coinbase"]
    run.frame.at[T + H, "coinbase"] = np.nan
    assert run.capture(7)["forecast"]["status"] == "input_gap"
    assert not run.events("label")
    run.frame.at[T + H, "coinbase"] = original
    run.capture(8)
    assert run.events("label")[0][1]["entry"] == original
    assert run.events("forecast")[1][1] == {"status": "input_gap"}


def test_expired_labels_and_too_late_forecast(run, monkeypatch):
    run.capture(0)
    run.capture(100)
    assert run.events("label")[0][1]["reason"] == "expired"
    assert run.events("label")[0][1]["y"] is None
    original = fw.live_data.latest_bars

    def slow(asof):
        run.time += H
        return original(asof)

    monkeypatch.setattr(fw.live_data, "latest_bars", slow)
    assert run.capture(102)["forecast"] == dict(status="late_forecast")


def test_restart_after_book_keeps_first_observation(run, monkeypatch):
    _force_signal(monkeypatch)
    run.capture(0)

    def crash(asof):
        raise RuntimeError("interrupted")

    with monkeypatch.context() as temporary:
        temporary.setattr(fw.live_data, "latest_bars", crash)
        with pytest.raises(RuntimeError, match="interrupted"):
            run.capture(1)
    run.book = {"stale": True}
    result = run.capture(1, delay=45)
    assert result["hour"]["problem"] is None
    assert result["forecast"]["status"] == "ok"
    assert run.calls.count("coinbase") == 2
    assert len(run.events("paper")) == 1
    assert result["paper"]["actions"]["adaptive.gte"][0]["status"] == "paper_fill"


def test_cli_bounds_and_hourly_steps(run, monkeypatch, tmp_path):
    report = tmp_path / "report.json"
    report.write_text(json.dumps(run.report))
    monkeypatch.setattr(fw, "REPORT", report)
    monkeypatch.setattr(fw.validation_data, "verify", lambda: run.panel)

    wakes = []

    def wait(seconds):
        wakes.append(seconds)
        if len(wakes) == 1:
            seconds -= 10
        run.time += pd.Timedelta(seconds=seconds)

    monkeypatch.setattr(fw.time, "sleep", wait)
    with pytest.raises(SystemExit):
        fw.main(["--steps", "0"])
    fw.main(["--steps", "2", "--database", str(run.db)])
    assert wakes[-1] == 10
    assert [t for t, _ in run.events("forecast")] == [T, T + H]


def test_exact_deadline_is_late_and_cannot_enter(run, monkeypatch):
    _force_signal(monkeypatch)
    original = fw.live_data.latest_bars

    def deadline(asof):
        run.time = T + 2 * H
        return original(asof)

    monkeypatch.setattr(fw.live_data, "latest_bars", deadline)
    assert run.capture(0)["forecast"] == {"status": "late_forecast"}
    with closing(sqlite3.connect(run.db)) as db:
        (stamp,) = db.execute(
            "SELECT recorded_at FROM events WHERE kind='forecast'"
        ).fetchone()
    assert stamp == (T + 2 * H).isoformat()
    assert not run.capture(1)["paper"]["actions"]["adaptive.gte"]
    with pytest.raises(ValueError, match="position"):
        fw._account({}, -0.5, {}, None, T)
