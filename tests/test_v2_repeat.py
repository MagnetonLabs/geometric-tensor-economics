"""Evidence checks across two campaigns. All dates and numbers here are fixtures."""

import hashlib
import json
from copy import deepcopy

import pytest

from experiments import public_check as public
from experiments import v2_repeat as repeat

NS = 10**9


def emit(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


@pytest.fixture
def two(tmp_path):
    note = tmp_path / repeat.NOTE
    note.parent.mkdir(parents=True)
    note.write_bytes(b"Prespecified comparison.")
    seals = {}
    receipts = []
    for k, name in enumerate(("first", "second")):
        start = (1000 + 8000 * k) * NS
        end = start + 7900 * NS
        seal = dict(
            run=name,
            final="obs_" + name,
            prepared_utc_ns=(500 + 1000 * k) * NS,
            fitted_sha256="1" * 64,
            development="same",
            seconds=7900,
        )
        seals[name] = public._digest(seal)
        folder = tmp_path / "benchmarks" / "v2" / name
        request = dict(seal_sha256=seals[name], requested_utc_ns=start)
        emit(folder / "seal.json", seal)
        emit(folder / "request.json", request)
        receipts.append(
            (
                seal,
                request,
                dict(closed_utc_ns=end + NS),
                dict(
                    first_receipt_utc_ns=start + NS,
                    last_receipt_utc_ns=end,
                    sha256=str(k) * 64,
                ),
            )
        )
    emit(
        tmp_path / "benchmarks/v2/second/design.json",
        dict(
            note=repeat.NOTE.as_posix(),
            note_sha256=hashlib.sha256(note.read_bytes()).hexdigest(),
            recorded_utc_ns=1550 * NS,
            seals=seals,
        ),
    )
    return receipts


def test_design_needs_no_market_observations(tmp_path, two):
    assert repeat.design(root=tmp_path)["scheduled_each"] == 7900
    assert repeat._timeline(*two) == 101 * NS
    with pytest.raises(ValueError):
        repeat.compare(root=tmp_path)
    (tmp_path / repeat.NOTE).write_bytes(b"After the fact.")
    with pytest.raises(ValueError, match="commitment"):
        repeat.design(root=tmp_path)


@pytest.mark.parametrize("bad", ["../x", "first", ".", "", None, "a/b", "\\foo"])
def test_bad_campaign_names(two, tmp_path, bad):
    with pytest.raises(ValueError, match="distinct"):
        repeat.design("first", bad, root=tmp_path)


@pytest.mark.parametrize(
    "k,idx,field,value",
    [
        (0, 0, "fitted_sha256", "2" * 64),
        (1, 0, "seconds", 7900.0),
        (1, 0, "final", "obs_first"),
        (1, 0, "prepared_utc_ns", 1000 * NS),
        (1, 0, "prepared_utc_ns", 8900 * NS),
        (1, 0, "prepared_utc_ns", True),
        (1, 1, "requested_utc_ns", 8901 * NS),
        (1, 3, "first_receipt_utc_ns", 8000 * NS),
        (1, 3, "sha256", "0" * 64),
    ],
)
def test_inconsistent_time_order_and_changed_fits(two, k, idx, field, value):
    two[k][idx][field] = value
    with pytest.raises(ValueError):
        repeat._timeline(*two)


@pytest.mark.parametrize(
    "left,right,expected",
    [
        (1, 1, "positive"),
        (-1, -1, "negative"),
        (1, -1, "reversed"),
        (-1, 1, "reversed"),
        (1, 0, "unresolved"),
        (0, 0, "unresolved"),
    ],
)
def test_repetition_is_a_conjunction(left, right, expected):
    def row(k):
        return dict(mean=k or None, significant=bool(k))

    assert repeat._repeat(row(left), row(right)) == expected


def test_monte_carlo_warning_uses_all_slots_and_lexicographic_tie_breaks():
    data = {str(j): dict(p_raw=None) for j in range(23)}
    data["9"]["p_raw"] = 0.002
    data["11"]["p_raw"] = 0.002
    data["2"]["p_raw"] = 0.2
    flags = repeat._boundary_flags(data)
    assert list(flags) == ["11", "9"]
    assert flags["11"]["critical"] == 0.05 / 23
    assert flags["9"]["critical"] == 0.05 / 22
    assert 0.00065 < flags["11"]["monte_carlo_se"] < 0.00067
    with pytest.raises(ValueError):
        repeat._boundary_flags({})


def test_combination_preserves_signs_and_primary_gates(tmp_path, monkeypatch, two):
    def simulate(root, run, digest):
        index = int(run == "second")
        info = {k: dict(p_holm=0.03) for k in repeat.v2_report.INFO}
        joint = {
            k: dict(
                mean=(-1) ** index,
                significant=True,
                p_holm=0.04,
                p_raw=0.001,
                lower=-2,
                upper=2,
            )
            for k in info
        }
        joint.update({str(k): dict(p_raw=None) for k in range(18)})
        gates = dict.fromkeys(repeat.DECISIONS, not index)
        report = dict(
            gating=gates,
            tests={"120": dict(information=info, joint=joint)},
            regimes={"consensus": {"5": {"low": {"n": 1}, "high": {"n": 3}}}},
        )
        return dict(report_sha256=str(index) * 64, scheduled=7900), two[index], report

    monkeypatch.setattr(repeat, "_read", simulate)
    out = repeat.compare(root=tmp_path)
    assert not any(out["criteria_met_in_both"].values())
    assert not out["delayed"] and not out["crossed_utc_date"]
    assert out["closure_to_request_ns"] == 99 * NS
    assert out["last_to_first_receipt_ns"] == 101 * NS
    assert out["volatility_five_seconds"]["first"]["high"]["share"] == 0.75
    for row in out["five_second_median"].values():
        assert row["repeated"] == "reversed"
        assert row["first"]["mean_bp2"] == 1 and row["second"]["mean_bp2"] == -1
    a = deepcopy(two[0][3])
    two[0][3]["last_receipt_utc_ns"] = 1540 * NS
    with pytest.raises(ValueError, match="Commitment"):
        repeat.compare(root=tmp_path)
    two[0][3].update(a)
    two[0][2]["closed_utc_ns"] = 8900 * NS
    two[1][1]["requested_utc_ns"] += 30 * NS
    two[1][3]["first_receipt_utc_ns"] += 30 * NS
    assert repeat.compare(root=tmp_path)["delayed"]
    two[1][1]["requested_utc_ns"] = 9000 * NS
    two[1][3]["first_receipt_utc_ns"] = 9201 * NS
    state = repeat.compare(root=tmp_path)
    assert state["startup_crossed_hard_bound"] and state["delayed"]
    two[1][1]["requested_utc_ns"] = 9201 * NS
    with pytest.raises(ValueError, match="outside planned"):
        repeat.compare(root=tmp_path)


@pytest.mark.parametrize(
    "field,value",
    [("seals", {}), ("note", "different.md"), ("recorded_utc_ns", 1499 * NS)],
)
def test_design_rejects_changed_evidence(two, tmp_path, field, value):
    path = tmp_path / "benchmarks/v2/second/design.json"
    data = json.loads(path.read_bytes())
    data[field] = value
    emit(path, data)
    with pytest.raises(ValueError, match="commitment"):
        repeat.design(root=tmp_path)


@pytest.mark.parametrize(
    "remaining,request_lag,receipt_lag,missed,late,crossed",
    [
        (500, 120, 300, False, False, False),
        (500, 121, 210, True, False, False),
        (500, 301, 305, True, True, False),
        (500, 15, 301, False, False, True),
        (90, 91, 92, False, True, False),
        (90, 75, 91, False, False, True),
        (90, 75, 90, False, False, False),
    ],
)
def test_handoff_bounds(remaining, request_lag, receipt_lag, missed, late, crossed):
    from datetime import UTC, datetime

    day = datetime(2026, 12, 30, 6, 50, 14, tzinfo=UTC)
    deadline = int(day.replace(hour=15, minute=25, second=0).timestamp()) * NS
    t = deadline - remaining * NS
    state = repeat._handoff(t, t + request_lag * NS, t + receipt_lag * NS)
    assert state["missed_target"] == missed
    assert state["request_exceeded_hard_bound"] == late
    assert state["startup_crossed_hard_bound"] == crossed
    assert state["delayed"] == (missed or late or crossed)
