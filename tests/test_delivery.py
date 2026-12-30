"""Small, fabricated captures and known decision times."""

import gzip
import hashlib
import json
from decimal import Decimal
from types import SimpleNamespace

import pytest
from test_receipt_overlap import alter_ws, page, tape

from experiments import delivery as m

S = m.NS


def archive(events):
    raw = gzip.compress(b"\n".join(json.dumps(row).encode() for row in events))
    study = dict(
        archive_sha256=hashlib.sha256(raw).hexdigest(), **m.overlap.analyze(events)
    )
    return raw, study


def test_grid_uses_the_full_local_view_and_first_receipts():
    out = m.analyze(*archive(tape()))
    assert out["both_interior"] == 147
    assert out["last_page_after_socket_within_second"] == 1
    grid = out["grid_offset_ms"]["1000"]
    assert grid["both"] == 150
    assert grid["same_id"] == 50
    assert grid["same_price"] == 150  # distinct prints can share a price
    assert grid["rest_older_than_second"] == 100
    assert grid["websocket_older_than_second"] == 0
    assert grid["absolute_gap_bp_of_rest"]["maximum"] == 0
    lags = out["from_first_receipt_ms"]
    assert lags["0"]["both"] == 0
    assert lags["250"]["both"] == 49
    assert lags["5000"]["both"] == 147
    assert lags["30000"]["censored"] > 0


def test_deadlines_include_equal_arrivals_and_censor_the_end():
    pairs = [(0, 0), (2 * S, S), (S, 2 * S + 1), (179 * S, 179 * S)]
    assert m.deadlines(pairs)["1000"] == dict(
        both=2, rest_only=0, websocket_only=1, censored=1, eligible=3
    )
    assert m.deadlines(pairs)["0"]["rest_only"] == 1


def tick(t, price):
    return SimpleNamespace(price=Decimal(price)), t, 0


def test_right_closed_last_id_and_older_id_after_cutoff():
    index = {
        4: tick(14 * S, 101),
        6: tick(16 * S, 100),
        5: tick(16 * S + 1, 99),
        7: tick(18 * S + 1, 103),
    }
    seen = list(m._latest(index, (13 * S, 15 * S, 16 * S, 17 * S, 18 * S)))
    assert seen[0] is None
    assert [k for t, k, x in seen[1:]] == [4, 6, 6, 6]
    assert seen[-1][0] == 16 * S
    grid = m.cutoffs(index, {3: tick(16 * S, 100)}, 1000)
    assert grid["absolute_gap_bp_of_rest"]["maximum"] == 300
    assert grid["same_price"] == 3
    assert grid["rest_older_than_second"] == 148
    assert m.cutoffs(index, {}, 1000)["absolute_gap_bp_of_rest"]["median"] is None


@pytest.mark.parametrize("offset", [0, 1001, 25.5, True])
def test_invalid_grid(offset):
    with pytest.raises(ValueError, match="offset"):
        m.cutoffs({}, {}, offset)


def test_price_views_use_no_future_common_or_boundary_filter():
    # A WebSocket-only print at the end would not belong to the overlap interior.
    events = tape()
    alter_ws(events, 164, price="100001")
    # Remove it from every REST page before generating the verified summary.
    for event in events:
        if event["kind"] == "rest":
            event["data"] = json.dumps(
                [x for x in json.loads(event["data"]) if x["trade_id"] != 264]
            )
    from experiments import delivery_check

    raw, ref = archive(events)
    result = m.analyze(raw, ref)
    delivery_check.verify(raw, ref, result)
    assert result["time_weighted_gap_bp_of_rest"]["maximum"] == 0.1
    assert result["grid_offset_ms"]["1000"]["websocket_higher_price"] == 1
    assert result["grid_offset_ms"]["1000"]["absolute_gap_bp_of_rest"]["maximum"] == 0.1


def test_hold_legacy_evidence_fixed():
    data, reference = archive(tape())
    with pytest.raises(ValueError, match="archive"):
        m.analyze(data + b"0", reference)
    reference["first_path"]["tied"] += 1
    with pytest.raises(ValueError, match="Historical"):
        m.analyze(data, reference)


def test_different_trade_across_paths_rejected():
    events = tape()
    alter_ws(events, 6, price="100001")
    with pytest.raises(ValueError, match="incompatible"):
        m.analyze(*archive(events))


def test_conflicting_second_delivery_rejected_even_outside_bracket():
    events = tape()
    poll = page(events, 1)
    rows = json.loads(poll["data"])
    rows[-1]["size"] = "9"
    poll["data"] = json.dumps(rows)
    with pytest.raises(ValueError, match="Conflicting"):
        m.analyze(*archive(events))


def test_duplicate_body_keys():
    with pytest.raises(ValueError, match="Duplicate"):
        m._ordered_keys([("trade_id", 1), ("trade_id", 2)])


def test_duration_includes_edges_and_no_change_with_new_id():
    ws = {
        1: tick(15 * S, 100),
        2: tick(16 * S, 100),
        3: tick(18 * S, 98),
        5: tick(165 * S, 99),
    }
    rest = {1: tick(15 * S + 100, 100), 4: tick(164 * S, 98)}
    duration, weighted = m.timeline(ws, rest)
    assert weighted["maximum"] == weighted["median"] == weighted["p95"] == 200
    assert weighted["observable_ns"] == 150 * S - 100
    assert weighted["mean"] == pytest.approx(200 * 146 * S / (150 * S - 100))
    assert duration == dict(
        missing=100, same_id=S - 100, other_id_same_price=3 * S, different_price=146 * S
    )
    assert sum(duration.values()) == 150 * S


def test_unpaired_and_exact_quiet_deadline():
    ws = {1: tick(15 * S, 100), 2: tick(179 * S, 101), 3: tick(14 * S, 98)}
    rest = {4: tick(16 * S, 100), 3: tick(16 * S, 98)}
    assert m.first_seen(ws, rest)["1000"] == dict(
        eligible=2, both=0, websocket_only=1, rest_only=1, censored=1
    )


def test_lower_weighted_quantile_on_tied_time_and_invisible_prices():
    ws = {1: tick(15 * S, 100), 2: tick(90 * S, 101)}
    rest = {1: tick(15 * S, 100)}
    stats = m.timeline(ws, rest)[1]
    assert stats["median"] == 0
    assert stats["mean"] == 50
    assert stats["maximum"] == stats["p95"] == 100
    assert m.timeline(ws, {})[1]["mean"] is None
    assert m.timeline({}, rest)[1]["observable_ns"] == 0


def test_repeated_page_only_counts_advance_known_by_its_receipt():
    from experiments import delivery_check

    events = tape()
    page(events, 9)["data"] = page(events, 8)["data"]
    raw, ref = archive(events)
    result = m.analyze(raw, ref)
    delivery_check.verify(raw, ref, result)
    assert result["interior_poll_slots"]["no_advance_socket_ahead"] == 1
    at = page(events, 9)["mono_ns"]
    assert m.pages(events, {130: tick(at + 1, 99)})[0]["no_advance_socket_ahead"] == 0
    assert m.pages(events, {130: tick(at, 99)})[0]["no_advance_socket_ahead"] == 1
    assert (
        result["before_last_page_ms"]["5000"]["eligible"]
        < result["by_first_seen_ms"]["5000"]["eligible"]
    )
    result["time_weighted_gap_bp_of_rest"]["p95"] = 7.7
    with pytest.raises(ValueError, match="time weighting"):
        delivery_check.verify(raw, ref, result)


def test_independent_replay_and_corrupted_grid():
    from experiments import delivery_check

    raw, reference = archive(tape())
    out = m.analyze(raw, reference)
    delivery_check.verify(raw, reference, out)
    out["grid_offset_ms"]["250"]["same_price"] -= 1
    with pytest.raises(ValueError, match="grids"):
        delivery_check.verify(raw, reference, out)
