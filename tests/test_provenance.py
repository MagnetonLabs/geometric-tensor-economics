"""Constructed release, trade and distributor fixtures. No network or production keys."""

import hashlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import httpx
import pandas as pd
import pytest

from gte_ade.data import Event, fred_vintages, sec_facts
from gte_ade.data.provenance import (
    Body,
    BodyCapture,
    Clock,
    Identity,
    Stamp,
    identify,
    load,
    record,
    resolve,
    save,
)

T = datetime(2025, 1, 1, tzinfo=UTC)
N = pd.Timestamp(T).value


def stamp(i, bound=None):
    return Stamp("session", i, N + i, bound)


def trade(tid=340, price=96000.0, source="coinbase", at=T):
    return Event(
        source,
        "BTC-USD",
        at,
        at,
        dict(trade_id=tid, price=price, size=0.01, maker_side="sell"),
    )


def row(
    event=None,
    t=5,
    *,
    cost=None,
    identity=None,
    parents=(),
    path="primary",
    bound=None,
    raw=b"one",
):
    return record(
        event or trade(),
        observer=path,
        body=Body(stamp(t, bound), hashlib.sha256(raw).hexdigest()),
        ready=stamp(t + 1, bound),
        cost_usd_micros=cost,
        identity=identity,
        parents=parents,
    )


def test_later_conflict_cannot_change_earlier_snapshot_or_be_counted_twice():
    upstream = Identity("issuer", "event", "1")
    a = row(cost=0, parents=(upstream,))
    b = row(
        trade(source="mirror"),
        t=8,
        identity=a.identity,
        parents=(upstream,),
        path="secondary",
        raw=b"two",
    )
    c = row(trade(price=96001.0), t=10)
    rows = [c, b, a]
    assert resolve(rows, stamp(5)) == []
    assert resolve(rows, stamp(6))[0].status == "unique"
    found = resolve(rows, stamp(9))
    assert len(found) == 1 and found[0].status == "repeat"
    assert found[0].first == a and found[0].records == (a, b)
    assert a.cost_usd_micros == 0 and b.cost_usd_micros is None
    assert a.body.sha256 != b.body.sha256
    assert a.normalized_sha256 == b.normalized_sha256
    conflict = resolve(rows, stamp(11))[0]
    assert conflict.status == "conflict" and conflict.first is None
    assert conflict.records == (a, b, c)
    # Verify normalized binding without aliasing mutable fields.
    e = trade()
    fresh = a.bind(e)
    assert fresh.available_at.value == N + 6
    e.fields["size"] = 77
    assert fresh.fields["size"] == 0.01
    with pytest.raises(ValueError):
        a.bind(e)
    with pytest.raises(ValueError):
        b.bind(trade())


def test_model_receipt_and_processing_boundaries():
    delayed = replace(trade(), available_at=T + timedelta(seconds=1))
    r = row(delayed, t=100, bound=1)
    assert resolve([r], stamp(10**9 - 1)) == []
    assert resolve([r], stamp(10**9))[0].first == r
    # UTC advanced but the event has not arrived on the local clock.
    assert not resolve([r], Stamp("session", 99, N + 10**10))
    assert not resolve([r], Stamp("session", 100, N + 10**10))
    r = row(t=100, bound=2)
    assert r.available_ns == N + 103
    assert not resolve([r], stamp(103, 2))
    assert resolve([r], stamp(105, 2), bounded_only=True)[0].first == r
    unbounded = row()
    d = resolve([unbounded], stamp(50, 1), bounded_only=True)[0]
    assert d.status == "unbounded" and d.first is None
    with pytest.raises(ValueError):
        resolve([r], stamp(500), bounded_only=True)
    with pytest.raises(ValueError):
        resolve([r], Stamp("other", 101, N + 101))


def test_unknown_keys_are_not_independent_votes():
    records = [
        row(Event("ib", "STK/T/USD", T, T + timedelta(minutes=1), dict(close=1))),
        row(Event("databento/X", "T", T, T, dict(instrument_id=1, sequence=3))),
        row(Event("massive", "T", T, T, dict(id="123"))),
        row(Event("fred", "T", T, T, dict(value=1))),
        row(Event("coinbase", "BTC-USD", T, T, dict(trade_id=None))),
    ]
    result = resolve(records + records, stamp(10**11))
    assert len(result) == 2 * len(records)
    assert all(x.first is None and x.status == "unidentified" for x in result)


def test_two_periods_two_vintages_and_retraction():
    a = Event("fred", "UNRATE", T, T, dict(value=5, vintage="2025-01-01"))
    b = Event(
        "fred",
        "UNRATE",
        T,
        T + timedelta(days=1),
        dict(value=None, vintage="2025-01-02"),
    )
    c = Event(
        "fred", "UNRATE", T - timedelta(days=31), T, dict(value=5, vintage="2025-01-01")
    )
    assert identify(a).native_id == identify(b).native_id
    assert identify(a).native_id != identify(c).native_id
    rows = [row(a), row(b), row(c)]
    assert len(resolve(rows, stamp(99))) == 2
    visible = resolve(rows, stamp(10**14))
    assert len(visible) == 3
    assert visible[-1].first.bind(b).fields["value"] is None


def test_actual_sec_adapter_and_clock_without_network(tmp_path):
    facts = [
        dict(
            start="2023-01-01",
            end="2023-12-31",
            accn="a",
            form="10-K",
            val=9,
            filed="2024-03-01",
        ),
        dict(
            start="2023-01-01",
            end="2023-12-31",
            accn="b",
            form="10-K/A",
            val=8,
            filed="2024-04-01",
        ),
        dict(
            start="2023-10-01",
            end="2023-12-31",
            accn="b",
            form="10-K/A",
            val=7,
            filed="2024-04-01",
        ),
    ]
    response = httpx.Response(
        200, json={"facts": {"us-gaap": {"Revenues": {"units": {"USD": facts}}}}}
    )
    clock = Clock()
    before = clock.now()
    with httpx.Client(transport=httpx.MockTransport(lambda req: response)) as client:
        tap = BodyCapture(client, clock)
        events = sec_facts(
            tap, 123, "Revenues", "USD", user_agent="sample a@example.com"
        )
        records = list(tap.records(events, observer="desk"))
        with pytest.raises(ValueError, match="separate"):
            tap.get("https://example.com/")
    after = clock.now()
    assert len(records) == 3
    a, b, c = records
    assert a.identity.native_id == b.identity.native_id != c.identity.native_id
    assert a.identity.revision == "a" and b.identity.revision == "b"
    assert a.body.sha256 == hashlib.sha256(response.content).hexdigest()
    assert all(
        before.mono_ns <= r.body.received.mono_ns <= r.ready.mono_ns <= after.mono_ns
        for r in records
    )
    assert not resolve(records, before)
    assert len(resolve(records, after)) == 3
    path = tmp_path / "sec.jsonl"
    save(path, records)
    assert path.stat().st_mode & 0o777 == 0o600
    assert load(path) == records
    assert all(
        v not in path.read_text()
        for v in ["a@example.com", "https://", '"value":', '"fields":']
    )


def test_actual_fred_request_has_no_auth_in_ledger(tmp_path):
    def reply(req):
        assert req.url.params["api_key"] == "fakekey"
        return httpx.Response(
            200,
            json={
                "count": 1,
                "observations": [
                    dict(date="2024-10-01", realtime_start="2024-12-01", value=".")
                ],
            },
        )

    clock = Clock()
    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        tap = BodyCapture(client, clock)
        events = fred_vintages(
            tap,
            "UNRATE",
            T.date() - timedelta(days=100),
            T.date(),
            api_key="fakekey",
            through=T.date(),
        )
        rows = list(tap.records(events, observer="research"))
    path = tmp_path / "fred.jsonl"
    save(path, rows)
    assert rows[0].identity.revision == "2024-12-01"
    assert "fakekey" not in path.read_text()
    assert rows[0].bind(events[0]).fields["value"] is None


def test_massive_instrument_scope_and_gdelt_identity():
    r = Event("massive", "AAPL", T, T, dict(id="77", exchange=9, price=4, size=2))
    p = replace(r, asset="O:AAPL250117C00200000")
    q = replace(r, fields={**r.fields, "exchange": 10})
    assert len({identify(r), identify(p), identify(q)}) == 3
    g = Event(
        "gdelt",
        "US",
        T,
        T,
        dict(id=40, url="https://example.org/story", code="010", tone=0.5),
    )
    assert identify(g) == Identity("gdelt/events", "40")
    assert identify(g) != identify(replace(g, fields={**g.fields, "id": "41"}))


def test_archive_never_overwrites_and_declines_truncation_or_corruption(tmp_path):
    path = tmp_path / "metadata.jsonl"
    rows = [
        row(parents=(Identity("A", "1"),)),
        row(trade(source="another"), raw=b"two"),
    ]
    save(path, rows)
    actual = path.read_bytes()
    with pytest.raises(FileExistsError):
        save(path, rows)
    assert path.read_bytes() == actual and load(path) == rows
    for data in (
        actual[:-1],
        actual[: actual.find(b"\n") + 1],
        actual.replace(b"BTC-USD", b"ETH-USD"),
        b"",
    ):
        path.write_bytes(data)
        with pytest.raises(ValueError):
            load(path)


def test_no_raw_content_claim_without_bytes():
    clock = Clock()
    body = clock.receive()
    r = record(trade(), observer="sdk", body=body, ready=clock.now())
    assert r.body.sha256 is None and r.normalized_sha256
    assert r.bounded is False
    with pytest.raises(ValueError):
        clock.receive("abc")
    with pytest.raises(ValueError):
        list(BodyCapture(None, clock).records([trade()], observer="sdk"))


@pytest.mark.parametrize(
    "changes",
    [
        dict(cost_usd_micros=-1),
        dict(cost_usd_micros=True),
        dict(cost_usd_micros=1.2),
        dict(observer=""),
        dict(normalized_sha256="b"),
        dict(ready=stamp(1)),
        dict(ready=Stamp("session", 7, N + 3)),
        dict(ready=Stamp("other", 8, N + 8)),
        dict(observed_ns=N + 1),
        dict(parents=(Identity("A", "1"),) * 2),
        dict(parents=(identify(trade()),)),
    ],
)
def test_malformed_receipts(changes):
    with pytest.raises(ValueError):
        replace(row(), **changes)


def test_nonfinite_payload_and_malformed_clocks():
    with pytest.raises(ValueError):
        row(trade(price=float("nan")))
    with pytest.raises(ValueError):
        Body(stamp(1), "0" * 63)
    with pytest.raises(ValueError):
        stamp(1, -1)
    with pytest.raises(ValueError):
        stamp(True)


def test_unknown_revision_cannot_be_promoted_to_independent_information():
    a = row(identity=Identity("issuer", "event"))
    b = row(identity=Identity("issuer", "event", "revision-1"), t=10)
    assert resolve([a, b], stamp(6))[0].status == "unique"
    after = resolve([a, b], stamp(11))
    assert len(after) == 2
    assert all(x.status == "ambiguous_revision" and x.first is None for x in after)


def test_noncanonical_fields_are_not_silently_coerced():
    for payload in ({"nested": {1: "one"}}, {"bad": (1, 2)}, {"bad": object()}):
        with pytest.raises(ValueError):
            row(replace(trade(), fields=payload))
    with pytest.raises(ValueError):
        row(identity=False)


def test_reordered_normalized_keys_are_exact_repeats():
    a = trade()
    b = replace(a, fields=dict(reversed(list(a.fields.items()))))
    assert resolve([row(a), row(b, t=10)], stamp(20))[0].status == "repeat"


def test_bounded_only_never_hides_a_conflict_or_an_ambiguous_version():
    a = row(bound=1)
    b = row(trade(price=96001.0), t=10)
    revised = row(identity=replace(a.identity, revision="new"), t=10)
    for strict in (True, False):
        d = resolve([a, b], stamp(11, 0), bounded_only=strict)
        assert len(d) == 1 and d[0].status == "conflict"
        assert d[0].records == (a, b) and d[0].first is None
        mixed = resolve([a, revised], stamp(11, 0), bounded_only=strict)
        assert len(mixed) == 2
        assert all(x.status == "ambiguous_revision" and x.first is None for x in mixed)
        assert resolve([a, b, revised], stamp(8, 0), bounded_only=strict)[0].first == a
    repeat = resolve([a, row(t=10)], stamp(11, 0), bounded_only=True)
    assert len(repeat) == 1 and repeat[0].status == "unbounded"
    assert repeat[0].first is None and len(repeat[0].records) == 2


@pytest.mark.parametrize("bad", [" 43", "43 ", "x\ny", "ab\u200bcd", "\x00", " "])
def test_bad_provider_id_keeps_the_other_records(bad):
    a, b, c = [row(trade(tid), t=i) for i, tid in enumerate((1, bad, 2))]
    decisions = resolve([a, b, c], stamp(10))
    assert [d.status for d in decisions] == ["unique", "unidentified", "unique"]
    assert decisions[1].first is None
    assert b.identity is None
    with pytest.raises(ValueError):
        Identity("publisher", bad)


def test_save_retries_after_faulty_stream_or_invalid_record(tmp_path):
    path = tmp_path / "private.jsonl"

    def faulty_stream():
        yield row()
        raise RuntimeError("simulated transfer error")

    with pytest.raises(RuntimeError):
        save(path, faulty_stream())
    assert list(tmp_path.iterdir()) == []
    with pytest.raises(ValueError):
        save(path, [row(), object()])
    assert list(tmp_path.iterdir()) == []
    save(path, [row()])
    assert load(path) == [row()]


def test_racing_archive_does_not_overwrite(tmp_path):
    path = tmp_path / "private.jsonl"

    def raced():
        yield row()
        save(path, [row(t=8)])

    with pytest.raises(FileExistsError):
        save(path, raced())
    assert load(path) == [row(t=8)]
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize(
    "mutate",
    [
        lambda payload: [],
        lambda payload: {"body": None},
        lambda payload: {"body": {}},
        lambda payload: {**payload, "extra": True},
        lambda payload: {k: v for k, v in payload.items() if k != "identity"},
        lambda payload: {**payload, "parents": [None]},
        lambda payload: {**payload, "ready": None},
    ],
)
def test_load_rejects_wrong_schema_with_consistent_error_type(tmp_path, mutate):
    import json
    from dataclasses import asdict

    path = tmp_path / "invalid.jsonl"

    def encoded(value):
        return (
            json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n"
        ).encode()

    body = encoded(mutate(asdict(row())))
    footer = encoded(dict(count=1, version=1, sha256=hashlib.sha256(body).hexdigest()))
    path.write_bytes(body + footer)
    with pytest.raises(ValueError, match="Malformed provenance record"):
        load(path)
