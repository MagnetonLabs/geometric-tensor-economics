"""Offline quality gates for the concurrent public BTC/USD observation."""

import hashlib
import json
import threading

import httpx
import pandas as pd
import pytest

from gte_ade import books

NOW = pd.Timestamp("2026-01-01T00:00:02Z")
SEC = int(NOW.timestamp())
COINBASE = {
    "time": "2026-01-01T00:00:01.123456789Z",
    "auction_mode": False,
    "bids": [["100.01", "0.20000001", 3], ["99.00", "2.50", 4]],
    "asks": [["101.00", "0.70000000", 2], ["101.10", "1", 1]],
}
BITSTAMP = {
    "timestamp": str(SEC - 1),
    "microtimestamp": str((SEC - 1) * 1_000_000 + 3000),
    "bids": [["100.00", "0.1"]],
    "asks": [["101.00", "0.3"]],
}
BITFINEX = {
    "bids": [
        {"price": "100", "amount": "2", "timestamp": f"{SEC}.0"},
        {"price": "99", "amount": "1", "timestamp": f"{SEC - 2}.0"},
    ],
    "asks": [{"price": "101", "amount": "0.4", "timestamp": f"{SEC - 1}.0"}],
}
BODIES = {
    venue: json.dumps(book).encode()
    for venue, book in [
        ("coinbase", COINBASE),
        ("bitstamp", BITSTAMP),
        ("bitfinex", BITFINEX),
    ]
}


def _mock(mark, handler):
    client = httpx.Client
    mark.setattr(books, "_now", lambda: NOW)
    mark.setattr(
        httpx,
        "Client",
        lambda **kw: client(transport=httpx.MockTransport(handler), **kw),
    )


def test_concurrent_gets_and_provenance(monkeypatch):
    barrier = threading.Barrier(3, timeout=3)
    seen = []
    sources = {url: venue for venue, url in books.URLS.items()}

    def respond(request):
        assert request.method == "GET"
        assert "authorization" not in request.headers
        venue = sources[str(request.url)]
        seen.append(venue)
        barrier.wait()  # No response until all three requests are outstanding.
        return httpx.Response(200, content=BODIES[venue])

    _mock(monkeypatch, respond)
    result = books.snapshot()
    assert sorted(seen) == sorted(result) == ["bitfinex", "bitstamp", "coinbase"]
    for venue, book in result.items():
        assert book["venue"] == venue
        assert book["pair"] == "BTC/USD"
        assert book["sha256"] == hashlib.sha256(BODIES[venue]).hexdigest()
        assert book["requested_at"] == book["received_at"] == NOW.isoformat()
        assert pd.Timestamp(book["exchange_time"]).tzinfo is not None
    assert result["coinbase"]["bids"] == [["100.01", "0.20000001"], ["99.00", "2.50"]]
    assert result["coinbase"]["exchange_time"] == "2026-01-01T00:00:01.123456789+00:00"
    assert result["bitstamp"]["exchange_time"] == "2026-01-01T00:00:01.003000+00:00"
    assert result["bitfinex"]["exchange_time"] == "2026-01-01T00:00:00+00:00"


def test_isolate_failed_venues_without_retry(monkeypatch):
    requests = []

    def respond(request):
        requests.append(request)
        if str(request.url) == books.URLS["coinbase"]:
            raise httpx.ReadTimeout("timed out")
        if str(request.url) == books.URLS["bitfinex"]:
            return httpx.Response(429)
        return httpx.Response(200, content=BODIES["bitstamp"])

    _mock(monkeypatch, respond)
    result = books.snapshot()
    assert len(requests) == 3
    assert "ReadTimeout" in result["coinbase"]["error"]
    assert "429" in result["bitfinex"]["error"]
    assert result["bitstamp"]["asks"] == BITSTAMP["asks"]


def test_depth_and_numeric_precision():
    size = "0.100000000000000001"
    payload = dict(BITSTAMP, asks=[[101 + k, "0.1"] for k in range(books.DEPTH + 10)])
    body = json.dumps(payload).replace('"0.1"', size)
    out = books._decode("bitstamp", body.encode(), NOW, NOW)
    assert len(out["asks"]) == books.DEPTH
    assert out["asks"][0] == ["101", size]


@pytest.mark.parametrize(
    "override",
    [
        {"bids": []},
        {"bids": [["100", "0", 1]]},
        {"bids": [["100", "nan", 1]]},
        {"bids": [["100", "inf", 1]]},
        {"bids": [["100", "-1", 1]]},
        {"bids": [["100", "1", False]]},
        {"bids": [["100", "1", 0]]},
        {"bids": [["100", "1"]]},
        {"bids": [["101", "1", 1]]},
        {"asks": [["99", "1", 1]]},
        {"asks": [["105", "1", 1], ["104", "1", 1]]},
        {"asks": [["105", "1", 1], ["105.0", "2", 2]]},
        {"time": "2026-01-01T00:00:01"},
        {"time": "2026-01-01T00:00:04Z"},
        {"time": "2025-12-31T23:59:56Z"},
        {"auction_mode": True},
    ],
)
def test_reject_bad_books(override):
    body = json.dumps(dict(COINBASE, **override)).encode()
    with pytest.raises(ValueError):
        books._decode("coinbase", body, NOW, NOW)


@pytest.mark.parametrize(
    ("venue", "bad"),
    [
        ("bitstamp", dict(BITSTAMP, timestamp="10")),
        ("bitstamp", dict(BITSTAMP, microtimestamp="1.1234")),
        ("bitfinex", dict(BITFINEX, asks=[{"price": "101", "amount": "1"}])),
        (
            "bitfinex",
            dict(
                BITFINEX, asks=[{"price": "101", "amount": "1", "timestamp": SEC + 2}]
            ),
        ),
        (
            "bitfinex",
            dict(
                BITFINEX, asks=[{"price": "101", "amount": "1", "timestamp": SEC - 6}]
            ),
        ),
        ("coinbase", []),
    ],
)
def test_malformed_response_isolated(venue, bad, monkeypatch):
    monkeypatch.setattr(books, "_now", lambda: NOW)
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=bad))
    ) as client:
        result = books._fetch(client, venue)
    assert set(result) == {"venue", "error"}
    assert result["venue"] == venue and result["error"]


def test_reject_ambiguous_json():
    malformed = b'{"asks": [], ' + BODIES["coinbase"][1:]
    with pytest.raises(ValueError, match="duplicate JSON field"):
        books._decode("coinbase", malformed, NOW, NOW)


@pytest.mark.parametrize("elapsed", [-1, 6])
def test_reject_invalid_local_clock(elapsed):
    with pytest.raises(ValueError, match="invalid round trip"):
        books._decode(
            "coinbase", BODIES["coinbase"], NOW, NOW + pd.Timedelta(seconds=elapsed)
        )
