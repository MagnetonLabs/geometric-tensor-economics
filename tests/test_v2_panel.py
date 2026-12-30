import numpy as np
import pytest

from gte_ade.v2.panel import VENUES, _kalman, from_frames
from gte_ade.v2.replay import SECOND, STEP_NS, Frame


def ticks(n=45, gap=None, stale=None, jump=None, incomplete=None, move=1):
    for i in range(n * 4):
        now = (i + 81) * STEP_NS
        t = i // 4
        books = {}
        activity = {}
        for j, venue in enumerate(VENUES):
            p = 10000 + 2 * j + (move if jump is not None and t >= jump else 0)

            def levels(sign):
                return [[str(p + sign * k), str(1 + j)] for k in range(1, 11)]

            if not (incomplete == t and venue == "bitstamp"):
                books[venue] = dict(
                    venue=venue,
                    mono_ns=now,
                    utc_ns=now,
                    exchange_ns=now
                    - (3 * SECOND if stale == t and venue == "bitstamp" else 0),
                    clock_ok=venue != "bitstamp",
                    generation=int(gap is not None and t >= gap),
                    min_origin_ns=now - 1,
                    max_origin_ns=now,
                    bids=levels(-1),
                    asks=levels(1),
                )
            activity[venue] = dict(
                trades=4,
                buy_qty=0.2,
                sell_qty=0.1,
                updates=8,
                ofi=0.2,
                variation=0.01,
                gaps=int(t == gap and i % 4 == 0 and j == 1),
            )
        yield Frame(now, now, books, activity)


def test_real_clock_purge_and_deterministic_flow():
    p = from_frames(ticks(gap=15, jump=25))
    assert p.quality["scheduled"] == 45
    assert p.quality["observations"] == 33
    assert np.isnan(p.base.iloc[15:21]).all(axis=None)
    assert np.isnan(p.outcome("coinbase", 5)[10:16]).all()
    assert p.outcome("consensus", 5)[20] == pytest.approx(1e4 * np.log(10003 / 10002))
    assert p.outcome("consensus", 5)[19] == 0
    assert np.isnan(p.changes(5)[-5:]).all()
    assert p.clocks.loc[15, "status"] == "integrity_gap"
    assert p.base.loc[8, "trades0"] == 16
    assert p.base.loc[8, "ofi0"] == pytest.approx(0.8)
    assert p.base.loc[8, "symbol0"] == 2
    assert p.base.loc[8, "symbol1"] == 1
    assert p.base.loc[8, "context1"] == 4
    assert p.base.loc[25, "context1"] == 5
    assert p.base.loc[8, "imb1"] == 0
    assert p.distances.loc[8, "w1_0_1"] == pytest.approx(5.5 * (1 - 10000 / 10002))
    assert p.arbitrage["10"]["eligible"] == 90
    assert p.quality == from_frames(ticks(gap=15, jump=25)).quality


def test_gaps_and_unknown_future_do_not_change_features_or_emitted_signals():
    p = from_frames(ticks(stale=10, incomplete=20))
    q = from_frames(ticks(stale=10, incomplete=20, jump=30, move=-10))
    assert p.clocks.status[10] == "exchange_stamp"
    assert p.clocks.status[20] == "missing_or_stale"
    np.testing.assert_equal(p.base[:30].to_numpy(), q.base[:30].to_numpy())
    assert p.quality["observations"] == 45 - 6 - 12
    for target in ("coinbase", "consensus"):
        for k, values in p.simple(target).items():
            np.testing.assert_equal(values[:30], q.simple(target)[k][:30])
        assert np.isnan(q.outcome(target, 30)[:15]).all()
        assert q.moves(target)[33] == -1
        assert p.moves(target)[33] == 0
    assert q.slots[20][1]["status"] == "filled"
    assert q.slots[40][1]["status"] == "unresolved"
    assert q.slots[30][-1]["status"] == "filled"
    assert q.slots[30][1]["net"] < 0
    assert q.slots[30][-1]["net"] < 0


def test_rejection_of_reordered_frames_and_bad_targets():
    f = list(ticks(12))
    f.pop(3)
    with pytest.raises(ValueError, match="timer"):
        from_frames(f)
    with pytest.raises(ValueError, match="No valid"):
        from_frames([])
    p = from_frames(ticks(12), limit=9)
    assert len(p) == 9
    with pytest.raises(ValueError):
        p.outcome("other", 5)
    with pytest.raises(ValueError):
        p.changes(-1)


def test_time_to_move_and_reset():
    p = from_frames(ticks(jump=10, move=2, n=60, gap=47))
    classes = p.first_passage("consensus")
    assert (
        classes[9] == 0 and classes[5] == 1 and classes[1] == 2 and np.isnan(classes[0])
    )
    assert classes[16] == 3 and np.isnan(classes[17]) and np.isnan(classes[50])
    np.testing.assert_allclose(_kalman([1, 4, np.nan, 50, 53]), [1, 3, np.nan, 50, 52])


def test_first_row_incomplete_and_liquidity_depth_guard():
    rows = list(ticks(30))
    expected = from_frames(rows)
    assert expected.clocks.status[0] == "partial_initial_interval"
    rows[7 * 4 + 3].books["coinbase"]["asks"].append(["10011", "2000"])
    rows[9 * 4 + 3].books["coinbase"]["bids"].pop()
    result = from_frames(rows)
    assert result.clocks.status[9] == "shallow_book"
    np.testing.assert_array_equal(expected.base.iloc[7], result.base.iloc[7])
    np.testing.assert_array_equal(expected.distances.iloc[7], result.distances.iloc[7])
