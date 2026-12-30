"""Exercise the real parsers without network access or a moving API window."""

import hashlib
import json
from pathlib import Path

import httpx
import pandas as pd
import pytest

from gte_ade import history


def test_exchange_replay(tmp_path, monkeypatch):
    panel = Path(__file__).parents[1] / "data/pilot"
    manifest = json.loads((panel / "manifest.json").read_text())
    if not any((panel / item["file"]).exists() for item in manifest["requests"]):
        pytest.skip("Exact parser replay requires the original exchange responses")
    pending = {item["url"]: item for item in manifest["requests"]}

    def replay(url, params, timeout):
        request = httpx.Request("GET", url, params=params)
        source = pending.pop(str(request.url))
        raw = (panel / source["file"]).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == source["sha256"]
        return httpx.Response(200, request=request, content=raw)

    monkeypatch.setattr(history.httpx, "get", replay)
    monkeypatch.setattr(history.time, "sleep", lambda _: None)
    result = history.fetch(tmp_path)
    assert not pending
    expected = panel / "bars.csv"
    assert hashlib.sha256(expected.read_bytes()).hexdigest() == manifest["bars_sha256"]
    pd.testing.assert_frame_equal(
        result,
        pd.read_csv(expected, index_col=0, parse_dates=True),
        check_freq=False,
        check_dtype=False,
        rtol=1e-12,
        atol=1e-12,
    )


def test_published_aggregates():
    root = Path(__file__).parents[1] / "benchmarks"
    metrics = pd.read_csv(root / "metrics.csv", index_col=0)
    fees = pd.read_csv(root / "sensitivity.csv", index_col=0)
    folds = pd.read_csv(root / "folds.csv", index_col=0)
    diagnostics = json.loads((root / "diagnostics.json").read_text())
    assert metrics.n.eq(folds.n.sum()).all()
    delta = diagnostics["delta_bp2"]
    assert 1e8 * (metrics.mse.shared - metrics.mse.pair) == pytest.approx(delta)
    assert (folds.loss_diff_bp2 * folds.n).sum() / folds.n.sum() == pytest.approx(delta)
    for bps, net in fees.iterrows():
        expected = metrics.gross - bps * metrics.turnover / 10000
        pd.testing.assert_series_equal(net, expected, check_names=False)
    pd.testing.assert_series_equal(fees.loc[10], metrics.net, check_names=False)


def test_synthetic_exchange_responses(tmp_path, monkeypatch):
    """Run the three parsers without distributing any real venue's trades."""
    start = "2024-01-01"
    times = pd.date_range(start, periods=24, freq="h", tz="UTC")
    seconds = [int(t.timestamp()) for t in times]
    payloads = {
        "api.kraken.com": {
            "error": [],
            "result": {"XXBTZUSD": [[t, 1, 1, 1, "23", "2", "5", 4] for t in seconds]},
        },
        "www.bitstamp.net": {
            "data": {
                "ohlc": [
                    {"timestamp": str(t), "close": "24", "volume": "6"} for t in seconds
                ]
            }
        },
        "api.exchange.coinbase.com": [
            [t, 1, 1, 1, 25, 7] for t in reversed(seconds[1:])
        ],
    }

    def reply(url, params, timeout):
        request = httpx.Request("GET", url, params=params)
        return httpx.Response(200, request=request, json=payloads.pop(request.url.host))

    monkeypatch.setattr(history.httpx, "get", reply)
    monkeypatch.setattr(history.time, "sleep", lambda _: None)
    df = history.fetch(tmp_path, start=start, end="2024-01-02")
    assert not payloads and df.index.equals(times)
    assert df.kraken.eq(23).all() and df.kraken_volume.eq(5).all()
    assert df.bitstamp.eq(24).all() and df.bitstamp_volume.eq(6).all()
    assert df.coinbase.iloc[1:].eq(25).all() and df.coinbase_volume.iloc[1:].eq(7).all()
    assert df.coinbase.isna().sum() == 1 and pd.isna(df.coinbase.iloc[0])
