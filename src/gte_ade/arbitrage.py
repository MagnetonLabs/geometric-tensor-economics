"""Price equal-sized spot legs from observed depth. No order or fill API."""

from dataclasses import dataclass
from decimal import Decimal
from itertools import permutations

import numpy as np
import pandas as pd
from scipy.spatial.distance import pdist

from .books import _quantity
from .geometry import quote
from .live_data import CLOCK_SKEW, MAX_AGE, _utc

D = Decimal
BP = D(10_000)
SKEW = pd.Timedelta(seconds=2)


@dataclass(frozen=True)
class Account:
    """Alternative pre-funded scenario, no assumption of a transfer or borrow."""

    cash: Decimal = D("5000")
    units: Decimal = D("0.05")
    fee_bp: Decimal = D("10")

    def __post_init__(self):
        if any(
            not x.is_finite() or x < 0 for x in (self.units, self.cash, self.fee_bp)
        ):
            raise ValueError("Invalid hypothetical balances or fee")
        if self.fee_bp >= BP:
            raise ValueError("Fee out of range")


@dataclass(frozen=True)
class Policy:
    instrument: str = "BTC/USD"
    quantity: Decimal = D("0.01")
    reserve_bp: Decimal = D("2")
    adverse_bp: Decimal = D("1")

    def __post_init__(self):
        _quantity(self.quantity)
        if not self.instrument or any(
            not x.is_finite() or x < 0 or x >= BP
            for x in (self.reserve_bp, self.adverse_bp)
        ):
            raise ValueError("Invalid instrument or reserves")


def _walk(side, buy, amount):
    """Total consideration in quote currency, covering the whole order or none."""
    remaining, total, prices, sizes = amount, D(0), [], []
    for price, size in side:
        p, s = _quantity(price), _quantity(size)
        if prices and (p <= prices[-1] if buy else p >= prices[-1]):
            raise ValueError("unordered_depth")
        prices.append(p)
        sizes.append(s)
        take = min(s, remaining)
        total += p * take
        remaining -= take
    if remaining:
        raise ValueError("insufficient_depth")
    return total, prices[0], sizes


def _mark(venue, book, asof, rule):
    if book.get("venue") != venue or book.get("pair") != rule.instrument:
        raise ValueError("instrument_or_venue_mismatch")
    requested, received, exchange = (
        _utc(book[k]) for k in ("requested_at", "received_at", "exchange_time")
    )
    if not requested <= received <= asof or received - requested > MAX_AGE:
        raise ValueError("invalid_receipt")
    if (
        exchange > received + CLOCK_SKEW
        or asof - exchange > MAX_AGE
        or asof - received > MAX_AGE
    ):
        raise ValueError("stale_or_future")
    bid, top_bid, bids = _walk(book["bids"], False, rule.quantity)
    ask, top_ask, asks = _walk(book["asks"], True, rule.quantity)
    if top_bid >= top_ask:
        raise ValueError("locked_or_crossed")
    z = None
    if min(len(bids), len(asks)) >= 5:
        probs = np.array(
            [float(sum(bids[:n]) / (sum(bids[:n]) + sum(asks[:n]))) for n in (1, 3, 5)]
        )
        z = np.sqrt(np.array([probs, 1.0 - probs]).ravel() / 6)
    return {
        "bid": bid,
        "ask": ask,
        "mid": (bid + ask) / (2 * rule.quantity),
        "z": z,
        "received": received,
        "exchange": exchange,
    }


def _route(buy, sell, payer, seller, rule):
    outlay, proceeds = buy["ask"], sell["bid"]
    gross = proceeds - outlay
    fees = (outlay * payer.fee_bp + proceeds * seller.fee_bp) / BP
    reserve = outlay * rule.reserve_bp / BP
    adverse = (outlay + proceeds) * rule.adverse_bp / BP
    net = gross - fees - reserve - adverse
    if payer.cash < outlay * (1 + (payer.fee_bp + rule.adverse_bp) / BP) + reserve:
        return {"status": "cash"}
    if seller.units < rule.quantity:
        return {"status": "inventory"}
    return {
        "status": "eligible",
        "buy_vwap": str(outlay / rule.quantity),
        "sell_vwap": str(proceeds / rule.quantity),
        "gross": str(gross),
        "fees": str(fees),
        "inventory_reserve": str(reserve),
        "adverse": str(adverse),
        "net": str(net),
        "break_even_fee_bp": str(
            BP * (gross - reserve - adverse) / (outlay + proceeds)
        ),
        "positive": net > 0,
    }


def screen(books, asof, *, rule=Policy(), accounts=None):
    """Consider one route at a time. The quote amounts are mutually exclusive.

    A custom account mapping must cover each venue. A positive screen is a
    conditional depth calculation, never an assertion of tradeability.
    """
    asof = _utc(asof)
    if accounts is None:
        accounts = {v: Account() for v in books}
    marks, rejected, routes, forecasts = {}, {}, [], {}
    for venue, book in books.items():
        if "error" in book:
            rejected[venue] = "feed_error"
            continue
        try:
            marks[venue] = _mark(venue, book, asof, rule)
        except (TypeError, KeyError, ValueError, ArithmeticError) as exc:
            rejected[venue] = str(exc)
    for a, b in permutations(books, 2):
        if a not in marks or b not in marks:
            result = {"status": "book_unavailable"}
        elif any(
            abs(marks[a][k] - marks[b][k]) > SKEW for k in ("received", "exchange")
        ):
            result = {"status": "skew"}
        elif a not in accounts or b not in accounts:
            result = {"status": "account_missing"}
        else:
            result = _route(marks[a], marks[b], accounts[a], accounts[b], rule)
        routes.append({"buy": a, "sell": b, **result})
    if (
        len(marks) == len(books) == 3
        and all(m["z"] is not None for m in marks.values())
        and all(r["status"] != "skew" for r in routes)
    ):
        for target in marks:
            order = [k for k in marks if k != target] + [target]
            logs = np.log([float(marks[k]["mid"]) for k in order])
            d = pdist([marks[k]["z"] for k in order])
            cost, shared, independent = quote(logs, d)
            gap = float(logs[:2].mean() - logs[2])
            forecasts[target] = {
                "log_mid": float(logs[2]),
                "gap": gap,
                "cost": float(cost),
                "changes": {
                    "gte": float(shared - logs[2]),
                    "pair": float(independent - logs[2]),
                    "half": 0.5 * gap,
                    "zero": 0.0,
                },
            }
    return {
        "asof": asof.isoformat(),
        "rejected": rejected,
        "routes": routes,
        "forecasts": forecasts,
    }
