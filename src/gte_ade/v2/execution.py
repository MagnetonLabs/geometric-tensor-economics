"""Paper fills against causal BTC/USD depth. No broker, order or transport API."""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from itertools import permutations
from numbers import Integral

VENUES = ("bitstamp", "coinbase", "kraken")
BP = Decimal(10_000)
FEES = (0, 5, 10, 25)
ZERO = Decimal(0)


def _number(x, *, positive=False):
    try:
        value = Decimal(str(x))
    except (ValueError, InvalidOperation) as error:
        raise ValueError("invalid_number") from error
    if (
        not value.is_finite()
        or value < 0
        or (positive and not value)
        or (value and not -18 <= value.adjusted() <= 18)
    ):
        raise ValueError("invalid_number")
    return value


def _ns(x, *, positive=False):
    if isinstance(x, bool) or not isinstance(x, Integral) or x < int(positive):
        raise ValueError("invalid_integer")
    return int(x)


def _levels(rows, *, asks):
    if not isinstance(rows, (tuple, list)):
        raise ValueError("malformed_book")
    result = []
    for level in rows:
        if not isinstance(level, (tuple, list)) or len(level) != 2:
            raise ValueError("malformed_book")
        raw_price, raw_qty = level
        price = _number(raw_price, positive=True)
        qty = _number(raw_qty, positive=True)
        if result and (price <= result[-1][0] if asks else price >= result[-1][0]):
            raise ValueError("unordered_levels")
        result.append((price, qty))
    if not result:
        raise ValueError("empty_book")
    return tuple(result)


@dataclass(frozen=True)
class _Book:
    generation: int
    receipt: int
    earliest: int
    latest: int
    asks: tuple
    bids: tuple


def _read(book, now, age, venue):
    if not isinstance(book, Mapping):
        raise ValueError("missing_book")
    if book.get("clock_ok") is not True:
        raise ValueError("clock_unknown")
    if book.get("venue", venue) != venue or book.get("pair", "BTC/USD") != "BTC/USD":
        raise ValueError("wrong_market")
    try:
        generation = _ns(book["generation"])
        receipt = _ns(book["mono_ns"])
        low = _ns(book["min_origin_ns"])
        high = _ns(book["max_origin_ns"])
        if not low <= high <= receipt <= now:
            raise ValueError("invalid_clock")
        if now - low > age:
            raise ValueError("stale")
        asks = _levels(book["asks"], asks=True)
        bids = _levels(book["bids"], asks=False)
    except (KeyError, TypeError) as error:
        raise ValueError("malformed_book") from error
    if bids[0][0] >= asks[0][0]:
        raise ValueError("crossed_book")
    return _Book(generation, receipt, low, high, asks, bids)


def _continuous(old, new):
    if old.generation != new.generation:
        raise ValueError("discontinuity")
    if old.receipt > new.receipt or new.latest < old.earliest:
        raise ValueError("out_of_order")
    if old.receipt == new.receipt and (old.bids != new.bids or old.asks != new.asks):
        raise ValueError("conflicting_book")


def _aligned(a, b, max_skew):
    if max(a.latest - b.earliest, b.latest - a.earliest) > max_skew:
        raise ValueError("skew")


@dataclass(frozen=True)
class _Fill:
    qty: Decimal
    usd: Decimal
    levels: tuple


def _sweep(book, buy, qty, limit=None, used=None):
    filled = total = ZERO
    levels = []
    for price, available in book.asks if buy else book.bids:
        if limit is not None and (price > limit if buy else price < limit):
            break
        if used:
            available -= used.get(price, ZERO)
        if available <= 0:
            continue
        part = min(available, qty - filled)
        levels.append((price, part))
        filled += part
        total += part * price
        if filled == qty:
            break
    return _Fill(filled, total, tuple(levels))


def _rates(fee_bp, adverse_bp, reserve_bp=0):
    rates = tuple(_number(x) / BP for x in (fee_bp, adverse_bp, reserve_bp))
    if sum(rates) >= 1:
        raise ValueError("costs must be below 100%")
    return rates


@dataclass(frozen=True)
class _Order:
    when: int
    buy: str
    sell: str
    books: tuple[_Book, _Book]
    buy_limit: Decimal
    sell_limit: Decimal
    gross: Decimal
    expected: Decimal


class Arbitrage:
    """Single pending paired IOC simulation with irrevocable route selection.

    Give check() and settle() the latest causal books on one monotonic time line.
    Missing legs and unbalanced fills halt the simulation. USD P&L then stays
    undefined. Each venue has separate balances and there is no capital transfer.
    """

    def __init__(
        self,
        *,
        qty="0.01",
        fee_bp=10,
        adverse_bp=1,
        reserve_bp=2,
        latency_ns=250_000_000,
        max_age_ns=1_000_000_000,
        max_skew_ns=500_000_000,
        max_late_ns=100_000_000,
        cash=5000,
        btc="0.05",
        limit_bp=1,
    ):
        self.qty = _number(qty, positive=True)
        self.fee, self.adverse, self.reserve = _rates(fee_bp, adverse_bp, reserve_bp)
        self.limit = _rates(limit_bp, 0)[0]
        self.latency = _ns(latency_ns)
        self.age = _ns(max_age_ns)
        self.skew = _ns(max_skew_ns)
        self.late = _ns(max_late_ns)
        self.cash = {v: _number(cash) for v in VENUES}
        self.btc = {v: _number(btc) for v in VENUES}
        self._start_btc = sum(self.btc.values())
        self._now = -1
        self._pending = None
        self._blocked = None
        self._last = {}
        self._seen = {}
        self._spent = {(v, side): Counter() for v in VENUES for side in (True, False)}
        self._rejections = Counter()
        self._counts = Counter()
        self._usd = Counter()
        self._peak = self._drawdown = ZERO
        self._mark = None

    @property
    def due_ns(self):
        if self._pending:
            return self._pending.when + self.latency
        return None

    def _advance(self, now_ns):
        now = _ns(now_ns)
        if now < self._now:
            raise ValueError("nonmonotonic replay")
        self._now = now
        return now

    def _latest(self, books, venue, now):
        """Accept newer generations between commitments, never earlier receipts."""
        if not isinstance(books, Mapping):
            raise ValueError("missing_book")
        book = _read(books.get(venue), now, self.age, venue)
        old = self._seen.get(venue)
        if old is not None:
            if book.generation < old.generation or book.receipt < old.receipt:
                raise ValueError("out_of_order")
            if book.generation == old.generation:
                _continuous(old, book)
        self._seen[venue] = book
        return book

    def _cost(self, buy_usd, sell_usd):
        return buy_usd * (self.fee + self.adverse + self.reserve), sell_usd * (
            self.fee + self.adverse
        )

    def check(self, now_ns, books):
        """Commit the highest positive, fully funded net quote. No settlement here."""
        now = self._advance(now_ns)
        self._counts["decisions"] += 1
        if self._blocked or self._pending:
            self._counts["blocked_checks" if self._blocked else "pending_checks"] += 1
            return None
        valid, errors = {}, {}
        for venue in VENUES:
            try:
                book = self._latest(books, venue, now)
                if book.receipt <= self._last.get(venue, -1):
                    raise ValueError("already_used_book")
                valid[venue] = book
            except ValueError as error:
                errors[venue] = str(error)
        best = None
        for a, b in permutations(VENUES, 2):
            self._counts["routes"] += 1
            if a in errors or b in errors:
                self._rejections[errors.get(a) or errors[b]] += 1
                continue
            buy, sell = valid[a], valid[b]
            try:
                _aligned(buy, sell, self.skew)
            except ValueError as error:
                self._rejections[str(error)] += 1
                continue
            x = _sweep(buy, True, self.qty, used=self._spent[a, True])
            y = _sweep(sell, False, self.qty, used=self._spent[b, False])
            if min(x.qty, y.qty) < self.qty:
                self._rejections["depth"] += 1
                continue
            # Only lock a route affordable even at the worst allowed price.
            buy_limit = x.levels[-1][0] * (1 + self.limit)
            sell_limit = y.levels[-1][0] * (1 - self.limit)
            cap = self.qty * buy_limit
            if cap + self._cost(cap, ZERO)[0] > self.cash[a]:
                self._rejections["cash"] += 1
                continue
            if self.btc[b] < self.qty:
                self._rejections["inventory"] += 1
                continue
            self._counts["eligible"] += 1
            gross = y.usd - x.usd
            self._counts["gross_crosses"] += int(gross > 0)
            net = gross - sum(self._cost(x.usd, y.usd))
            if net > 0:
                self._counts["net_candidates"] += 1
                # VENUES is sorted. The first pair wins an exact tie.
                if best is None or net > best.expected:
                    best = _Order(
                        now, a, b, (buy, sell), buy_limit, sell_limit, gross, net
                    )
        if best is None:
            return None
        self._pending = best
        self._counts["committed"] += 1
        return dict(
            buy=best.buy,
            sell=best.sell,
            qty=float(self.qty),
            due_ns=self.due_ns,
            estimated_gross_usd=float(best.gross),
            estimated_net_usd=float(best.expected),
            buy_limit=float(best.buy_limit),
            sell_limit=float(best.sell_limit),
        )

    def settle(self, now_ns, books):
        """At the first due tick, sweep the committed legs regardless of profitability."""
        now = self._advance(now_ns)
        order = self._pending
        if order is None or now < self.due_ns:
            return None
        a, b = order.buy, order.sell
        outcome = dict(
            buy=a,
            sell=b,
            committed_ns=order.when,
            settled_ns=now,
            due_ns=self.due_ns,
            estimated_net_usd=float(order.expected),
        )
        try:
            if now - self.due_ns > self.late:
                raise ValueError("missed_deadline")
            buy = self._latest(books, a, now)
            sell = self._latest(books, b, now)
            _continuous(order.books[0], buy)
            _continuous(order.books[1], sell)
            _aligned(buy, sell, self.skew)
        except ValueError as error:
            # A lost market after committing cannot be converted into a safe cancel.
            self._blocked = str(error)
            self._pending = None
            self._counts["unobservable"] += 1
            return outcome | dict(
                status="unresolved",
                reason=self._blocked,
                bought_btc=None,
                sold_btc=None,
                net_usd=None,
            )
        self._pending = None
        self._last[a], self._last[b] = buy.receipt, sell.receipt
        x = _sweep(buy, True, self.qty, order.buy_limit, self._spent[a, True])
        y = _sweep(sell, False, self.qty, order.sell_limit, self._spent[b, False])
        for venue, side, leg in [(a, True, x), (b, False, y)]:
            for price, amount in leg.levels:
                self._spent[venue, side][price] += amount
        cost_x, cost_y = self._cost(x.usd, y.usd)
        self.cash[a] -= x.usd + cost_x
        self.cash[b] += y.usd - cost_y
        self.btc[a] += x.qty
        self.btc[b] -= y.qty
        turnover = x.usd + y.usd
        change = y.usd - x.usd - cost_x - cost_y
        self._usd["cash_change"] += change
        self._usd["turnover"] += turnover
        self._usd["fees"] += self.fee * turnover
        self._usd["adverse"] += self.adverse * turnover
        self._usd["reserve"] += self.reserve * x.usd
        self._counts["priced"] += 1
        self._counts["filled_legs"] += int(x.qty > 0) + int(y.qty > 0)
        self._counts["partial_legs"] += int(0 < x.qty < self.qty) + int(
            0 < y.qty < self.qty
        )
        outcome.update(
            bought_btc=float(x.qty),
            sold_btc=float(y.qty),
            cash_change_usd=float(change),
            turnover_usd=float(turnover),
        )
        if x.qty != y.qty:
            self._blocked = "unequal_fills"
            self._counts["mismatched"] += 1
            # Value the discrepancy on the venue of the larger fill,
            # using unconsumed opposite depth. This is a mark only.
            cover_buy = x.qty < y.qty
            extra = abs(x.qty - y.qty)
            mark = _sweep(
                sell if cover_buy else buy,
                cover_buy,
                extra,
                used=self._spent[b if cover_buy else a, cover_buy],
            )
            if mark.qty == extra:
                if cover_buy:
                    self._mark = change - mark.usd - self._cost(mark.usd, ZERO)[0]
                else:
                    self._mark = change + mark.usd - self._cost(ZERO, mark.usd)[1]
            return outcome | dict(
                status="unresolved",
                reason=self._blocked,
                net_usd=None,
                marked_trade_usd=float(self._mark) if self._mark is not None else None,
            )
        status = "full" if x.qty == self.qty else "partial" if x.qty else "unfilled"
        self._counts[status] += 1
        self._counts["profitable"] += int(change > 0)
        self._usd["closed"] += change
        self._usd["shortfall"] += order.expected - change
        self._peak = max(self._peak, self._usd["closed"])
        self._drawdown = max(self._drawdown, self._peak - self._usd["closed"])
        return outcome | dict(
            status=status,
            net_usd=float(change),
            shortfall_usd=float(order.expected - change),
        )

    def summary(self):
        """JSON-safe scenario totals. Balances include only observable simulated legs."""
        complete = self._blocked is None and self._pending is None
        exposure = sum(self.btc.values()) - self._start_btc
        bound = self.qty if self._pending or self._counts["unobservable"] else ZERO
        counters = (
            "decisions pending_checks blocked_checks routes eligible gross_crosses "
            "net_candidates committed priced filled_legs partial_legs full partial "
            "unfilled mismatched unobservable profitable"
        ).split()
        return {
            **{k: self._counts[k] for k in counters},
            "rejections": dict(self._rejections),
            "blocked_reason": self._blocked,
            "pending": self._pending is not None,
            "complete": complete,
            "net_usd": float(self._usd["closed"]) if complete else None,
            "closed_pnl_usd": float(self._usd["closed"]),
            "closed_drawdown_usd": float(self._drawdown),
            "marked_trade_usd": float(self._mark) if self._mark is not None else None,
            **{
                k + "_usd": float(self._usd[k])
                for k in (
                    "shortfall",
                    "turnover",
                    "fees",
                    "adverse",
                    "reserve",
                    "cash_change",
                )
            },
            "known_delta_btc": float(exposure),
            "delta_btc_bounds": [float(exposure - bound), float(exposure + bound)],
            "inventory": {
                v: {"cash_usd": float(self.cash[v]), "btc": float(self.btc[v])}
                for v in VENUES
            },
        }


def directional(
    side,
    decision_ns,
    horizon_ns,
    decision,
    entry,
    exit_,
    *,
    qty="0.01",
    fee_bp=10,
    adverse_bp=1,
    latency_ns=250_000_000,
    max_age_ns=1_000_000_000,
    cash=5000,
    btc="0.05",
):
    """One independent, pre-funded Coinbase round trip. Fractions of entry notional.

    Supply individual book snapshots as known by decision time, decision plus
    latency, and decision plus latency plus horizon. Choose side (+1, -1, 0)
    and horizon before inspecting either later book. Unknown exits yield no P&L.
    """
    if (
        isinstance(side, bool)
        or not isinstance(side, Integral)
        or side not in (-1, 0, 1)
    ):
        raise ValueError("expected a side in {-1, 0, 1}")
    start, horizon = _ns(decision_ns), _ns(horizon_ns, positive=True)
    enter = start + _ns(latency_ns)
    age = _ns(max_age_ns)
    amount = _number(qty, positive=True)
    cash, btc = _number(cash), _number(btc)
    fee, adverse, _ = _rates(fee_bp, adverse_bp)
    if adverse + max(FEES) / BP >= 1:
        raise ValueError("invalid adverse reserve for stress fees")

    def unavailable(reason, status="unfilled", entry_vwap=None):
        value = None if status == "unresolved" else 0.0
        return dict(
            status=status,
            reason=reason,
            side=int(side),
            entry_vwap=entry_vwap,
            exit_vwap=None,
            gross=value,
            turnover=value,
            fees=value,
            adverse=value,
            net=value,
            net_bp=value,
            net_by_fee_bp={str(b): value for b in FEES},
        )

    if not side:
        return unavailable(None, "flat")
    buy = side > 0
    if not buy and btc < amount:
        return unavailable("inventory")
    try:
        observed = _read(decision, start, age, "coinbase")
        book = _read(entry, enter, age, "coinbase")
        _continuous(observed, book)
    except ValueError as error:
        return unavailable("entry_" + str(error))
    a = _sweep(book, buy, amount)
    if a.qty != amount:
        return unavailable("entry_depth")
    if buy and cash < a.usd * (1 + fee + adverse):
        return unavailable("cash")
    vwap = float(a.usd / amount)
    try:
        closing = _read(exit_, enter + horizon, age, "coinbase")
        _continuous(book, closing)
    except ValueError as error:
        return unavailable("exit_" + str(error), "unresolved", vwap)
    b = _sweep(closing, not buy, amount)
    if b.qty != amount:
        return unavailable("exit_depth", "unresolved", vwap)

    gross = int(side) * (b.usd - a.usd) / a.usd
    turnover = (a.usd + b.usd) / a.usd

    def after(rate):
        if buy and cash < a.usd * (1 + rate + adverse):
            return None
        if not buy and cash + a.usd * (1 - rate - adverse) < b.usd * (
            1 + rate + adverse
        ):
            return None
        return float(gross - turnover * (rate + adverse))

    net = after(fee)
    if net is None:
        return unavailable("exit_cash", "unresolved", vwap)
    return dict(
        status="filled",
        reason=None,
        side=int(side),
        entry_vwap=vwap,
        exit_vwap=float(b.usd / amount),
        gross=float(gross),
        turnover=float(turnover),
        fees=float(fee * turnover),
        adverse=float(adverse * turnover),
        net=net,
        net_bp=net * 10000,
        net_by_fee_bp={str(bps): after(bps / BP) for bps in FEES},
    )
