"""Recount V2 normalized receipts with Python's standard library, without frame replay.

The comparison is intentionally separate from the study pipeline. Clock
assumptions and field definitions are shared. No forecasts or order logic.
"""

import argparse
import binascii
import bisect
import gzip
import hashlib
import json
import math
import os
import re
import sqlite3
import zlib
from collections import Counter
from contextlib import closing
from decimal import Decimal, localcontext
from functools import lru_cache
from itertools import accumulate
from pathlib import Path

NANO = 1_000_000_000
MS = 1_000_000
# A recorder run requests at most one day. Allow a day of shutdown slack
# but reject corrupt timestamps before allocating a very long empty grid.
MAX_SPAN = 2 * 86_400 * NANO
VENUES = ("coinbase", "kraken", "bitstamp")
PROBES = {"coinbase": ("rest_time", MS), "kraken": ("ws_pong", 1_000)}
CONTROL = {"end", "gap", "connected"}
REASONS = (
    "ok",
    "exchange_stamp",
    "missing_or_stale",
    "integrity_gap",
    "partial_initial_interval",
)


def _need(ok, reason):
    if not ok:
        raise ValueError(reason)


def _number(value):
    _need(type(value) is int and 0 <= value < 10**24, "Expected a nonnegative integer")
    return value


def _unique(fields):
    obj = dict(fields)
    _need(len(obj) == len(fields), "Repeated JSON field")
    return obj


def _nonfinite(_):
    raise ValueError("Non-finite constant in JSON")


def _read(line):
    obj = json.loads(line, object_pairs_hook=_unique, parse_constant=_nonfinite)
    _need(isinstance(obj, dict), "Expected a JSON object")
    return obj


@lru_cache(maxsize=32768)
def _decimal(s):
    _need(
        isinstance(s, str)
        and len(s) <= 100
        and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", s),
        "Bad numeric string",
    )
    d = Decimal(s)
    _need(d > 0 and -30 <= d.adjusted() <= 30, "Invalid depth or size")
    return d


def _levels(e):
    result = []
    strings = []
    for side in ("asks", "bids"):
        rows = e[side]
        _need(isinstance(rows, list) and len(rows) == 10, "Book depth differs from ten")
        for pair in rows:
            _need(isinstance(pair, list) and len(pair) == 2, "Invalid book tuple")
            result.append((_decimal(pair[0]), _decimal(pair[1])))
            strings.extend(pair)
    prices = [p for p, x in result]
    ascending = prices[10:][::-1] + prices[:10]
    _need(
        all(b > a for a, b in zip(ascending, ascending[1:])), "Unsorted or crossed book"
    )
    if e["venue"] == "kraken" or e.get("crc32") is not None:
        digits = "".join(s.replace(".", "").lstrip("0") for s in strings)
        _need(
            binascii.crc32(digits.encode()) == _number(e["crc32"]),
            "Kraken book checksum failed",
        )
    return result


class _Distribution:
    """Reconstruct nearest ranks from a compact frequency table."""

    def __init__(self):
        self.hist = Counter()
        self.total = self.n = 0
        self.minimum = self.maximum = None

    def add(self, value, *, whole=False):
        # The quality report reduces durations to 10 significant binary
        # digits, except for outages measured in whole seconds.
        step = 1 if whole else 2 ** max(0, value.bit_length() - 10)
        approx = value - value % step if value >= 0 else value + (-value) % step
        self.hist[approx] += 1
        self.total += value
        self.n += 1
        if self.n == 1 or value < self.minimum:
            self.minimum = value
        if self.n == 1 or value > self.maximum:
            self.maximum = value

    def report(self):
        if self.n == 0:
            return dict(
                n=0, mean=None, min=None, max=None, p50=None, p95=None, p99=None
            )
        keys = sorted(self.hist)
        ranks = list(accumulate(self.hist[k] for k in keys))

        def at(q):
            pos = bisect.bisect_left(ranks, (q * self.n + 99) // 100)
            return sorted((self.minimum, keys[pos], self.maximum))[1] / MS

        return dict(
            n=self.n,
            mean=self.total / self.n / MS,
            min=self.minimum / MS,
            max=self.maximum / MS,
            p50=at(50),
            p95=at(95),
            p99=at(99),
        )


def _drift(delta):
    return -(-delta // 10_000)


class _Timing:
    def __init__(self):
        self.count = Counter()
        self.metrics = {
            k: _Distribution()
            for k in (
                "apparent_age_ms",
                "interarrival_ms",
                "youngest_age_ms",
                "oldest_age_ms",
                "clock_width_ms",
            )
        }
        self.last = self.exchange = None

    def receive(self, e, probe):
        r = e["mono_ns"]
        stamp = e["exchange_ns"]
        self.count["events"] += 1
        if self.last is not None:
            self.metrics["interarrival_ms"].add(r - self.last)
            self.count["same_receipt"] += int(self.last == r)
        self.last = r
        if stamp is None:
            self.count["missing_stamp"] += 1
            return None
        if self.exchange is not None and stamp < self.exchange:
            self.count["source_time_regressions"] += 1
        self.exchange = stamp
        apparent = e["utc_ns"] - stamp
        self.count["negative_apparent_age"] += int(apparent < 0)
        self.count["over_one_second_apparent"] += int(apparent > NANO)
        self.metrics["apparent_age_ms"].add(apparent)
        if probe is None or r - probe["mono_ns"] > 65 * NANO:
            self.count["no_probe"] += 1
            return None
        # Infer ages directly as local elapsed time since probe less
        # exchange-clock elapsed time, with asymmetric error allowances.
        rtt = probe["rtt_ns"]
        d = stamp - probe["exchange_ns"]
        sweep = (
            50 * MS
            if e["venue"] == "coinbase" and e["kind"] == "book" and not e["snapshot"]
            else 0
        )
        uncertainty = 2 * MS + probe["resolution_ns"] + _drift(abs(d) + rtt)
        age = r - probe["mono_ns"] - d
        youngest = max(0, age - uncertainty)
        oldest = age + uncertainty + rtt + sweep
        if not youngest <= oldest <= r:
            self.count["impossible_interval"] += 1
            return -1
        self.metrics["youngest_age_ms"].add(youngest)
        self.metrics["oldest_age_ms"].add(oldest)
        self.metrics["clock_width_ms"].add(oldest - youngest)
        self.count["bound_exceeds_one_second"] += int(oldest > NANO)
        return oldest

    def report(self):
        return {
            k: self.count[k]
            for k in (
                "events",
                "same_receipt",
                "missing_stamp",
                "source_time_regressions",
                "negative_apparent_age",
                "over_one_second_apparent",
                "no_probe",
                "impossible_interval",
                "bound_exceeds_one_second",
            )
        } | {k: v.report() for k, v in self.metrics.items()}


def _gap_category(reason):
    _need(isinstance(reason, str) and reason, "Missing gap reason")
    for group, pattern in (
        ("checksum", "checksum"),
        ("sequence", "trade_id|missing_match|sequence"),
        ("subscription", "subscription"),
        ("timeout", "timeout"),
        ("clock", "timestamp|time_regression|pong"),
        ("book", "book|depth|snapshot|level"),
        ("transport", "connection|socket|reconnect|oserror"),
    ):
        if re.search(pattern, reason.lower()):
            return group
    return "other"


def _score(n, d):
    return dict(n=n, denominator=d, fraction=n / d if d else None)


def _coverage(series):
    """Reduce rows only after each observation second has been settled."""
    n = Counter()
    reasons = Counter()
    age, bound, outages = _Distribution(), _Distribution(), _Distribution()
    good = bad = 0
    for index, (reason, updates, trades, reset, receipt, oldest) in enumerate(series):
        n["scheduled_seconds"] += 1
        if index:
            n["full_seconds"] += 1
            n["reset_seconds"] += int(reset)
            n["update_seconds"] += int(updates)
            n["reset_free_update_seconds"] += int(updates and not reset)
            n["trade_seconds"] += int(trades)
        else:
            reason = 4
        if reason:
            reasons[REASONS[reason]] += 1
            good = 0
            bad += 1
            continue
        if bad:
            outages.add(bad * NANO, whole=True)
        bad = 0
        good += 1
        n["valid_seconds"] += 1
        n["six_mark_seconds"] += int(good >= 6)
        age.add(receipt)
        if oldest is not None:
            bound.add(oldest)
    if bad:
        outages.add(bad * NANO, whole=True)
    return {
        k: n[k]
        for k in (
            "scheduled_seconds",
            "full_seconds",
            "reset_seconds",
            "update_seconds",
            "reset_free_update_seconds",
            "trade_seconds",
            "valid_seconds",
            "six_mark_seconds",
        )
    } | dict(
        causes=dict(reasons),
        outage_ms=outages.report(),
        receipt_age_at_use_ms=age.report(),
        oldest_age_at_use_ms=bound.report(),
    )


def _joint(sources):
    for group in zip(*(s.seconds for s in sources.values()), strict=True):
        reason, book, trade, gap, age, bound = zip(*group, strict=True)
        yield (
            max(reason),
            all(book),
            all(trade),
            any(gap),
            None if None in age else max(age),
            None if None in bound else max(bound),
        )


class _Venue:
    def __init__(self, name):
        self.name = name
        self.messages = Counter()
        self.details = Counter()
        self.causes = Counter()
        self.flow = Counter()
        self.rtt = _Distribution()
        self.times = {"trade": _Timing(), "book": _Timing()}
        self.seconds = []
        self.connected = False
        self.probe = self.quote = None
        self.previous_book = self.previous_levels = None
        self.previous_print = self.trade_id = self.sequence = None
        self.activity = set()

    def reset(self):
        self.activity.add("reset")
        self.probe = self.quote = None

    def settle(self, tick, utc):
        quote = self.quote
        relation = 0
        receipt = oldest = None
        if quote is None:
            relation = 2
        else:
            received, exchange, age, expires = quote
            receipt = tick - received
            if age is not None:
                oldest = receipt + age
            if receipt > NANO or (oldest is not None and oldest > NANO):
                relation = 2
            elif exchange is None or abs(exchange - utc) > 2 * NANO:
                relation = 1
            if tick > expires:
                oldest = None
        reset = "reset" in self.activity
        self.seconds.append(
            (
                3 if reset else relation,
                "book" in self.activity,
                "trade" in self.activity,
                reset,
                receipt,
                oldest,
            )
        )
        self.activity.clear()

    def book(self, e):
        snapshot = e["snapshot"]
        expected = self.name == "bitstamp" or self.previous_book is None
        _need(snapshot is expected, "Missing snapshot or invalid update")
        stamp = e["exchange_ns"]
        if stamp is None:
            _need(self.name == "coinbase" and snapshot, "Missing exchange stamp")
        elif (
            self.previous_book is not None
            and self.previous_book["exchange_ns"] is not None
        ):
            _need(stamp >= self.previous_book["exchange_ns"], "Book time regressed")
        # Compare all twenty numerical price/quantity pairs directly.
        levels = _levels(e)
        prev = self.previous_levels
        earlier = self.previous_book
        count = self.details
        count["snapshots"] += int(snapshot)
        count["crc_verified"] += int(e.get("crc32") is not None)
        if prev is None:
            count["initial"] += 1
        elif prev == levels:
            count["unchanged"] += 1
            count["repeated_snapshot_view"] += int(snapshot)
            if all(
                earlier.get(k) == e.get(k)
                for k in ("exchange_ns", "bids", "asks", "snapshot", "crc32")
            ):
                count["exact_book_payload_repeat"] += 1
        else:
            count["same_timestamp_changed_view"] += int(earlier["exchange_ns"] == stamp)
            changed = prev[0] != levels[0] or prev[10] != levels[10]
            count["top_changed" if changed else "depth_only_changed"] += 1
        self.previous_book, self.previous_levels = e, levels
        age = self.times["book"].receive(e, self.probe)
        if age is not None and not 0 <= age <= NANO:
            self.activity.add("reset")
            self.quote = None
        else:
            expiry = self.probe["mono_ns"] + 65 * NANO if age is not None else 0
            self.quote = (e["mono_ns"], stamp, age, expiry)

    def trade(self, e, seen):
        key = e["trade_id"]
        _need(
            isinstance(key, str) and re.fullmatch("[0-9]{1,24}", key),
            "Invalid trade identity",
        )
        tid = int(key)
        if self.trade_id is not None:
            _need(
                tid > self.trade_id
                and (self.name == "bitstamp" or tid == self.trade_id + 1),
                "Incorrect order of trades",
            )
        seq = e["seq"]
        if self.name == "bitstamp":
            _need(seq is None, "Unexpected sequence")
        else:
            _number(seq)
            _need(
                self.sequence is None or seq > self.sequence,
                "Trade sequence regression",
            )
            _need(self.name != "kraken" or tid == seq, "Kraken sequence mismatch")
        self.trade_id, self.sequence = tid, seq
        _need(e["side"] in ("buy", "sell"), "Invalid trade side")
        _number(e["exchange_ns"])
        _decimal(e["price"])
        qty = _decimal(e["qty"])
        self.times["trade"].receive(e, self.probe)
        self.flow[e["side"]] += qty
        self.details["sequence_present"] += int(seq is not None)
        fields = (e["exchange_ns"], e["side"], e["price"], e["qty"])
        self.details["repeated_trade_print"] += int(fields == self.previous_print)
        self.previous_print = fields
        # Store only opaque digests in a disposable mapping. Keep first
        # identity for the complete tape, including earlier connections.
        left = hashlib.blake2s(f"{self.name}.{tid}".encode()).digest()
        right = hashlib.blake2s(repr((*fields, seq)).encode()).digest()
        prev = seen.execute("SELECT v FROM events WHERE k=?", (left,)).fetchone()
        if prev is None:
            seen.execute("INSERT INTO events VALUES (?,?)", (left, right))
            self.details["first_seen"] += 1
            self.flow["first_seen"] += qty
        else:
            self.details[
                "repeated_identity" if right == prev[0] else "identity_conflict"
            ] += 1

    def accept(self, e, seen, jump):
        kind = e["kind"]
        stamp = e["exchange_ns"]
        _need(e.get("pair", "BTC/USD") == "BTC/USD", "Unexpected market")
        _need(kind == "trade" or e["seq"] is None, "Unexpected message sequence")
        if stamp is not None:
            _number(stamp)
            _need(kind not in CONTROL, "Unexpected control time")
        if kind == "end":
            _need(e["reason"] == "duration", "Interrupted capture")
            totals = {k: _number(n) for k, n in e["counts"].items()}
            for meta in ("heartbeats", "clock_failures"):
                self.details[meta] = totals.pop(meta, 0)
            _need(
                totals.keys() <= {"connected", "book", "gap", "trade", "clock"},
                "Unknown count",
            )
            _need(Counter(totals) == self.messages, "Wrong completion counts")
            return
        self.messages[kind] += 1
        if kind in ("connected", "gap"):
            if kind == "gap" or self.connected:
                self.reset()
            self.connected = kind == "connected"
            if self.connected:
                _need(
                    e["pair"] == "BTC/USD"
                    and _number(e["session"]) == self.messages[kind],
                    "Bad session",
                )
            else:
                self.causes[_gap_category(e["reason"])] += 1
            self.previous_levels = self.previous_book = None
            self.sequence = self.trade_id = self.previous_print = None
            return
        if kind == "clock":
            _number(stamp)
            _need(
                (e["source"], _number(e["resolution_ns"])) == PROBES.get(self.name),
                "Invalid probe",
            )
            rtt = _number(e["rtt_ns"])
            self.rtt.add(rtt)
            if rtt <= 500 * MS and e["mono_ns"] - rtt >= jump:
                self.probe = e
                self.details["usable_probes"] += 1
            return
        _need(
            self.connected and kind in self.times, "Unexpected or disconnected message"
        )
        self.activity.add(kind)
        if kind == "book":
            self.book(e)
        else:
            self.trade(e, seen)

    def report(self, elapsed):
        n = self.messages
        d = self.details
        c = _coverage(self.seconds)
        book = self.times["book"].report()
        for k in (
            "initial",
            "top_changed",
            "depth_only_changed",
            "unchanged",
            "snapshots",
            "repeated_snapshot_view",
            "exact_book_payload_repeat",
            "same_timestamp_changed_view",
            "crc_verified",
        ):
            book[k] = d[k]
        book["identity_conflict"] = None
        trade = self.times["trade"].report()
        for k in (
            "first_seen",
            "repeated_identity",
            "identity_conflict",
            "repeated_trade_print",
            "sequence_present",
        ):
            trade[k] = d[k]
        trade["btc"] = {k: float(self.flow[k]) for k in ("buy", "sell", "first_seen")}
        bounded = book["oldest_age_ms"]["n"]
        return dict(
            book=book,
            trade=trade,
            coverage=c,
            clock=dict(
                source=PROBES.get(self.name, (None,))[0],
                probes=n["clock"],
                usable_probes=d["usable_probes"],
                rtt_ms=self.rtt.report(),
                clock_failures=d["clock_failures"] if self.name == "coinbase" else None,
            ),
            transport=dict(
                connections=n["connected"],
                reconnects=max(0, n["connected"] - 1),
                recorder_gaps=n["gap"],
                gap_categories=dict(self.causes),
                gaps_per_hour=n["gap"] * 3600 / elapsed if elapsed else None,
                heartbeats=d["heartbeats"],
                lost_messages=None,
                consecutive_trade_ids_required=self.name != "bitstamp",
                book_checksum_required=self.name == "kraken",
                contiguous_book_sequence=False,
            ),
            scores=dict(
                coverage=_score(c["valid_seconds"], c["scheduled_seconds"]),
                continuity=_score(c["reset_free_update_seconds"], c["update_seconds"]),
                reset_incidence=_score(c["reset_seconds"], c["full_seconds"]),
                timestamped_books=_score(n["book"] - book["missing_stamp"], n["book"]),
                changed_view=_score(
                    d["top_changed"] + d["depth_only_changed"], n["book"] - d["initial"]
                ),
                first_seen_trade=_score(d["first_seen"], n["trade"]),
                quote_age_bounded=_score(bounded, n["book"]),
                within_one_second_bound=_score(
                    bounded - book["bound_exceeds_one_second"], bounded
                ),
            ),
        )


def _scan(stream, seen, limit):
    venues = {v: _Venue(v) for v in VENUES}
    start = previous = None
    previous_wall = None
    jumps = last_jump = settled = 0
    closed = set()
    for ordinal, line in enumerate(stream, 1):
        e = _read(line)
        _need(_number(e["ordinal"]) == ordinal, "Nonconsecutive file ordinal")
        receipt = _number(e["mono_ns"])
        wall = _number(e["utc_ns"])
        name, kind = e["venue"], e["kind"]
        _need(
            name in venues and name not in closed and (not closed or kind == "end"),
            "Message after shutdown or wrong venue",
        )
        if previous is None:
            start = receipt
            first = wall
            next_tick = ((start + NANO - 1) // NANO) * NANO
        else:
            _need(receipt >= previous, "Monotonic receipt regressed")
            _need(receipt - start <= MAX_SPAN, "Tape exceeds two-day safety limit")
            # Exhaust whole seconds strictly before the new input, using the
            # prior clock offset. Every tied receipt at a boundary is included.
            while next_tick < receipt and (limit is None or settled < limit):
                for state in venues.values():
                    state.settle(next_tick, previous_wall + (next_tick - previous))
                next_tick += NANO
                settled += 1
            if abs((wall - previous_wall) - (receipt - previous)) > 50 * MS + _drift(
                receipt - previous
            ):
                jumps += 1
                last_jump = receipt
                for state in venues.values():
                    state.reset()
        previous, previous_wall = receipt, wall
        if kind == "end":
            closed.add(name)
        venues[name].accept(e, seen, last_jump)
    _need(closed == set(VENUES), "Missing completion markers")
    if next_tick == previous and (limit is None or settled < limit):
        for state in venues.values():
            state.settle(previous, previous_wall)
    elapsed = (previous - start) / NANO
    joint = _coverage(_joint(venues))
    return dict(
        schema=1,
        pair="BTC/USD",
        records=ordinal,
        first_receipt_utc_ns=first,
        last_receipt_utc_ns=previous_wall,
        elapsed_seconds=elapsed,
        clock_jumps=jumps,
        scheduled_seconds=joint["scheduled_seconds"],
        limit=limit,
        coverage=joint,
        replay_integrity="passed",
        venues={v: state.report(elapsed) for v, state in venues.items()},
    )


def _stat(s):
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def recount(path, *, limit=None):
    """Reconstruct schema 1 aggregates for a single bounded recorder session."""
    _need(limit is None or (type(limit) is int and limit > 0), "Invalid calendar limit")
    path = Path(path)
    try:
        with (
            path.open("rb") as tape,
            closing(sqlite3.connect("")) as db,
            localcontext() as decimals,
        ):
            before = _stat(os.fstat(tape.fileno()))
            digest = hashlib.file_digest(tape, "sha256").hexdigest()
            tape.seek(0)
            decimals.prec = 192
            db.execute("CREATE TABLE events(k BLOB PRIMARY KEY, v BLOB) WITHOUT ROWID")
            with gzip.GzipFile(fileobj=tape, mode="rb") as stream:
                summary = _scan(stream, db, limit)
            _need(
                before == _stat(os.fstat(tape.fileno())) == _stat(path.stat()),
                "Tape changed",
            )
        return {**summary, "sha256": digest, "bytes": before[2]}
    except (
        AttributeError,
        UnicodeError,
        IndexError,
        KeyError,
        TypeError,
        EOFError,
        zlib.error,
        gzip.BadGzipFile,
        RecursionError,
    ) as exc:
        raise ValueError("Malformed or incomplete recording") from exc


def _compare(actual, expected, field="quality"):
    if type(actual) is not type(expected):
        raise ValueError(f"Type mismatch at {field}")
    if isinstance(actual, dict):
        _need(actual.keys() == expected.keys(), f"Key mismatch at {field}")
        return sum(_compare(v, expected[k], f"{field}.{k}") for k, v in actual.items())
    _need(
        actual == expected and (type(actual) is not float or math.isfinite(actual)),
        f"Value mismatch at {field}",
    )
    return 1


def verify(tape, report, *, limit=None):
    """Fail on the first mismatch. Return a compact, non-observational receipt."""
    reference = _read(Path(report).read_bytes())
    _need(
        reference.get("limit") == limit and "limit" in reference,
        "Explicit limit differs from report",
    )
    summary = recount(tape, limit=limit)
    checked = _compare(summary, reference)
    return dict(
        status="matched",
        sha256=summary["sha256"],
        records=summary["records"],
        checked_leaves=checked,
        scheduled_seconds=summary["scheduled_seconds"],
        valid_seconds=summary["coverage"]["valid_seconds"],
        six_mark_seconds=summary["coverage"]["six_mark_seconds"],
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("tape", type=Path)
    cli.add_argument("report", type=Path)
    cli.add_argument(
        "--limit", type=int, help="Same calendar limit as the archived quality audit"
    )
    args = cli.parse_args()
    try:
        print(
            json.dumps(
                verify(args.tape, args.report, limit=args.limit),
                sort_keys=True,
                allow_nan=False,
            )
        )
    except (OSError, ValueError, sqlite3.Error) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
