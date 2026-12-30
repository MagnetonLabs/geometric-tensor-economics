"""One-pass, receipt-time BTC/USD replay. Exhaust iterators to validate a session."""

import gzip
import json
import math
import re
import zlib
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

VENUES = ("bitstamp", "coinbase", "kraken")
SECOND = 1_000_000_000
STEP_NS = SECOND // 4
MAX_AGE_NS = SECOND
MAX_RTT_NS = SECOND // 2
PROBE_TTL_NS = 65 * SECOND
CLOCKS = {"coinbase": ("rest_time", 1_000_000), "kraken": ("ws_pong", 1_000)}
DECIMAL = re.compile(r"[0-9]+(?:\.[0-9]+)?")
Event = dict
Activity = dict[str, int | float]


@dataclass(frozen=True, slots=True)
class Frame:
    mono_ns: int
    utc_ns: int
    books: dict[str, Event]
    activity: dict[str, Activity]


def _uint(value):
    if type(value) is not int or not 0 <= value < 10**24:
        raise ValueError("invalid integer")
    return value


@lru_cache(maxsize=16384)
def _positive(value):
    if not isinstance(value, str) or len(value) > 100 or not DECIMAL.fullmatch(value):
        raise ValueError("invalid decimal")
    number = Decimal(value)
    if not number or abs(number.adjusted()) > 30:
        raise ValueError("invalid price or quantity")
    return number


def _depth(e):
    bids, asks = e["bids"], e["asks"]
    for side, descending in ((bids, True), (asks, False)):
        if not isinstance(side, list) or len(side) != 10:
            raise ValueError("expected depth ten")
        prev = None
        for level in side:
            if not isinstance(level, list) or len(level) != 2:
                raise ValueError("invalid level")
            price = _positive(level[0])
            _positive(level[1])
            if prev is not None and (price >= prev if descending else price <= prev):
                raise ValueError("unordered levels")
            prev = price
    if _positive(bids[0][0]) >= _positive(asks[0][0]):
        raise ValueError("crossed book")
    if e.get("crc32") is not None or e["venue"] == "kraken":
        # Preserve the recorded fractional zeros. Asks precede bids in Kraken v2.
        digits = "".join(
            x.replace(".", "").lstrip("0")
            for side in (asks, bids)
            for row in side
            for x in row
        )
        if _uint(e["crc32"]) != zlib.crc32(digits.encode("ascii")):
            raise ValueError("book CRC32 mismatch")


@dataclass
class _Integrity:
    counts: Counter = field(default_factory=Counter)
    connected: bool = False
    snapshot: bool = False
    last_exchange: int | None = None
    trade_id: int | None = None
    sequence: int | None = None

    def check(self, e):
        kind, v, ts, seq = e["kind"], e["venue"], e["exchange_ns"], e["seq"]
        if e.get("pair", "BTC/USD") != "BTC/USD":
            raise ValueError("wrong pair")
        if kind != "trade" and seq is not None:
            raise ValueError("unexpected sequence")
        if kind in ("connected", "gap", "end") and ts is not None:
            raise ValueError("unexpected exchange time")
        if kind in ("trade", "book") and not self.connected:
            raise ValueError("disconnected venue")
        if kind in ("connected", "gap"):
            self.connected = kind == "connected"
            if self.connected and (
                e["pair"] != "BTC/USD"
                or _uint(e["session"]) != self.counts["connected"] + 1
            ):
                raise ValueError("invalid session")
            if not self.connected and not e["reason"]:
                raise ValueError("missing gap reason")
            self.snapshot = False
            self.last_exchange = self.trade_id = self.sequence = None
        elif kind == "book":
            if e["snapshot"] is not (v == "bitstamp" or not self.snapshot):
                raise ValueError("invalid snapshot order")
            if ts is not None or v != "coinbase" or self.snapshot:
                if _uint(ts) < (self.last_exchange or 0):
                    raise ValueError("book time regression")
            _depth(e)
            self.snapshot, self.last_exchange = True, ts
        elif kind == "trade":
            _uint(ts)
            tid = e["trade_id"]
            if not isinstance(tid, str) or not re.fullmatch("[0-9]{1,24}", tid):
                raise ValueError("invalid trade ID")
            tid = int(tid)
            if self.trade_id is not None:
                if tid <= self.trade_id or (
                    v != "bitstamp" and tid != self.trade_id + 1
                ):
                    raise ValueError("trade ID gap or regression")
            if v == "bitstamp":
                if seq is not None:
                    raise ValueError("unexpected sequence")
            else:
                _uint(seq)
                if v == "kraken" and seq != tid:
                    raise ValueError("trade ID and sequence disagree")
                if self.sequence is not None and seq <= self.sequence:
                    raise ValueError("trade sequence regression")
            if e["side"] not in ("buy", "sell"):
                raise ValueError("invalid trade side")
            _positive(e["price"])
            _positive(e["qty"])
            self.trade_id, self.sequence = tid, seq
        elif kind == "clock":
            _uint(ts)
            _uint(e["rtt_ns"])
            if (e["source"], _uint(e["resolution_ns"])) != CLOCKS.get(v):
                raise ValueError("invalid probe source or resolution")
        elif kind == "end":
            if e["reason"] != "duration":
                raise ValueError("interrupted recording")
            counts = Counter(
                {
                    k: _uint(n)
                    for k, n in e["counts"].items()
                    if k not in ("heartbeats", "clock_failures")
                }
            )
            if counts != self.counts:
                raise ValueError("end counts disagree")
        else:
            raise ValueError("invalid kind")
        self.counts[kind] += 1


def _validated(source):
    state = {v: _Integrity() for v in VENUES}
    last, ended = 0, set()
    for ordinal, e in enumerate(source, 1):
        try:
            if _uint(e["ordinal"]) != ordinal:
                raise ValueError("nonconsecutive ordinal")
            if _uint(e["mono_ns"]) < last:
                raise ValueError("receipt time regression")
            last = e["mono_ns"]
            _uint(e["utc_ns"])
            v = e["venue"]
            if v not in state or v in ended or (ended and e["kind"] != "end"):
                raise ValueError("invalid venue or event after end")
            state[v].check(e)
            if e["kind"] == "end":
                ended.add(v)
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise ValueError(f"record {ordinal}: {error}") from error
        yield e
    if len(ended) != len(VENUES):
        raise ValueError("missing end markers")


def _decode(path):
    with gzip.open(path, "rb") as tape:
        for line in tape:
            yield json.loads(line)


def events(path: str | Path) -> Iterator[Event]:
    """Yield normalized events in recorder order. Gzip and end checks require EOF."""
    return _validated(_decode(path))


def _activity():
    return dict(
        trades=0, buy_qty=0.0, sell_qty=0.0, updates=0, ofi=0.0, variation=0.0, gaps=0
    )


def _drift(elapsed):
    return (elapsed + 9_999) // 10_000  # 100 ppm, rounded outward


def _origins(e, probe):
    t, ts = e["mono_ns"], e["exchange_ns"]
    if not probe or ts is None or t - probe["mono_ns"] > PROBE_TTL_NS:
        return None, None
    rtt = probe["rtt_ns"]
    delta = ts - probe["exchange_ns"]
    # Server observation somewhere in [probe receipt - RTT, probe receipt].
    center = probe["mono_ns"] + delta
    error = probe["resolution_ns"] + 2_000_000 + _drift(abs(delta) + rtt)
    batch = 50_000_000 if e["venue"] == "coinbase" and not e["snapshot"] else 0
    return center - rtt - error - batch, min(t, center + error)


@dataclass
class _Venue:
    activity: Activity = field(default_factory=_activity)
    generation: int = 0
    connected: bool = False
    probe: Event | None = None
    book: Event | None = None
    top: tuple | None = None
    clock_until: int = 0

    def reset(self, *, keep_probe=False):
        self.activity["gaps"] += 1
        self.generation += 1
        self.book = self.top = None
        if not keep_probe:
            self.probe = None

    def update(self, e, last_jump):
        kind = e["kind"]
        if kind == "gap":
            self.reset()
            self.connected = False
        elif kind == "connected":
            if self.connected:
                self.reset()
            self.connected = True
        elif kind == "clock":
            if e["rtt_ns"] <= MAX_RTT_NS and e["mono_ns"] - e["rtt_ns"] >= last_jump:
                self.probe = e
        elif kind == "trade":
            self.activity["trades"] += 1
            self.activity[e["side"] + "_qty"] += float(e["qty"])
        elif kind == "book":
            self._quote(e)

    def _quote(self, e):
        a = self.activity
        a["updates"] += 1
        low, high = _origins(e, self.probe)
        if low is not None and (
            low < 0 or low > high or e["mono_ns"] - low > MAX_AGE_NS
        ):
            # A later valid quote in this same quarter cannot hide this break.
            self.reset(keep_probe=True)
            return
        bid, bq = e["bids"][0]
        ask, aq = e["asks"][0]
        b, x, s, y = _positive(bid), float(bq), _positive(ask), float(aq)
        if self.top is not None:
            pb, px, ps, py = self.top
            a["ofi"] += (x if b >= pb else 0) - (px if b <= pb else 0)
            a["ofi"] += (py if s >= ps else 0) - (y if s <= ps else 0)
            a["variation"] += (
                abs(math.log((float(b) + float(s)) / (float(pb) + float(ps)))) * 1e4
            )
        self.top = b, x, s, y
        self.clock_until = 0 if low is None else self.probe["mono_ns"] + PROBE_TTL_NS
        self.book = dict(
            e,
            generation=self.generation,
            clock_ok=low is not None,
            min_origin_ns=low,
            max_origin_ns=high,
        )

    def visible(self, now):
        book = self.book
        if book is None:
            return None
        origin = book["min_origin_ns"] if book["clock_ok"] else book["mono_ns"]
        if now - origin > MAX_AGE_NS:
            return None
        if book["clock_ok"] and now > self.clock_until:
            return dict(book, clock_ok=False, min_origin_ns=None, max_origin_ns=None)
        return book


def _sample(state, tick, offset):
    activity, books = {}, {}
    for venue, market in state.items():
        activity[venue], market.activity = market.activity, _activity()
        if (book := market.visible(tick)) is not None:
            books[venue] = book
    return Frame(tick, tick + offset, books, activity)


def _frames(source):
    tick, last, offset, last_jump = None, None, 0, 0
    state = {v: _Venue() for v in VENUES}
    for e in source:
        now = e["mono_ns"]
        if tick is None:
            tick = ((now + STEP_NS - 1) // STEP_NS) * STEP_NS
        # Strictly earlier ticks see neither this observation nor its UTC offset.
        while tick < now:
            yield _sample(state, tick, offset)
            tick += STEP_NS
        current = e["utc_ns"] - now
        if last is not None and abs(current - offset) > 50_000_000 + _drift(now - last):
            last_jump = now
            for venue in state.values():
                venue.reset()
        last, offset = now, current
        state[e["venue"]].update(e, last_jump)
    if tick is not None and tick == last:
        yield _sample(state, tick, offset)


def frames_from_events(source: Iterable[Event]) -> Iterator[Frame]:
    """Replay one complete normalized iterable, including all three end records."""
    return _frames(_validated(source))


def frames(path: str | Path) -> Iterator[Frame]:
    """Stream aligned 250 ms frames. Shared book dictionaries are read-only by convention."""
    return _frames(events(path))
