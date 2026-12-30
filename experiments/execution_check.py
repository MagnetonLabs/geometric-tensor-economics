"""Reconcile the V2 paper ledgers using the normalized replay frame boundary.

No model fitting, order transport or access to a study directory by default.
All strategy decisions use only the sealed calendar and exported forecasts.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import statistics
import zlib
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, localcontext
from itertools import product
from pathlib import Path

from gte_ade.v2 import replay

S = 1_000_000_000
STEP = S // 4
EXIT = 5 * S + STEP
BP = 10_000
Q = Decimal("0.01")
USD = Decimal("5000")
BTC = Decimal("0.05")
Z = Decimal(0)
CB = "coinbase"
VENUES = ("bitstamp", CB, "kraken")
FEES = (0, 5, 10, 25)
BASE = 10
MODELS = tuple(
    "linear geometry tensor gte boost boost_gte var lead_lag imbalance zero "
    "raw_spread volume kalman A prices_depth prices_depth_quotes C without_depth "
    "without_quotes without_trades without_coinbase without_kraken without_bitstamp "
    "product B D".split()
)
FEE_KEYS = tuple(map(str, FEES))
AMOUNTS = (*FEE_KEYS, "gross", "turnover", "fees", "adverse")
SERIES = tuple(product(("consensus", CB), ("1", "5", "30")))
META = ("y", "previous", "variation", "passage")
BOOKKEEPING = (
    "decisions pending_checks blocked_checks routes eligible gross_crosses "
    "net_candidates committed priced filled_legs partial_legs full partial "
    "unfilled mismatched unobservable profitable"
).split()


def _require(test, reason):
    if not test:
        raise ValueError(reason)


@dataclass(frozen=True)
class Quote:
    venue: str
    epoch: int
    receipt: int
    low: int
    high: int
    asks: tuple
    bids: tuple


def _read(venue, now, available):
    """Read a validated replay frame, never a raw order book.

    Replay._depth has already required ten noncrossed levels on each side,
    positive finite decimal strings, strict level order and any applicable CRC.
    The trading policy uses a narrower numerical range than the tape reader.
    """
    row = available.get(venue)
    if row is None:
        return "missing_book"
    if row["clock_ok"] is not True:
        return "clock_unknown"
    lo, hi, received = row["min_origin_ns"], row["max_origin_ns"], row["mono_ns"]
    _require(
        row["venue"] == venue and row.get("pair", "BTC/USD") == "BTC/USD",
        "Wrong replay identity",
    )
    _require(0 <= lo <= hi <= received <= now, "Broken replay clock interval")
    if now - lo > S:
        return "stale"
    sides = []
    for key in ("asks", "bids"):
        levels = tuple((Decimal(p), Decimal(q)) for p, q in row[key])
        if any(abs(x.adjusted()) > 18 for pair in levels for x in pair):
            return "invalid_number"
        sides.append(levels)
    return Quote(venue, row["generation"], received, lo, hi, *sides)


def _continuity(first, next_):
    if first.epoch != next_.epoch:
        return "discontinuity"
    if next_.receipt < first.receipt or next_.high < first.low:
        return "out_of_order"
    if first.receipt == next_.receipt and (first.bids, first.asks) != (
        next_.bids,
        next_.asks,
    ):
        return "conflicting_book"
    return None


def _skew(a, b):
    return a.high > b.low + S // 2 or b.high > a.low + S // 2


@dataclass(frozen=True)
class Sweep:
    volume: Decimal
    amount: Decimal
    consumed: tuple


def _walk(quote, side, *, depleted=None, bound=None, amount=Q):
    """Integrate price over available quantity, with side +1 for buying."""
    remainder = amount
    used = []
    for price, size in quote.asks if side == 1 else quote.bids:
        if bound is not None and side * (price - bound) > 0:
            break
        if depleted is not None:
            size -= depleted[quote.venue, side, price]
        if size > 0:
            take = min(size, remainder)
            used.append((price, take))
            remainder -= take
            if remainder == 0:
                break
    return Sweep(amount - remainder, sum((p * x for p, x in used), Z), tuple(used))


def _posting(side, notional, fee, *, reserve=False):
    # One signed USD posting. Take expenses from proceeds on a sale.
    charge = fee + 1 + (2 if reserve and side == 1 else 0)
    return notional * (-side * BP - charge) / BP


@dataclass(frozen=True)
class Pair:
    due: int
    buy: Quote
    sell: Quote
    ceiling: Decimal
    floor: Decimal
    expected: Decimal


class CrossBook:
    """One paired scenario. All balances move by observable postings only."""

    def __init__(self, fee):
        self.fee = fee
        self.cash = dict.fromkeys(VENUES, USD)
        self.stock = dict.fromkeys(VENUES, BTC)
        self.observed = {}
        self.last_fill = {}
        self.used = Counter()
        self.counter = Counter()
        self.rejected = Counter()
        self.due = None
        self.halt = None
        self.mark = None
        self.bought = self.sold = self.closed = self.shortfall = self.high = (
            self.drawdown
        ) = Z

    def _debit(self, notional):
        return _posting(1, notional, self.fee, reserve=True)

    def _credit(self, notional):
        return _posting(-1, notional, self.fee)

    def _remember(self, v, quotes):
        fresh = quotes[v]
        if isinstance(fresh, str):
            return fresh
        previous = self.observed.get(v)
        if previous:
            if fresh.epoch < previous.epoch or fresh.receipt < previous.receipt:
                return "out_of_order"
            if previous.epoch == fresh.epoch:
                reason = _continuity(previous, fresh)
                if reason:
                    return reason
        self.observed[v] = fresh
        return fresh

    def _candidate(self, now, buy, sell):
        if isinstance(buy, str):
            return buy
        if isinstance(sell, str):
            return sell
        if _skew(buy, sell):
            return "skew"
        debit = _walk(buy, 1, depleted=self.used)
        credit = _walk(sell, -1, depleted=self.used)
        if debit.volume < Q or credit.volume < Q:
            return "depth"
        ceiling = debit.consumed[-1][0] * (BP + 1) / BP
        floor = credit.consumed[-1][0] * (BP - 1) / BP
        if self.cash[buy.venue] + self._debit(Q * ceiling) < 0:
            return "cash"
        if self.stock[sell.venue] < Q:
            return "inventory"
        self.counter["eligible"] += 1
        self.counter["gross_crosses"] += int(credit.amount > debit.amount)
        estimate = self._debit(debit.amount) + self._credit(credit.amount)
        if estimate > 0:
            return Pair(now + STEP, buy, sell, ceiling, floor, estimate)
        return None

    def decide(self, now, quotes):
        self.counter["decisions"] += 1
        if self.halt or self.due:
            self.counter["blocked_checks" if self.halt else "pending_checks"] += 1
            return
        views = {}
        for v in VENUES:
            q = self._remember(v, quotes)
            if isinstance(q, Quote) and q.receipt <= self.last_fill.get(v, -1):
                q = "already_used_book"
            views[v] = q
        offers = []
        for a, b in product(VENUES, repeat=2):
            if a == b:
                continue
            self.counter["routes"] += 1
            result = self._candidate(now, views[a], views[b])
            if isinstance(result, str):
                self.rejected[result] += 1
            elif result:
                offers.append(result)
        if offers:
            self.counter["net_candidates"] += len(offers)
            self.counter["committed"] += 1
            self.due = min(
                offers, key=lambda x: (-x.expected, x.buy.venue, x.sell.venue)
            )

    def arrive(self, now, quotes):
        instruction = self.due
        if instruction is None or now < instruction.due:
            return
        self.due = None
        a, b = instruction.buy.venue, instruction.sell.venue
        buy = self._remember(a, quotes)
        sell = self._remember(b, quotes)
        if now - instruction.due > 100_000_000:
            self.halt = "missed_deadline"
        elif isinstance(buy, str) or isinstance(sell, str):
            self.halt = buy if isinstance(buy, str) else sell
        else:
            self.halt = (
                _continuity(instruction.buy, buy)
                or _continuity(instruction.sell, sell)
                or ("skew" if _skew(buy, sell) else None)
            )
        if self.halt:
            self.counter["unobservable"] += 1
            return
        x = _walk(buy, 1, depleted=self.used, bound=instruction.ceiling)
        y = _walk(sell, -1, depleted=self.used, bound=instruction.floor)
        self.counter["priced"] += 1
        for quote, side, leg in ((buy, 1, x), (sell, -1, y)):
            venue = quote.venue
            self.last_fill[venue] = quote.receipt
            for p, q in leg.consumed:
                self.used[venue, side, p] += q
            self.stock[venue] += side * leg.volume
            self.counter["filled_legs"] += int(leg.volume > 0)
            self.counter["partial_legs"] += int(0 < leg.volume < Q)
        debit = self._debit(x.amount)
        credit = self._credit(y.amount)
        self.cash[a] += debit
        self.cash[b] += credit
        self.bought += x.amount
        self.sold += y.amount
        pnl = debit + credit
        if x.volume != y.volume:
            self.halt = "unequal_fills"
            self.counter["mismatched"] += 1
            imbalance = x.volume - y.volume
            side = -1 if imbalance > 0 else 1
            replacement = _walk(
                buy if imbalance > 0 else sell,
                side,
                depleted=self.used,
                amount=abs(imbalance),
            )
            if replacement.volume == abs(imbalance):
                self.mark = pnl + _posting(
                    side, replacement.amount, self.fee, reserve=True
                )
            return
        status = {Z: "unfilled", Q: "full"}.get(x.volume, "partial")
        self.counter[status] += 1
        self.counter["profitable"] += int(pnl > 0)
        self.closed += pnl
        self.shortfall += instruction.expected - pnl
        self.high = max(self.high, self.closed)
        self.drawdown = max(self.drawdown, self.high - self.closed)

    def result(self):
        volume = self.bought + self.sold
        change = sum(self.cash.values()) - len(VENUES) * USD
        exposure = sum(self.stock.values()) - len(VENUES) * BTC
        pending = self.due is not None
        complete = not pending and not self.halt
        possible = Q if pending or self.counter["unobservable"] else Z
        _require(
            change == self._debit(self.bought) + self._credit(self.sold),
            "Cash conservation",
        )
        _require(
            min(*self.cash.values(), *self.stock.values()) >= 0, "Negative balance"
        )
        if self.halt != "unequal_fills":
            _require(
                change == self.closed and exposure == 0, "Unexplained inventory or cash"
            )
        return {k: self.counter[k] for k in BOOKKEEPING} | dict(
            rejections=dict(self.rejected),
            blocked_reason=self.halt,
            pending=pending,
            complete=complete,
            net_usd=float(self.closed) if complete else None,
            closed_pnl_usd=float(self.closed),
            closed_drawdown_usd=float(self.drawdown),
            marked_trade_usd=float(self.mark) if self.mark is not None else None,
            shortfall_usd=float(self.shortfall),
            turnover_usd=float(volume),
            fees_usd=float(volume * self.fee / BP),
            adverse_usd=float(volume / BP),
            reserve_usd=float(self.bought * 2 / BP),
            cash_change_usd=float(change),
            known_delta_btc=float(exposure),
            delta_btc_bounds=[float(exposure - possible), float(exposure + possible)],
            inventory={
                v: dict(cash_usd=float(self.cash[v]), btc=float(self.stock[v]))
                for v in VENUES
            },
        )


IDLE = dict.fromkeys(AMOUNTS, Z)
MISSING = dict.fromkeys(AMOUNTS)


def _trip(side, decision, entry, exit_):
    """Compute cash from each sweep directly, without a return or VWAP conversion."""
    first_error = (
        decision
        if isinstance(decision, str)
        else entry
        if isinstance(entry, str)
        else _continuity(decision, entry)
    )
    if first_error:
        return "unfilled", "entry_" + first_error, IDLE
    a = _walk(entry, side)
    if a.volume != Q:
        return "unfilled", "entry_depth", IDLE
    if USD + _posting(side, a.amount, BASE) < 0:
        return "unfilled", "cash", IDLE
    last_error = exit_ if isinstance(exit_, str) else _continuity(entry, exit_)
    if last_error:
        return "unresolved", "exit_" + last_error, MISSING
    b = _walk(exit_, -side)
    if b.volume != Q:
        return "unresolved", "exit_depth", MISSING
    flow = {}
    for fee in FEES:
        open_ = _posting(side, a.amount, fee)
        close = _posting(-side, b.amount, fee)
        cash = open_ + close
        funded = min(open_, cash) + USD >= 0
        flow[str(fee)] = cash if funded else None
    if flow[str(BASE)] is None:
        return "unresolved", "exit_cash", MISSING
    volume = a.amount + b.amount
    return (
        "filled",
        None,
        flow
        | dict(
            gross=side * (b.amount - a.amount),
            turnover=volume,
            fees=volume * BASE / BP,
            adverse=volume / BP,
        ),
    )


def _risk(rows, fee, turnover):
    values = [r[fee] / USD for r in rows if r[fee] is not None]
    n = len(values)
    missing = len(rows) - n
    summary = dict(
        scheduled=len(rows),
        n=n,
        missing=missing,
        cadence_seconds=10.0,
        turnover=turnover / USD if turnover is not None else None,
        status="unresolved" if missing else "ok",
        net=None,
        mean=None,
        sharpe=None,
        sortino=None,
        drawdown=None,
    )
    if not missing:
        peak = total = loss = Z
        for value in values:
            total += value
            peak = max(peak, total)
            loss = max(loss, peak - total)
        avg = total / n
        # Use unannualized sample volatility and downside RMS about zero.
        volatility = statistics.stdev(values) if n > 1 else Z
        downside = (sum((x * x for x in values if x < 0), Z) / n).sqrt()
        summary.update(
            net=total,
            mean=avg,
            drawdown=loss,
            sharpe=avg / volatility if volatility else None,
            sortino=avg / downside if downside else None,
        )
    return {k: float(v) if isinstance(v, Decimal) else v for k, v in summary.items()}


@dataclass
class Timeslot:
    start: int
    decision: Quote | str
    signals: dict
    entry: Quote | str = "missing_book"

    def post(self, ledgers, exit_="missing_book"):
        cache = {}
        for model, signal in self.signals.items():
            counts, issues, amounts = ledgers[model]
            if isinstance(signal, str):
                counts[signal] += 1
                amounts.append(IDLE)
                continue
            if signal not in cache:
                cache[signal] = _trip(signal, self.decision, self.entry, exit_)
            status, reason, flow = cache[signal]
            counts["attempts"] += 1
            counts["buys" if signal > 0 else "sales"] += 1
            counts[status] += 1
            if reason:
                issues[reason] += 1
            amounts.append(flow)


def _signal(start, quotes, books, estimates):
    if estimates is None:
        return Timeslot(start, quotes[CB], dict.fromkeys(MODELS, "unavailable"))
    # Keep the published binary64 spread convention at a strict decision boundary.
    ask, bid = (float(books[CB][side][0][0]) for side in ("asks", "bids"))
    hurdle = 22.0 + BP * (ask - bid) / ((ask + bid) / 2)
    signals = {
        k: (1 if q > hurdle else -1 if q < -hurdle else "flat")
        for k, q in estimates.items()
    }
    return Timeslot(start, quotes[CB], signals)


def _direction(counts, issues, rows):
    totals = {}
    for k in AMOUNTS:
        totals[k] = (
            None
            if any(row[k] is None for row in rows)
            else sum((row[k] for row in rows), Z)
        )
    names = "attempts buys sales filled unfilled unresolved unavailable flat".split()
    return {name: counts[name] for name in names} | dict(
        slots=len(rows),
        reasons=dict(issues),
        usd={k: float(v) if v is not None else None for k, v in totals.items()},
        by_fee_bp={f: _risk(rows, f, totals["turnover"]) for f in FEE_KEYS},
    )


def _impact(results):
    cash = {m: row["usd"]["10"] for m, row in results.items()}
    pairs = {
        "simple_information": ("C", "A"),
        "advanced_information": ("D", "B"),
        "representation_rich": ("D", "C"),
        **{m: ("C", m) for m in MODELS if m.startswith("without_")},
    }
    return {
        k: None if None in (cash[left], cash[right]) else cash[left] - cash[right]
        for k, (left, right) in pairs.items()
    }


def _forecasts(path, n):
    """Validate six complete grids. Retain only the prespecified decision signals."""
    seen = {pair: bytearray(n) for pair in SERIES}
    slot = {}
    with path.open(newline="", encoding="utf-8") as f:
        records = csv.reader(f, strict=True)
        header = next(records, [])
        columns = {*MODELS, *META, "target", "horizon", "second"}
        _require(
            len(header) == len(columns) and set(header) == columns, "Forecast columns"
        )
        for row in records:
            _require(len(row) == len(header), "Forecast field count")
            record = dict(zip(header, row, strict=True))
            second = record["second"]
            key = record["target"], record["horizon"]
            _require(
                key in seen and re.fullmatch("0|[1-9][0-9]{0,5}", second),
                "Forecast grid",
            )
            t = int(second)
            _require(t < n and seen[key][t] == 0, "Missing or duplicate forecast key")
            try:
                _require(
                    all("_" not in token and token.isascii() for token in row),
                    "Invalid CSV token",
                )
                vector = {m: float(record[m]) for m in MODELS if record[m]}
                finite = all(math.isfinite(v) for v in vector.values())
                ancillary = all(
                    not record[k] or math.isfinite(float(record[k])) for k in META
                )
            except ValueError as exc:
                raise ValueError("Bad numeric field in forecast export") from exc
            _require(
                finite and ancillary and len(vector) in (0, len(MODELS)),
                "Incomplete or non-finite forecast",
            )
            _require(
                not vector or vector["zero"] == 0, "Nonzero random walk prediction"
            )
            seen[key][t] = 2 if vector else 1
            if key == (CB, "5") and t % 10 == 0:
                slot[t] = vector or None
    mask = seen[CB, "5"]
    _require(
        all(mask) and all(m == mask for m in seen.values()),
        "Different or incomplete grids",
    )
    return mask, slot


def _available(frame):
    # Use the last observable stamp. A new exchange time cannot backdate receipt.
    return {
        k: b
        for k, b in frame.books.items()
        if b["exchange_ns"] is not None
        and abs(frame.utc_ns - b["exchange_ns"]) <= 2 * S
        and 0 <= frame.mono_ns - b["mono_ns"] <= S
    }


def _calendar(source, seconds, mask, signals):
    ledgers = {m: (Counter(), Counter(), []) for m in MODELS}
    pairs = [CrossBook(f) for f in FEES]
    pending = None
    first = last = origin = previous = None
    index = streak = eligible = 0
    statuses = Counter()
    broken = False
    for frame in source:
        now = frame.mono_ns
        if origin is None:
            origin = now
        _require(
            now % STEP == 0 and (previous is None or now == previous + STEP),
            "Irregular replay",
        )
        _require(now - origin <= 172800 * S, "Unsupported recording span")
        previous = now
        active = index < seconds
        if active:
            broken |= any(v["gaps"] for v in frame.activity.values())
        decision = active and now % S == 0
        settlement = any(p.due for p in pairs)
        action = pending and now - pending.start in (STEP, EXIT)
        if not (decision or settlement or action):
            continue
        books = _available(frame)
        quotes = {v: _read(v, now, books) for v in VENUES}
        if settlement:
            for p in pairs:
                p.arrive(now, quotes)
        if action:
            if now == pending.start + STEP:
                pending.entry = quotes[CB]
            else:
                pending.post(ledgers, quotes[CB])
                pending = None
        if not decision:
            continue
        # Matched routes inspect each tick, including initial and partial books.
        for p in pairs:
            p.decide(now, quotes)
        if index == 0:
            first = frame.utc_ns
            reason = "partial_initial_interval"
        elif broken:
            reason = "integrity_gap"
        elif len(frame.books) < 3:
            reason = "missing_or_stale"
        elif len(books) < 3:
            reason = "exchange_stamp"
        elif any(
            len(book[side]) < 10 for book in books.values() for side in ("bids", "asks")
        ):
            # Retain the panel's policy for a future replay accepting less depth.
            # Today's replay rejects such a tape before it can produce a frame.
            reason = "shallow_book"
        else:
            reason = "ok"
        statuses[reason] += 1
        broken = False
        last = frame.utc_ns
        streak = streak + 1 if reason == "ok" else 0
        _require(
            (mask[index] == 2) == (streak >= 6), "Forecast mask disagrees with replay"
        )
        eligible += int(streak >= 6)
        if index % 10 == 0:
            pending = _signal(now, quotes, books, signals[index])
        index += 1
    _require(index == seconds, "Incomplete replay calendar")
    if pending:
        pending.post(ledgers)
    direction = {m: _direction(*rows) for m, rows in ledgers.items()}
    result = dict(
        direction=direction,
        arbitrage={str(p.fee): p.result() for p in pairs},
        cash_difference_before_acquisition_usd=_impact(direction),
    )
    summary = dict(
        scheduled=index,
        observations=eligible,
        status=dict(statuses),
        start_utc_ns=first,
        end_utc_ns=last,
    )
    return result, summary


def recompute(tape, predictions, *, seconds):
    """Reconstruct paper cash flows and the decision calendar from local inputs."""
    _require(type(seconds) is int and 0 < seconds <= 43200, "Invalid schedule length")
    mask, signals = _forecasts(Path(predictions), seconds)
    with localcontext() as ctx:
        ctx.prec = 256
        return _calendar(replay.frames(tape), seconds, mask, signals)


def _digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _json_hash(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def _load(path):
    def unique(fields):
        obj = dict(fields)
        _require(len(obj) == len(fields), "Duplicate JSON key")
        return obj

    obj = json.loads(path.read_bytes(), object_pairs_hook=unique)
    _require(type(obj) is dict, "Expected a JSON object")
    return obj


def _identity(path):
    _require(path.is_file() and not path.is_symlink(), "Expected regular local files")
    s = path.stat()
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def _compare(expected, reported, field, counts):
    """Require identical shape, missingness, counts, rejection reasons and units."""
    _require(type(expected) is type(reported), f"Type mismatch at {field}")
    if isinstance(expected, dict):
        _require(expected.keys() == reported.keys(), f"Key mismatch at {field}")
        for key, value in expected.items():
            _compare(value, reported[key], f"{field}.{key}", counts)
        return
    if isinstance(expected, list):
        _require(len(expected) == len(reported), f"Length mismatch at {field}")
        for i, (x, y) in enumerate(zip(expected, reported, strict=True)):
            _compare(x, y, f"{field}[{i}]", counts)
        return
    counts["checked_leaves"] += 1
    ok = expected == reported
    if type(expected) is float:
        _require(
            math.isfinite(expected) and math.isfinite(reported), "Non-finite aggregate"
        )
        # The arbitrage report uses decimal cash flows directly. Directional
        # returns go through a binary64 entry-price conversion in the report.
        exact = (
            field.startswith("execution.arbitrage.")
            or field.endswith(".cadence_seconds")
            or (
                field.endswith((".fees", ".adverse", ".turnover"))
                and (expected == 0 or reported == 0)
            )
        )
        if not exact:
            if ".by_fee_bp." in field:
                ok = math.isclose(expected, reported, abs_tol=2e-13, rel_tol=2e-11)
            else:
                ok = math.isclose(expected, reported, abs_tol=1e-10, rel_tol=1e-12)
        counts["max_abs_delta"] = max(counts["max_abs_delta"], abs(expected - reported))
    _require(ok, f"Value mismatch at {field}")


def verify(tape, predictions, report, *, seconds, expected_report_sha256=None):
    """Verify one exported calendar. All path arguments must be supplied locally."""
    tape, predictions, report = map(Path, (tape, predictions, report))
    seal = report.with_name("seal.json")
    receipt = report.with_name("recorded.json")
    replay_file = Path(replay.__file__)
    paths = (tape, predictions, report, seal, receipt, replay_file)
    original = tuple(map(_identity, paths))
    doc, lock, record = map(_load, (report, seal, receipt))
    report_hash = _json_hash(doc)
    if expected_report_sha256 is not None:
        _require(expected_report_sha256 == report_hash, "Report digest mismatch")
    _require(type(seconds) is int and 0 < seconds <= 43200, "Invalid schedule length")
    for artifact in (doc, lock):
        _require(
            type(artifact.get("schema")) is int and artifact["schema"] == 1,
            "Wrong schema",
        )
    try:
        _require(
            type(lock["seconds"]) is int and lock["seconds"] == seconds,
            "Schedule mismatch",
        )
        _require(
            doc["seal_sha256"] == _json_hash(lock) == record["seal_sha256"],
            "Seal digest mismatch",
        )
        _require(
            lock["code"]["src/gte_ade/v2/replay.py"] == _digest(replay_file),
            "Unsealed replay",
        )
        _require(doc["receipt_sha256"] == _json_hash(record), "Receipt digest mismatch")
        _require(record["final_tape_sha256"] == _digest(tape), "Tape digest mismatch")
        _require(
            re.fullmatch("[0-9a-f]{64}", lock["development_tape_sha256"])
            and record["final_tape_sha256"] != lock["development_tape_sha256"],
            "Reused recording",
        )
        _require(
            doc["forecast_sha256"]
            == _digest(predictions)
            == doc["export_sha256"]["predictions.csv"],
            "Forecast digest mismatch",
        )
        execution, quality = recompute(tape, predictions, seconds=seconds)
        _require(quality["observations"] > 0, "No eligible forecast observations")
        counts = Counter()
        _compare(quality, {k: doc["quality"][k] for k in quality}, "quality", counts)
        clock_leaves = counts["checked_leaves"]
        _compare(execution, doc["execution"], "execution", counts)
    except (
        KeyError,
        TypeError,
        AttributeError,
        IndexError,
        EOFError,
        zlib.error,
        csv.Error,
    ) as exc:
        raise ValueError("Incomplete or malformed inputs") from exc
    _require(
        original == tuple(map(_identity, paths)),
        "An input changed during reconciliation",
    )
    return dict(
        status="matched",
        report_sha256=report_hash,
        tape_sha256=record["final_tape_sha256"],
        forecast_sha256=doc["forecast_sha256"],
        scheduled_seconds=seconds,
        models=len(MODELS),
        slots_per_model=len(range(0, seconds, 10)),
        arbitrage_scenarios=len(FEES),
        execution_leaves=counts["checked_leaves"] - clock_leaves,
        calendar_leaves=clock_leaves,
        max_abs_delta=counts["max_abs_delta"],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tape", type=Path)
    parser.add_argument("predictions", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--seconds", type=int, required=True)
    parser.add_argument("--expect-report-sha256", dest="expected_report_sha256")
    args = parser.parse_args()
    try:
        print(json.dumps(verify(**vars(args)), sort_keys=True, allow_nan=False))
    except (ValueError, OSError, ArithmeticError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
