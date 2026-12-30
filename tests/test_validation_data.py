"""Offline end-to-end checks for validation API pages, gaps and integrity."""

import json

import httpx
import pandas as pd
import pytest

from gte_ade import validation_data as vd


def test_hourly_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(vd, "PAGES", dict.fromkeys(vd.PAGES, 3))
    monkeypatch.setattr(vd.time, "sleep", lambda _: None)
    start = 1735689600
    dt = vd.HOUR
    calls = []

    def request(self, url):
        q = httpx.URL(url)
        calls.append(q)
        params = q.params
        if q.host == "api-pub.bitfinex.com":
            since = int(params["start"]) // 1000
            until = (int(params["end"]) + 1) // 1000
            assert int(params["end"]) % 1000 == 999
            rows = [[t * 1000, 3, 13, 16, 2, 30] for t in range(since, until, dt)]
        else:
            since, until = int(params["start"]), int(params["end"]) + 1
            if q.host == "api.exchange.coinbase.com":
                # Descending, one extra earlier candle and a gap.
                assert params["granularity"] == "3600"
                rows = [
                    [t, 3, 12, 4, 11, 10]
                    for t in reversed(range(since - dt, until, dt))
                    if t != start + dt
                ]
            else:
                assert q.host == "www.bitstamp.net"
                assert int(params["limit"]) == (until - since) // dt
                ohlc = [
                    dict(timestamp=str(t), close="12", volume="20")
                    for t in range(since, until, dt)
                ]
                rows = {"data": {"pair": "BTC/USD", "ohlc": ohlc}}
        assert (since, until) in [
            (start, start + 3 * dt),
            (start + 2 * dt, start + 4 * dt),
        ]
        return httpx.Response(200, json=rows, request=httpx.Request("GET", q))

    monkeypatch.setattr(httpx.Client, "get", request)
    out = tmp_path / "study"
    df = vd.fetch(out, "2025-01-01", "2025-01-01T04:00:00Z")
    assert len(calls) == 6 and df.shape == (4, 6)
    assert df.index.equals(pd.date_range("2025-01-01", periods=4, freq="h", tz="UTC"))
    assert df.index.name == "start"
    assert df.iloc[0].tolist() == [11, 10, 12, 20, 13, 30]
    assert df.coinbase.isna().tolist() == [False, True, False, False]
    assert df.coinbase_volume.isna().equals(df.coinbase.isna())
    m = json.loads((out / "manifest.json").read_bytes())
    assert len(m["requests"]) == 6
    assert m["coverage"]["coinbase"]["present"] == 3
    pd.testing.assert_frame_equal(vd.verify(out), df)
    assert len(calls) == 6
    with pytest.raises(FileExistsError):
        vd.fetch(out)
    (out / "bars.csv").write_bytes(b"invalid")
    with pytest.raises(ValueError, match="Panel digest"):
        vd.verify(out)
    (out / m["requests"][0]["file"]).write_bytes(b"invalid")
    with pytest.raises(ValueError, match="Request or digest"):
        vd.verify(out)


def test_overlap_must_agree(monkeypatch):
    monkeypatch.setattr(vd, "PAGES", {"coinbase": 2})
    pages = iter(
        [
            [[0, 1, 1, 1, 1, 2], [3600, 1, 1, 1, 1, 2]],
            [[3600, 1, 1, 1, 2, 2], [7200, 1, 1, 1, 1, 2]],
        ]
    )
    with pytest.raises(ValueError, match="inconsistent overlap"):
        vd._assemble(
            "1970-01-01", "1970-01-01T03:00:00Z", lambda *_: json.dumps(next(pages))
        )


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [[1, 9, 10, 12, 8, 4]],
        [[3600000, 9, 10, 12, 8, 4]],
        [[0, 9, 10, 12, 8, -1]],
        [[0, 9, 0, 12, 8, 4]],
        [[0, 9, "NaN", 12, 8, 4]],
        [[0, 9, 10, 12, 8, 4], [0, 9, 11, 12, 8, 4]],
    ],
)
def test_reject_bad_pages(rows):
    with pytest.raises(ValueError):
        vd._page("bitfinex", rows, 0, 3600)


def test_rate_limit_retry(monkeypatch):
    waits = []
    monkeypatch.setattr(vd.time, "sleep", waits.append)
    replies = iter([429, 503, 200])

    def respond(request):
        return httpx.Response(
            next(replies), request=request, json=[1], headers={"Retry-After": "120"}
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert vd._download(client, "https://example.org") == b"[1]"
    assert waits == [120, 120]


@pytest.mark.parametrize("end", ["2024-01-01", "2025-01-01T01:01Z", "2089-01-01"])
def test_invalid_window(end):
    with pytest.raises(ValueError):
        vd._assemble("2025-01-01", end, None)
