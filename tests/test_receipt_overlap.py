"""Synthetic delivery clocks, no requests or private recordings in these tests."""

import gzip
import json
from datetime import UTC, datetime, timedelta

import pytest

from experiments import receipt_overlap as m

T = datetime(2026, 1, 1, tzinfo=UTC)
S = m.NS


def row(i):
    return dict(
        trade_id=100 + i,
        time=(T + timedelta(seconds=i)).strftime("%Y-%m-%dT%H:%M:%S.000000Z"),
        price="100000.00",
        size="0.01000000",
        side="buy" if i % 2 else "sell",
    )


def tape():
    events = []

    def add(k, t, **fields):
        events.append(
            dict(
                kind=k,
                ordinal=len(events) + 1,
                mono_ns=t,
                utc_ns=int(T.timestamp()) * S + t,
                **fields,
            )
        )

    def ws(kind, t, **fields):
        data = dict(type=kind, product_id=m.PAIR, sequence=len(events) + 1, **fields)
        add("ws", t, data=json.dumps(data))

    add("start", 0, plan=m.PLAN, protocol_sha256=m._protocol_hash())
    ws(
        "subscriptions",
        1,
        channels=[dict(name=k, product_ids=[m.PAIR]) for k in ("heartbeat", "matches")],
    )
    ws("last_match", 2, **row(-1))
    for i in range(m.SECONDS):
        t = i * S
        ws("match", t + 20_000_000, **row(i))
        if i % m.PERIOD == 0:
            page = [row(j) for j in range(i, i - 5, -1)]
            add(
                "rest",
                t + 200_000_000,
                slot=i // m.PERIOD,
                sent_ns=t,
                data=json.dumps(page),
            )
        ws("heartbeat", t + 400_000_000, last_trade_id=100 + i, time=row(i)["time"])
    add("end", m.SECONDS * S)
    return events


def websocket(events, i):
    return next(item for item in events if item["mono_ns"] == i * S + 20_000_000)


def page(events, slot):
    return next(item for item in events if item.get("slot") == slot)


def alter_ws(events, i, **values):
    item = websocket(events, i)
    item["data"] = json.dumps(json.loads(item["data"]) | values)


def test_equal_prints_no_double_counting_or_edges():
    data = tape()
    got = m.analyze(data)
    assert got["websocket"]["all_deliveries"] == 180
    assert got["rest"]["all_deliveries"] == 300
    assert got["rest"]["all_distinct_ids"] == 182
    assert got["rest"]["all_repeats_of_first"] == 118
    assert got["transport"]["snapshots_excluded"] == 1
    assert got["overlap"]["both"] == got["overlap"]["union"] == 147
    assert got["overlap"]["both_fraction"] == 1
    assert got["websocket"]["first_fresh"] == 147
    assert got["rest"]["first_fresh"] == 49
    assert got["fields"]["exact_match"] == 147
    assert got["first_path"] == {"websocket": 147, "rest": 0, "tied": 0}
    assert got["rest_minus_ws_first_receipt_ms"]["median"] == 1180
    json.dumps(got, allow_nan=False)


def test_change_only_an_edge_record():
    data = tape()
    alter_ws(data, 14, size="0.02")
    alter_ws(data, 162, price="800")
    result = m.analyze(data)
    assert result["fields"]["exact_match"] == 147


def test_timestamp_granularity_material_mismatches_and_repeated_conflicts():
    data = tape()
    alter_ws(
        data,
        30,
        size="0.01",
        price="100000",
        time=row(30)["time"].replace(".000000", ".000999"),
    )
    alter_ws(data, 31, time=row(31)["time"].replace(".000000", ".001000"))
    alter_ws(data, 32, time=row(32)["time"].replace("32.000000", "31.999999"))
    alter_ws(data, 33, size="1")
    alter_ws(data, 34, side="buy")
    alter_ws(data, 35, price="50000")
    event = page(data, 12)
    payload = json.loads(event["data"])
    payload[0]["size"] = "9"
    event["data"] = json.dumps(payload)
    result = m.analyze(data)
    # ID 136 is repeated with a different size on page 13.
    assert result["overlap"]["excluded_conflicting_pairs"] == 1
    fields = result["fields"]
    for kind in (
        "price_mismatch",
        "size_mismatch",
        "maker_side_mismatch",
        "different_time_same_ms",
        "different_ms_under_1ms",
        "time_gap_at_least_1ms",
    ):
        assert fields[kind] == 1
    assert fields["exact_match"] == 140
    assert result["rest_minus_ws_first_receipt_ms"]["n"] == 142


def test_holes_and_reordered_trades():
    events = tape()
    alter_ws(events, 31, **row(29))
    event = page(events, 10)
    payload = json.loads(event["data"])
    event["data"] = json.dumps([r for r in payload if r["trade_id"] != 128])
    got = m.analyze(events)
    assert got["websocket"]["interior_repeats_of_first"] == 1
    assert got["overlap"]["websocket_only"] == 1
    assert got["overlap"]["rest_only"] == 1
    assert got["overlap"]["ws_only_inside_page_range"] == 1
    assert got["transport"]["trade_id_forward_jumps"] == 1
    assert got["transport"]["trade_id_regressions"] == 1


def test_truncation_is_an_explanation_not_corruption():
    ws, rest = m.PathData(), m.PathData()
    for path in (ws, rest):
        path.add(row(1), S, 0)
    for i in (10, 20, 30):
        ws.add(row(i), (i + 6) * S, 0)
    for path in (ws, rest):
        path.add(row(40), 40 * S, 0)
    pages = [(80, 105, 26), (115, 125, m.LIMIT), (135, 140, 6)]
    got = m._comparison(ws, rest, pages)["overlap"]
    assert got["ws_only_possible_page_truncation"] == 1
    assert got["ws_only_unresolved"] == 1
    assert got["ws_only_inside_page_range"] == 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("size", 0),
        ("price", "NaN"),
        ("price", "1e3"),
        ("price", "0.00"),
        ("size", "-1"),
        ("product_id", "ETH-USD"),
        ("type", "rfq_match"),
        ("side", "bid"),
        ("trade_id", True),
        ("trade_id", "22"),
        ("trade_id", -1),
        ("trade_id", 0),
        ("time", "2026-01-01"),
        ("time", "2026-01-01T10:22:01.0000000001Z"),
    ],
)
def test_invalid_payload_rejected(field, value):
    events = tape()
    alter_ws(events, 50, **{field: value})
    with pytest.raises(ValueError):
        m.analyze(events)


def test_no_retry_after_limit_and_keep_failed_slots():
    e = tape()
    page(e, 55).update(kind="failure", error="http_429")
    with pytest.raises(ValueError):
        m.analyze(e)
    for n in range(56, 60):
        page(e, n).update(kind="skip", error="rate_limited")
    assert m.analyze(e)["transport"]["failures"] == dict(http_429=1, rate_limited=4)


def test_missing_pages_unexplained():
    e = tape()
    page(e, 27).update(kind="failure", error="TimeoutError")
    result = m.analyze(e)
    assert result["transport"]["successful_pages"] == 59
    assert result["overlap"]["ws_only_unresolved"] == 1


def test_incomplete_tape_and_wrong_plan(tmp_path):
    e = tape()
    path = tmp_path / "test.gz"
    with gzip.open(path, "wt") as out:
        for item in e:
            out.write(json.dumps(item) + "\n")
    assert m.replay(path) == m.replay(path)
    path.write_bytes(path.read_bytes()[:-2])
    with pytest.raises(EOFError):
        m.replay(path)
    with pytest.raises(ValueError):
        m.analyze(e[:-1])
    with pytest.raises(ValueError):
        m.analyze(e[1:])
    with pytest.raises(ValueError):
        m.analyze([*e, e[-1]])
    e[0]["plan"] = dict(m.PLAN, period=2)
    with pytest.raises(ValueError):
        m.analyze(e)


@pytest.mark.parametrize(
    "field,value", [("sent_ns", 34 * S), ("slot", 3), ("ordinal", 0), ("mono_ns", 0)]
)
def test_bad_schedule(field, value):
    events = tape()
    page(events, 11)[field] = value
    with pytest.raises(ValueError):
        m.analyze(events)


@pytest.mark.parametrize("label", ["../bad", "", "a" * 65, "./local", "test/2", "a\n"])
def test_private_path(label):
    with pytest.raises(ValueError):
        m._path(label)


def test_local_clock_jump_and_receipt_ties():
    items = tape()
    ws = websocket(items, 30)
    ws["utc_ns"] -= S
    result = m.analyze(items)
    assert result["transport"]["local_offset_span_ms"] == 1000
    assert result["websocket"]["first_negative"] == 1
    assert result["first_path"]["websocket"] == 147


def test_subscription_integrity_and_missing_boundaries():
    items = tape()
    items[1]["data"] = json.dumps(dict(type="subscriptions", channels=[]))
    with pytest.raises(ValueError, match="subscription"):
        m.analyze(items)
    with pytest.raises(ValueError, match="watermarks"):
        m._comparison(m.PathData(), m.PathData(), [])


def test_one_request_then_stop_on_rate_limit(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    clock = [S]

    async def sleep(delay):
        clock[0] += int(delay * S)

    calls = []
    sent = []

    async def get(url, params):
        calls.append((url, params))
        return SimpleNamespace(status_code=429)

    monkeypatch.setattr(
        m,
        "time",
        SimpleNamespace(monotonic_ns=lambda: clock[0], time_ns=lambda: clock[0]),
    )
    monkeypatch.setattr(m.asyncio, "sleep", sleep)
    asyncio.run(
        m._poll(
            S,
            SimpleNamespace(get=get),
            lambda kind, at, **p: sent.append((kind, p["error"])),
        )
    )
    assert calls == [(m.REST, {"limit": 500})]
    assert sent == [("failure", "http_429")] + [("skip", "rate_limited")] * 59


def test_repeated_pages_are_not_fresh_observations():
    events = tape()
    page(events, 12)["data"] = page(events, 11)["data"]
    page(events, 13)["data"] = page(events, 11)["data"] + " "
    page(events, 14).update(kind="failure", error="TimeoutError")
    page(events, 15)["data"] = page(events, 11)["data"]
    result = m.analyze(events)
    assert result["transport"]["adjacent_successful_poll_pairs"] == 57
    assert result["transport"]["unchanged_page_ids"] == 2
    assert result["transport"]["unchanged_page_bodies"] == 1
    assert result["overlap"]["ws_only_unresolved"] > 0


def test_one_microsecond_delta_crosses_millisecond():
    events = tape()
    alter_ws(events, 31, time=row(31)["time"].replace("31.000000", "30.999999"))
    result = m.analyze(events)
    assert result["fields"]["different_ms_under_1ms"] == 1
    assert result["rest_source_one_microsecond_later"] == 1


@pytest.mark.parametrize(
    ("duration", "wait_ns", "body", "expected"),
    [
        (3, 2_500_000_000, b"[]", "rest"),
        (3, 2_500_000_001, b"[]", "LatePage"),
        (2, 2_000_000_000, b"[]", "LatePage"),
        (2, 2_000_000_001, b"[]", "LatePage"),
        (3, 1, b"\xff", "UnicodeDecodeError"),
    ],
)
def test_poll_enforces_deadline_timeout_and_decode(
    monkeypatch, duration, wait_ns, body, expected
):
    import asyncio
    from types import SimpleNamespace

    clock = [S]

    async def get(url, params):
        clock[0] += wait_ns
        return SimpleNamespace(status_code=200, content=body)

    monkeypatch.setattr(
        m,
        "time",
        SimpleNamespace(monotonic_ns=lambda: clock[0], time_ns=lambda: clock[0]),
    )
    monkeypatch.setattr(m, "SECONDS", duration)
    monkeypatch.setattr(m, "SLOTS", 1)
    delivered = []
    asyncio.run(
        m._poll(
            S,
            SimpleNamespace(get=get),
            lambda kind, at, **kw: delivered.append((kind, kw)),
        )
    )
    assert len(delivered) == 1
    kind, details = delivered[0]
    if expected == "rest":
        assert kind == "rest" and details["data"] == "[]"
    else:
        assert (
            kind == "failure" and details["error"] == expected and "data" not in details
        )


def test_socket_invalid_bytes_are_a_disconnect(monkeypatch):
    import asyncio

    class Socket:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def send(self, data):
            assert json.loads(data)["type"] == "subscribe"

        async def recv(self, decode):
            return b"\xff"

    monkeypatch.setattr(m, "connect", lambda *args, **kwargs: Socket())
    sent = []
    asyncio.run(
        m._socket(m.time.monotonic_ns(), lambda kind, at, **kw: sent.append((kind, kw)))
    )
    assert sent == [("disconnect", dict(error="UnicodeDecodeError"))]


def test_replay_enforces_response_cap_and_the_exclusive_session_end():
    def shifted(slot, delay_ns):
        events = tape()
        item = page(events, slot)
        shift = item["sent_ns"] + delay_ns - item["mono_ns"]
        item["mono_ns"] += shift
        item["utc_ns"] += shift
        events.sort(key=lambda e: e["mono_ns"])
        for i, e in enumerate(events, 1):
            e["ordinal"] = i
        return events

    assert m.analyze(shifted(10, 2_500_000_000))["transport"]["successful_pages"] == 60
    with pytest.raises(ValueError, match="outside"):
        m.analyze(shifted(10, 2_500_000_001))
    e = shifted(59, 3 * S)
    page(e, 59)["sent_ns"] += S // 2
    with pytest.raises(ValueError, match="outside"):
        m.analyze(e)
    page(e, 59).update(kind="failure", error="LatePage")
    assert m.analyze(e)["transport"]["failures"] == {"LatePage": 1}


def test_server_diagnostics_cannot_supply_trade_evidence():
    events = tape()
    websocket(events, 55)["data"] = json.dumps(
        {"type": "error", "message": "private-message"}
    )
    page(events, 30)["data"] = "[]"
    report = m.analyze(events)
    assert report["transport"]["websocket_errors"] == 1
    assert report["transport"]["successful_pages"] == 59
    assert report["transport"]["rtt_ms"]["n"] == 59
    assert report["transport"]["failures"] == {"empty_page": 1}
    assert report["overlap"]["rest_only"] == 1
    assert "private-message" not in json.dumps(report)
    for i in range(60):
        page(events, i)["data"] = "[]"
    with pytest.raises(ValueError, match="watermarks"):
        m.analyze(events)
