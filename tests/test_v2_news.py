import hashlib
import json
from dataclasses import asdict, replace

import httpx
import pytest

from gte_ade.v2 import news

V = news.Version("wire", "issuer", "event-1", "revision-1")
A = news.Receipt(V, "a" * 64, "left", "clock", 100, 200, 150)
B = replace(A, observer="right", mono_ns=120, utc_ns=220)


def matches(rows, cutoff=150, observers=("left", "right")):
    return news.match_as_of(
        rows, observers=observers, cutoff_ns=cutoff, clock_id="clock"
    )


def test_receipts_arrival_is_the_boundary_and_later_conflicts_are_causal():
    correction = replace(B, content_sha256="b" * 64, mono_ns=121)
    rows = [correction, B, A]
    assert matches(rows, 99) == []
    (pending,) = matches(rows, 119)
    assert pending.status == "missing" and pending.missing == ("right",)
    assert pending.available_ns is None and pending.content_sha256 is None
    (matched,) = matches(rows, 120)
    assert matched.status == "matched"
    assert matched.first_ns == (("left", 100), ("right", 120))
    assert matched.available_ns == 120 and matched.content_sha256 == A.content_sha256
    (bad,) = matches(rows, 121)
    assert bad.status == "ambiguous" and bad.available_ns is None
    assert bad.repeats == 0 and bad.content_sha256 is None
    assert matches(rows, 120) == matches([A, B], 120)


def test_earliest_receipt_ties_and_retransmission():
    rows = [replace(A, mono_ns=145), B, B, A, replace(B, observer="ignored")]
    (m,) = matches(rows)
    assert m.status == "matched" and m.repeats == 2
    assert m.available_ns == 120
    assert matches(rows[::-1]) == [m]
    assert matches([A, A])[0].missing == ("right",)
    assert matches([A, replace(B, mono_ns=100)])[0].available_ns == 100
    assert matches(rows, observers=("left", "right", "third"))[0].missing == ("third",)


@pytest.mark.parametrize("field", ["source", "publisher", "canonical_id", "revision"])
def test_never_join_across_identifiers(field):
    changed = replace(V, **{field: "new"})
    rows = [A, replace(B, version=changed)]
    assert len(matches(rows)) == 2
    assert all(m.status == "missing" for m in matches(rows))
    both = matches(rows + [B, replace(A, version=changed)])
    assert len(both) == 2 and all(m.status == "matched" for m in both)
    with pytest.raises(ValueError):
        replace(V, **{field: " "})


def test_timestamps_and_sessions():
    with pytest.raises(ValueError, match="sessions"):
        matches([A, replace(B, clock_id="other")])
    assert matches([A, replace(B, source_ns=151)])[0].status == "ambiguous"
    future = replace(B, source_ns=B.utc_ns + 1)
    assert matches([A, future])[0].status == "clock_conflict"
    assert matches([A, future])[0].available_ns is None
    with pytest.raises(ValueError):
        matches([A, B], cutoff=True)
    for obs in [("left",), ("left", "left"), ("left", " "), "ab"]:
        with pytest.raises(ValueError):
            matches([A, B], observers=obs)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"mono_ns": None},
        {"mono_ns": False},
        {"utc_ns": -1},
        {"source_ns": 2.5},
        {"version": None},
        {"content_sha256": "a" * 63},
        {"content_sha256": "g" * 64},
        {"clock_id": ""},
        {"observer": " "},
    ],
)
def test_missing_or_invalid_records(kwargs):
    with pytest.raises(ValueError):
        replace(A, **kwargs)


def payload():
    page = news.PAGES["status.kraken.com"]
    update = {
        "incident_id": "A",
        "id": "U1",
        "status": "investigating",
        "body": "notice",
        "created_at": "2025-01-01T00:00:00Z",
        "display_at": "2025-01-01T01:00:01+01:00",
        "updated_at": "2025-01-01T00:00:02Z",
    }
    return {
        "page": {"id": page},
        "incidents": [{"id": "A", "page_id": page, "incident_updates": [update]}],
    }


def test_status_adapter_and_json_replay(monkeypatch):
    timestamps = iter([40, 90])
    monkeypatch.setattr(
        news,
        "time",
        type(
            "Stub",
            (),
            {
                "monotonic_ns": lambda: next(timestamps),
                "time_ns": lambda: 1735689605000000000,
            },
        ),
    )

    def handler(req):
        assert req.url.host == "status.kraken.com"
        assert req.url.path in ["/api/v2/summary.json", "/api/v2/incidents.json"]
        return httpx.Response(200, json=payload())

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        rows = [
            r
            for path in news.ENDPOINTS
            for r in news.collect(client, "status.kraken.com", path, clock_id="clock")
        ]
        with pytest.raises(ValueError):
            news.collect(client, "example.org", "incidents", clock_id="clock")
    assert rows[0].version == news.Version(
        "statuspage-v2", "status.kraken.com", "A", "U1"
    )
    assert rows[0].source_ns == 1735689602000000000
    assert (
        rows[0].content_sha256
        == hashlib.sha256(b'["investigating","notice"]').hexdigest()
    )
    saved = [json.dumps(asdict(row)) for row in rows]
    assert all("notice" not in line for line in saved)
    replayed = [news.Receipt.from_json(line) for line in saved]
    assert replayed == rows
    assert matches(replayed, 89, news.PATHS)[0].status == "missing"
    assert matches(replayed, 90, news.PATHS)[0].available_ns == 90


@pytest.mark.parametrize(
    "field,bad",
    [
        ("incident_id", "B"),
        ("id", ""),
        ("status", None),
        ("body", " "),
        ("updated_at", "2025-01-01T00:00:00"),
        ("updated_at", "00:00:00Z"),
    ],
)
def test_malformed_updates(field, bad):
    document = payload()
    document["incidents"][0]["incident_updates"][0][field] = bad
    with pytest.raises(ValueError):
        list(news._updates(document, "status.kraken.com"))


def test_misrouted_responses_do_not_create_events():
    with pytest.raises(ValueError):
        list(news._updates(payload(), "status.coinbase.com"))
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(302, headers={"location": "https://example.org"})
        ),
        follow_redirects=True,
    ) as client:
        with pytest.raises(httpx.HTTPStatusError):
            news.collect(client, "status.kraken.com", "incidents", clock_id="clock")
