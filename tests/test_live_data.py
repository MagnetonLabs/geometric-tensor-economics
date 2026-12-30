"""Offline public-market REST and UTC clock checks. No account access."""

import httpx
import pandas as pd
import pytest

from gte_ade import live_data as live

NOW = pd.Timestamp("2026-02-08T14:25:19.123456Z")
QUOTE = {
    "bids": [["100", "1.5", 3]],
    "asks": [["101", "2", 4]],
    "time": NOW.isoformat(),
    "auction_mode": False,
}
BOOK_TIME = str(float(int(NOW.timestamp())))
BFX = {
    "bids": [dict(price="100", amount="1.5", timestamp=BOOK_TIME)],
    "asks": [dict(price="101", amount="2.0", timestamp=BOOK_TIME)],
}


def _mock_quote(monkeypatch, payload, *, duration=0.2, status=200):
    stamps = iter([NOW, NOW + pd.Timedelta(seconds=duration)])
    monkeypatch.setattr(live, "_now", stamps.__next__)

    def get(self, url):
        assert url in live.BOOKS.values()
        return httpx.Response(status, json=payload, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.Client, "get", get)


@pytest.mark.parametrize(
    ("venue", "payload"),
    [
        ("coinbase", QUOTE),
        (
            "bitstamp",
            {
                "bids": [["99", "7"], ["100", "1.5"]],
                "asks": [["101", "2"], ["110", "1"]],
                "microtimestamp": str(NOW.value // 1000),
                "timestamp": str(int(NOW.timestamp())),
            },
        ),
        ("bitfinex", BFX),
    ],
)
def test_top_level_and_timestamps(monkeypatch, venue, payload):
    _mock_quote(monkeypatch, payload)
    q = live.top_of_book(venue)
    assert (q["bid"], q["ask"], q["bid_size"], q["ask_size"]) == (100, 101, 1.5, 2)
    assert q["requested_at"] == NOW.isoformat()
    assert q["received_at"] == (NOW + pd.Timedelta(milliseconds=200)).isoformat()
    stamp = NOW.floor("s") if venue == "bitfinex" else NOW
    assert q["exchange_time"] == stamp.isoformat()
    assert not q["stale"] and q["stale_reason"] is None


@pytest.mark.parametrize("stamp", [None, "100.0"])
def test_inconsistent_timestamps_not_trusted(monkeypatch, stamp):
    _mock_quote(monkeypatch, dict(BFX, asks=[dict(BFX["asks"][0], timestamp=stamp)]))
    q = live.top_of_book("bitfinex")
    assert q["exchange_time"] is None
    assert q["stale"] and q["stale_reason"] == "missing_exchange_time"


@pytest.mark.parametrize(
    ("age", "duration", "reason"),
    [
        (6, 0.3, "old_quote"),
        (-2, 0.1, "future_exchange_time"),
        (0, 5.1, "invalid_round_trip"),
        (0, -1, "invalid_round_trip"),
    ],
)
def test_stale_book(monkeypatch, age, duration, reason):
    stamp = NOW - pd.Timedelta(seconds=age)
    _mock_quote(monkeypatch, dict(QUOTE, time=stamp.isoformat()), duration=duration)
    q = live.top_of_book("coinbase")
    assert q["stale"] and q["stale_reason"] == reason


@pytest.mark.parametrize(
    "payload",
    [
        dict(QUOTE, bids=[]),
        dict(QUOTE, bids=[["102", "2", 5]]),
        dict(QUOTE, asks=[["100", "5", 5]]),
        dict(QUOTE, bids=[["NaN", "1", 1]]),
        dict(QUOTE, asks=[["101", "inf", 4]]),
        dict(QUOTE, asks=[["101", "0", 2]]),
        dict(QUOTE, time="2026-02-08"),
        dict(QUOTE, auction_mode=True),
    ],
)
def test_invalid_book(monkeypatch, payload):
    _mock_quote(monkeypatch, payload)
    with pytest.raises(ValueError, match="Invalid coinbase book"):
        live.top_of_book("coinbase")


def test_no_retries_or_arbitrary_destinations(monkeypatch):
    _mock_quote(monkeypatch, {}, status=429)
    with pytest.raises(ValueError, match="Unsupported"):
        live.top_of_book("other")
    with pytest.raises(httpx.HTTPStatusError):
        live.top_of_book("coinbase")


def test_utc_completed_candles(monkeypatch):
    monkeypatch.setattr(live, "_now", lambda: NOW)
    stop = int(NOW.floor("h").timestamp())
    start = stop - 96 * 3600
    calls = []

    def get(self, url):
        q = httpx.URL(url)
        calls.append(q.host)
        if q.host == "api-pub.bitfinex.com":
            scale = 1000
            data = [[start * scale, 1, 3, 4, 1, 6]]
        else:
            scale = 1
            if q.host == "www.bitstamp.net":
                rows = [dict(timestamp=str(start), close="2", volume="5")]
                data = {"data": {"pair": "BTC/USD", "ohlc": rows}}
            else:
                data = [[start, 1, 4, 1, 1, 4], [stop - 3600, 1, 4, 1, 1, 4]]
        assert int(q.params["start"]) == start * scale
        assert int(q.params["end"]) == stop * scale - 1
        return httpx.Response(200, json=data, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.Client, "get", get)
    df = live.latest_bars(NOW.tz_convert("Asia/Kathmandu"))
    assert len(calls) == 3
    assert df.shape == (96, 6)
    assert df.index.name == "start"
    assert df.index[0] == NOW.floor("h") - pd.Timedelta(hours=96)
    assert df.index[-1] == NOW.floor("h") - pd.Timedelta(hours=1)
    assert df.iloc[0].tolist() == [1, 4, 2, 5, 3, 6]
    assert df.iloc[1:-1].isna().all().all()
    assert df.iloc[-1].isna().tolist() == [False, False, True, True, True, True]
    assert df.attrs["receipts"].keys() == live.BOOKS.keys()
    for receipt in df.attrs["receipts"].values():
        assert receipt["requested_at"] == receipt["received_at"] == NOW.isoformat()
        assert len(receipt["sha256"]) == 64


def test_bad_cutoffs(monkeypatch):
    monkeypatch.setattr(live, "_now", lambda: NOW)
    with pytest.raises(ValueError, match="timezone-aware"):
        live.latest_bars(NOW.tz_localize(None))
    with pytest.raises(ValueError, match="future"):
        live.latest_bars(NOW + pd.Timedelta(days=1))
