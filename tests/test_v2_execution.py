"""Synthetic replay tests. No transport, orders, account access or wall clock."""

import json
from decimal import Decimal

import pytest

from gte_ade.v2.execution import Arbitrage, directional

T = 9_000_000_000
L = 250_000_000
H = 5_000_000_000


def book(t=T, bid=99, ask=100, size="0.01", **extra):
    return (
        dict(
            clock_ok=True,
            mono_ns=t,
            min_origin_ns=t - 2_000_000,
            max_origin_ns=t - 1_000_000,
            generation=1,
            bids=[[bid, size]],
            asks=[[ask, size]],
        )
        | extra
    )


def pair(t=T, **changes):
    return {"kraken": book(t), "coinbase": book(t, 102, 103)} | changes


def test_commit_only_best_route_and_conserve_units():
    sim = Arbitrage()
    first = pair(bitstamp=book(T, 101, 102))
    route = sim.check(T, first)
    assert route["buy"] == "kraken" and route["sell"] == "coinbase"
    assert sim.due_ns == T + L
    expected = 0.02 - 2.02 * 0.0011 - 0.0002
    assert route["estimated_net_usd"] == pytest.approx(expected)
    assert sim.summary()["net_candidates"] == 2
    assert sim.summary()["committed"] == 1
    assert sim.summary()["net_usd"] is None
    assert sim.settle(T + L - 1, first) is None
    assert sim.check(T + L - 1, first) is None
    # A stronger quote appears elsewhere. The committed route does not change.
    at = pair(T + L, bitstamp=book(T + L, 150, 151))
    fill = sim.settle(T + L, at)
    assert fill["sell"] == "coinbase" and fill["status"] == "full"
    assert fill["net_usd"] == pytest.approx(expected)
    assert sim.settle(T + L, at) is None
    report = sim.summary()
    assert report["full"] == 1 and report["filled_legs"] == 2
    assert report["net_usd"] == report["closed_pnl_usd"] == pytest.approx(expected)
    assert report["turnover_usd"] == 2.02
    assert report["cash_change_usd"] == pytest.approx(expected)
    assert report["fees_usd"] == 0.00202
    assert report["adverse_usd"] == 0.000202
    assert report["reserve_usd"] == 0.0002
    assert report["shortfall_usd"] == 0
    assert report["delta_btc_bounds"] == [0, 0]
    holdings = report["inventory"]
    assert holdings["kraken"]["btc"] == 0.06 and holdings["coinbase"]["btc"] == 0.04
    assert holdings["bitstamp"] == dict(btc=0.05, cash_usd=5000)
    assert sum(r["cash_usd"] for r in holdings.values()) == pytest.approx(
        15000 + expected
    )
    json.dumps(report, allow_nan=False)


def test_vwap_before_ranking_and_cumulative_depth_consumption():
    sim = Arbitrage()

    def books(t, extra="0.005"):
        return pair(
            t,
            kraken=book(t, asks=[["100", "0.005"], [101, extra]]),
            coinbase=book(t, 102, 103, "1"),
        )

    route = sim.check(T, books(T))
    assert route["estimated_gross_usd"] == pytest.approx(0.015)
    assert route["buy_limit"] == pytest.approx(101 * 1.0001)
    assert sim.settle(T + L, books(T + L))["status"] == "full"
    assert sim.check(T + L, books(T + L)) is None
    assert sim.check(T + H, books(T + H)) is None
    assert sim.check(T + 2 * H, books(T + 2 * H, "0.014")) is None
    # Only 0.01 BTC remains after subtracting prior consumption at 101.
    route = sim.check(T + 3 * H, books(T + 3 * H, "0.015"))
    assert route["estimated_gross_usd"] == pytest.approx(0.01)
    assert "already_used_book" in sim.summary()["rejections"]
    assert "depth" in sim.summary()["rejections"]


def test_funded_at_limit_without_implicit_rebalancing():
    sim = Arbitrage(cash="1.0013")
    # Enough at displayed 100 but not at the committed limit of 100.01.
    assert sim.check(T, pair()) is None and "cash" in sim.summary()["rejections"]
    sim = Arbitrage(btc=".01")
    books = pair(kraken=book(size="1"), coinbase=book(T, 102, 103, "1"))
    sim.check(T, books)
    assert sim.settle(T + L, books)["status"] == "full"
    fresh = pair(
        T + H, kraken=book(T + H, size="1"), coinbase=book(T + H, 102, 103, "1")
    )
    assert sim.check(T + H, fresh) is None
    assert "inventory" in sim.summary()["rejections"]


@pytest.mark.parametrize(
    ("params", "reason"),
    [
        (dict(clock_ok=False), "clock_unknown"),
        (dict(generation=None), "invalid_integer"),
        (dict(bids=[[99, 1], [99, 2]]), "unordered_levels"),
        (dict(asks=[[99, 1]]), "crossed_book"),
        (dict(asks=[]), "empty_book"),
        (dict(asks=[["NaN", 1]]), "invalid_number"),
        (dict(bids=[["1", "-1"]]), "invalid_number"),
        (dict(mono_ns=T + 1), "invalid_clock"),
        (dict(max_origin_ns=T + 1), "invalid_clock"),
        (dict(min_origin_ns=T - 1_000_000_001), "stale"),
        (dict(pair="BTC/EUR"), "wrong_market"),
        (dict(venue="coinbase"), "wrong_market"),
        # Midpoints differ by <500 ms but worst-case origin difference exceeds 500 ms.
        (dict(min_origin_ns=T - 620_000_000, max_origin_ns=T - 250_000_000), "skew"),
    ],
)
def test_no_arbitrage_from_bad_data(params, reason):
    sim = Arbitrage()
    assert sim.check(T, pair(kraken=book(**params))) is None
    stats = sim.summary()
    assert reason in stats["rejections"]
    assert stats["routes"] == sum(stats["rejections"].values()) + stats["eligible"]
    assert stats["net_candidates"] == stats["gross_crosses"] == 0


def test_nonpositive_net_gross_cross_rejected():
    sim = Arbitrage()
    assert sim.check(T, pair(coinbase=book(T, "100.1", 101))) is None
    assert sim.summary()["gross_crosses"] == 1
    assert sim.summary()["net_candidates"] == 0
    assert sim.summary()["net_usd"] == 0
    frictionless = Arbitrage(fee_bp=0, adverse_bp=0, reserve_bp=0)
    assert frictionless.check(T, pair(coinbase=book(T, "100.1", 101))) is not None


def test_delay_can_turn_profitable_quote_into_a_loss():
    sim = Arbitrage()
    route = sim.check(T, pair(coinbase=book(T, "100.25", 101)))
    assert route["estimated_net_usd"] > 0
    arriving = pair(
        T + L, kraken=book(T + L, 99, "100.01"), coinbase=book(T + L, "100.24", 101)
    )
    settled = sim.settle(T + L, arriving)
    assert settled["status"] == "full" and settled["net_usd"] < 0
    assert sim.summary()["closed_drawdown_usd"] == pytest.approx(-settled["net_usd"])
    assert settled["shortfall_usd"] == pytest.approx(
        route["estimated_net_usd"] - settled["net_usd"]
    )


def test_both_limits_missed_no_fees_and_no_gain():
    sim = Arbitrage()
    route = sim.check(T, pair())
    arriving = pair(T + L, kraken=book(T + L, 101, 103), coinbase=book(T + L, 100, 102))
    report = sim.settle(T + L, arriving)
    assert report["status"] == "unfilled" and report["net_usd"] == 0
    assert sim.summary()["fees_usd"] == sim.summary()["turnover_usd"] == 0
    assert sim.summary()["shortfall_usd"] == route["estimated_net_usd"]


def test_matched_partial_fills():
    sim = Arbitrage()
    sim.check(T, pair())
    arrival = pair(
        T + L, kraken=book(T + L, size=".004"), coinbase=book(T + L, 102, 103, ".004")
    )
    report = sim.settle(T + L, arrival)
    assert report["status"] == "partial"
    assert report["net_usd"] == pytest.approx(0.4 * report["estimated_net_usd"])
    assert sim.summary()["partial_legs"] == 2
    assert sim.summary()["complete"]


@pytest.mark.parametrize(
    ("changes", "imbalance"),
    [
        ({"kraken": book(T + L, ask=105)}, -0.01),
        ({"coinbase": book(T + L, 98, 99)}, 0.01),
        ({"coinbase": book(T + L, 102, 103, ".005")}, 0.005),
    ],
)
def test_unequal_fill_blocks_and_marks_without_assuming_unwind(changes, imbalance):
    sim = Arbitrage()
    sim.check(T, pair())
    result = sim.settle(T + L, pair(T + L, **changes))
    assert result["status"] == "unresolved" and result["reason"] == "unequal_fills"
    assert result["net_usd"] is None
    # A smaller mismatch can have a positive mark. The mark never books profit.
    marked = result["cash_change_usd"] + (
        99 * imbalance * 0.9989 if imbalance > 0 else 103 * imbalance * 1.0013
    )
    assert result["marked_trade_usd"] == pytest.approx(marked)
    assert sim.check(T + H, pair(T + H)) is None
    stats = sim.summary()
    assert not stats["complete"]
    assert stats["delta_btc_bounds"] == [imbalance, imbalance]
    assert stats["closed_pnl_usd"] == 0 and stats["net_usd"] is None
    assert stats["filled_legs"] == (1 if abs(imbalance) == 0.01 else 2)


def test_unmatched_leg_with_too_little_opposite_depth_is_unpriced():
    sim = Arbitrage()
    sim.check(T, pair())
    result = sim.settle(
        T + L,
        pair(
            T + L, kraken=book(T + L, bids=[[90, 0.001]]), coinbase=book(T + L, 98, 99)
        ),
    )
    assert result["marked_trade_usd"] is None
    assert sim.summary()["known_delta_btc"] == 0.01


@pytest.mark.parametrize(
    ("change", "extra", "reason"),
    [
        ({}, 100_000_001, "missed_deadline"),
        ({"coinbase": None}, 0, "missing_book"),
        ({"coinbase": book(T + L, generation=2)}, 0, "discontinuity"),
        ({"coinbase": book(T - 1)}, 0, "out_of_order"),
        ({"coinbase": book(T)}, 0, "conflicting_book"),
        ({"kraken": book(T + L, min_origin_ns=T - 350_000_000)}, 0, "skew"),
    ],
)
def test_gap_or_unobservable_price_after_commit_never_counts_as_free_cancel(
    change, extra, reason
):
    sim = Arbitrage()
    sim.check(T, pair())
    row = sim.settle(T + L + extra, pair(T + L, **change))
    assert row["reason"] == reason
    stats = sim.summary()
    assert stats["net_usd"] is None and not stats["pending"]
    assert stats["delta_btc_bounds"] == [-0.01, 0.01]
    assert stats["filled_legs"] == 0 and stats["unobservable"] == 1
    assert sim.check(T + H, pair(T + H)) is None
    assert sim.summary()["blocked_checks"] == 1


def test_directional_round_trip_walks_both_sides_and_charges_price_drift():
    a = book(T + L, asks=[[100, 0.005], [101, 0.005]])
    b = book(T + L + H, 105, 107, bids=[[105, 0.003], [104, 0.007]])
    row = directional(1, T, H, book(), a, b)
    assert row["status"] == "filled"
    assert row["entry_vwap"] == 100.5 and row["exit_vwap"] == 104.3
    assert row["gross"] == pytest.approx((104.3 - 100.5) / 100.5)
    assert row["net"] == pytest.approx(row["gross"] - row["turnover"] * 0.0011)
    assert row["net_bp"] == pytest.approx(row["net"] * 10000)
    for rate in (0, 5, 10, 25):
        assert row["net_by_fee_bp"][str(rate)] == pytest.approx(
            row["gross"] - row["turnover"] * (rate + 1) / 10000
        )
    assert row["fees"] == pytest.approx(row["turnover"] * 0.001)
    assert row["adverse"] == pytest.approx(row["turnover"] * 0.0001)
    json.dumps(row, allow_nan=False)


def test_prefunded_sell_buys_back_or_surfaces_an_unpriced_liability():
    args = (-1, T, H, book(), book(T + L), book(T + L + H, 96, 97))
    r = directional(*args)
    assert r["status"] == "filled" and r["net"] == pytest.approx(
        (2 - 0.0011 * 196) / 99
    )
    assert directional(*args, btc="0.009")["reason"] == "inventory"
    underwater = directional(
        -1, T, H, book(), book(T + L), book(T + L + H, 500, 501), cash=0
    )
    assert underwater["net"] is None
    assert underwater["reason"] == "exit_cash"
    assert (
        directional(1, T, H, book(), book(T + L), None, cash=0.99)["status"]
        == "unfilled"
    )


def test_undefined_labels_and_coverage():
    zero = directional(0, T, H, None, None, None)
    assert zero["status"] == "flat" and zero["net"] == 0
    for enter in (
        None,
        book(T + L + 1),
        book(T + L, size=".009"),
        book(T + L, clock_ok=False),
    ):
        skipped = directional(1, T, H, book(), enter, book(T + H + L))
        assert skipped["status"] == "unfilled" and skipped["net"] == 0
    for end in (
        None,
        book(T + L),
        book(T + L + H, generation=2),
        book(T + L + H, size=".009"),
    ):
        unknown = directional(1, T, H, book(), book(T + L), end)
        assert unknown["status"] == "unresolved" and unknown["net"] is None
        assert all(v is None for v in unknown["net_by_fee_bp"].values())
    r = directional(1, T, H, book(), book(T + L), book(T + H + L), cash="1.0012")
    assert r["net_by_fee_bp"]["10"] == r["net"]
    assert r["net_by_fee_bp"]["25"] is None


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(qty=0),
        dict(qty=Decimal("NaN")),
        dict(cash=-1),
        dict(btc=True),
        dict(adverse_bp=-1),
        dict(fee_bp=10000),
        dict(max_late_ns=-1),
        dict(limit_bp=11000),
        dict(latency_ns=0.25),
        dict(fee_bp=9999, adverse_bp=1),
    ],
)
def test_reject_invalid_assumptions(kwargs):
    with pytest.raises(ValueError):
        Arbitrage(**kwargs)


def test_invalid_clocks_sides_and_horizons():
    sim = Arbitrage()
    sim.check(T, pair())
    with pytest.raises(ValueError):
        sim.settle(T - 1, pair())
    with pytest.raises(ValueError):
        directional(2, T, H, book(), book(T + L), book(T + L + H))
    with pytest.raises(ValueError):
        directional(1, T, 0, book(), book(T + L), book(T + L))


def test_no_replay_of_old_or_invalid_levels_between_decisions():
    simulator = Arbitrage()
    # The first market is not crossed across venues, so there is no commitment.
    assert simulator.check(T, pair(coinbase=book(T))) is None
    assert simulator.check(T + L, pair(T - 1)) is None
    assert "out_of_order" in simulator.summary()["rejections"]
    assert simulator.check(T + L, pair(T + L, kraken=book(T + L, asks=["31"]))) is None
    assert "malformed_book" in simulator.summary()["rejections"]


def test_invocations_on_identical_inputs_are_reproducible():
    def repeat():
        s = Arbitrage(btc="1", cash=100)
        actions = []
        for i in range(60):
            t = T + H * i
            number = 100 + i % 3
            books = pair(
                t,
                kraken=book(t, number - 1, number, ".1"),
                coinbase=book(t, number + 3, number + 4, ".2"),
            )
            actions.append(s.check(t, books))
            actions.append(s.settle(t + L, books))
        report = s.summary()
        assert 0 < report["full"] < 60
        assert report["routes"] == report["eligible"] + sum(
            report["rejections"].values()
        )
        assert report["committed"] == report["full"] and report["complete"]
        assert report["known_delta_btc"] == 0
        assert all(s.cash[v] >= 0 and s.btc[v] >= 0 for v in s.cash)
        assert sum(float(v) for v in s.cash.values()) == pytest.approx(
            300 + report["net_usd"]
        )
        return json.dumps([actions, report], allow_nan=False)

    assert repeat() == repeat()


def test_consecutive_legs_rebalance_by_trading_only():
    s = Arbitrage(btc=".01")
    s.check(T, pair())
    s.settle(T + L, pair(T + L))
    reverse = pair(T + H, coinbase=book(T + H, 100, 101), kraken=book(T + H, 104, 105))
    assert s.check(T + H, reverse)["sell"] == "kraken"
    assert s.settle(T + H + L, reverse)["status"] == "full"
    result = s.summary()
    assert all(state["btc"] == 0.01 for state in result["inventory"].values())
    assert result["net_usd"] == pytest.approx(0.05 - 4.07 * 0.0011 - 2.01 * 0.0002)
    assert result["profitable"] == 2


def test_absent_market_at_arrival_is_irrevocably_unresolved():
    sim = Arbitrage()
    assert sim.check(T, pair()) is not None
    assert sim.settle(T + L, None)["status"] == "unresolved"
    assert sim.settle(T + L, pair(T + L)) is None
    assert sim.summary()["blocked_reason"] == "missing_book"
    assert not sim.summary()["complete"]
