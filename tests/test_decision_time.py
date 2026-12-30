"""Run the incremental clock on generated exchange events, including a gap."""

import itertools
from dataclasses import replace

import numpy as np
import pytest

from experiments import decision_time as dt
from experiments import v2_rehearsal


@pytest.fixture(scope="module")
def fixture(tmp_path_factory):
    path = tmp_path_factory.mktemp("timer") / "synthetic.jsonl.gz"
    v2_rehearsal.write_tape(path, 467, 123)
    data = dt.panel.replay(path, limit=454)
    models, ref = {}, {}
    for start, end in ((421, 440), (440, 454)):
        fitted = dt.study.train(data, start, dt.H)
        models[start] = fitted
        expected, _ = dt.study.segment(data, fitted, start, end)
        for k, frame in expected.items():
            ref.setdefault((k, dt.H), []).append(frame)
    return (
        path,
        data,
        models,
        {k: dt.pd.concat(v, ignore_index=True) for k, v in ref.items()},
    )


def test_clock_across_missing_book_and_fold_reset(fixture):
    path, data, models, ref = fixture
    # Strip all outcomes and fill metadata. A changed future y cannot influence a prediction.
    forecast_only = {k: f[["second", *dt.study.ALL]].copy() for k, f in ref.items()}
    fields = list(dt.study.ALL)
    valid = forecast_only["consensus", dt.H][fields].notna().all(axis=1)
    assert not valid.all() and valid.iloc[-1] and valid.iloc[0]
    clock = itertools.count(0, dt.SIMULATOR_NS // 2).__next__
    r = dt.measure(dt.replay.frames(path), data, models, forecast_only, timer=clock)
    assert r["eligible_seconds"] == valid.sum()
    assert r["slot_seconds"] == 3
    assert r["forecasts"] == valid.sum() * len(fields) * 2
    assert r["milliseconds"]["total"]["at_or_over_simulator_delay"] == valid.sum()
    assert r["milliseconds"]["features"]["at_or_over_simulator_delay"] == 0
    assert r["milliseconds"]["model_family"]["p99"] == 125
    assert r["trigger_mismatches"] == 0


@pytest.mark.parametrize(
    ("wrong", "pattern"),
    [(1.0, "Prediction error"), (np.nan, "Unexpected incremental")],
)
def test_fails_on_bad_reference(fixture, wrong, pattern):
    path, data, models, ref = fixture
    damaged = {k: f.copy() for k, f in ref.items()}
    damaged["coinbase", dt.H].loc[0, "zero"] = wrong
    with pytest.raises(ValueError, match=pattern):
        dt.measure(dt.replay.frames(path), data, models, damaged)


def test_require_consistent_horizon(fixture):
    _, data, models, ref = fixture
    with pytest.raises(ValueError, match="five-second"):
        dt.measure((), data, {421: replace(models[421], horizon=30)}, ref)


def test_crossed_frame_clock_and_missing_tail(fixture):
    path, data, models, ref = fixture
    stream = dt.replay.frames(path)
    row = dt.Row()
    row.accept(next(stream))
    next(stream)
    with pytest.raises(ValueError, match="unordered"):
        row.accept(next(stream))
    with pytest.raises(ValueError, match="Incomplete"):
        dt.measure(itertools.islice(dt.replay.frames(path), 400), data, models, ref)


def test_exact_trigger_boundaries_and_duration():
    np.testing.assert_array_equal(
        dt.trigger(np.array([25.0, -25.0, 24.99, 25.1, -25.1]), 3), [0, 0, 0, 1, -1]
    )
    assert (
        dt.elapsed([0, 249_999_999, 250_000_000, 250_000_001])[
            "at_or_over_simulator_delay"
        ]
        == 2
    )
    with pytest.raises(ValueError, match="Invalid"):
        dt.elapsed([-1])


def test_nonzero_intentions_and_canonical_threshold(fixture, monkeypatch):
    from gte_ade.v2.assessment import directional_result

    path, data, models, ref = fixture
    adjusted = {k: v.copy() for k, v in ref.items()}
    f = adjusted["coinbase", dt.H]
    orig = dt.study.Fitted.forecast

    # Two artificial outputs exercise the signed comparison without retraining.
    def forced(self, *args):
        p, e = orig(self, *args)
        p["coinbase"]["zero"] = 100.0
        p["coinbase"]["volume"] = -100.0
        return p, e

    monkeypatch.setattr(dt.study.Fitted, "forecast", forced)
    f.loc[f.zero.notna(), "zero"] = 100.0
    f.loc[f.volume.notna(), "volume"] = -100.0
    r = dt.measure(dt.replay.frames(path), data, models, adjusted)
    assert r["signed_triggers"] >= r["eligible_slot_seconds"] * 2 > 0
    assert r["trigger_mismatches"] == 0
    # Compare entries with the actual sealed assessment on either side of
    # the exact boundary, including ties. Only synthetic books are supplied.
    spread = data.base.spread0.to_numpy()
    for sign in (1, -1):
        for extra in (-0.01, 0, 0.01):
            q = sign * (dt.ROUND_TRIP_BP + spread + extra)
            result = directional_result(data, q)
            expected = dt.trigger(q[::10], spread[::10])
            assert np.sum(expected > 0) == result["buys"]
            assert np.sum(expected < 0) == result["sales"]


def test_nearby_predictions_cannot_hide_a_changed_action(fixture, monkeypatch):
    path, data, models, ref = fixture
    adjusted = {k: v.copy() for k, v in ref.items()}
    f = adjusted["coinbase", dt.H]
    cutoff = data.base.spread0.iloc[min(models) :].to_numpy() + dt.ROUND_TRIP_BP
    f["zero"] = cutoff
    orig = dt.study.Fitted.forecast

    def cross(self, *args):
        p, e = orig(self, *args)
        threshold = args[0].spread0.iloc[0] + dt.ROUND_TRIP_BP
        p["coinbase"]["zero"] = np.nextafter(threshold, np.inf)
        return p, e

    monkeypatch.setattr(dt.study.Fitted, "forecast", cross)
    with pytest.raises(ValueError, match="Signed trigger differs"):
        dt.measure(dt.replay.frames(path), data, models, adjusted)


def test_nonfinite_book_distance_is_ineligible(fixture, monkeypatch):
    path, *_ = fixture
    orig = dt.panel._features
    row = dt.Row()
    bad = True

    def intervene(*args):
        raw, levels, distances = orig(*args)
        if bad:
            distances[next(iter(distances))] = np.inf
        return raw, levels, distances

    monkeypatch.setattr(dt.panel, "_features", intervene)
    iterator = dt.replay.frames(path)
    for frame in iterator:
        assert row.accept(frame) is None
        if len(row.trail) == 6:
            break
    assert len(row.trail) == 6
    bad = False
    # A distance failure makes the current vector ineligible, but leaves
    # the six raw price marks available for the following row.
    for frame in iterator:
        current = row.accept(frame)
        if frame.mono_ns % dt.replay.SECOND == 0:
            assert current is not None
            return
    pytest.fail("Missing next decision")
