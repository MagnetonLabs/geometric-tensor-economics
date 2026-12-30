"""Information audit of a complete BTC/USD tape. No forecasting or imputation."""

import argparse
import hashlib
import json
import sqlite3
from collections import Counter
from contextlib import closing
from decimal import Decimal, localcontext
from pathlib import Path

from . import replay
from .replay import MAX_AGE_NS, SECOND, VENUES

MS = 1_000_000


def _ratio(n, d):
    return {"n": n, "denominator": d, "fraction": n / d if d else None}


class _Times:
    """Integer nanoseconds. Bounded histogram, exact counts, sums and extrema."""

    def __init__(self, *, exact=False):
        self.exact = exact
        self.hist = Counter()
        self.n = self.total = 0
        self.low = self.high = None

    def add(self, x):
        # Keep 10 significant binary digits, including the leading bit.
        # At most 2 * 512 bins per power of two, regardless of message count.
        shift = 0 if self.exact else max(abs(x).bit_length() - 10, 0)
        key = (abs(x) >> shift) << shift
        self.hist[-key if x < 0 else key] += 1
        self.n += 1
        self.total += x
        if self.low is None or x < self.low:
            self.low = x
        if self.high is None or x > self.high:
            self.high = x

    def report(self):
        result = {
            "n": self.n,
            "mean": None,
            "min": None,
            "max": None,
            "p50": None,
            "p95": None,
            "p99": None,
        }
        if self.n:
            result.update(
                mean=self.total / self.n / MS, min=self.low / MS, max=self.high / MS
            )
            cumulative = 0
            for value, n in sorted(self.hist.items()):
                cumulative += n
                for pct in (50, 95, 99):
                    k = f"p{pct}"
                    if result[k] is None and cumulative * 100 >= pct * self.n:
                        result[k] = min(self.high, max(self.low, value)) / MS
        return result


class _Arrivals:
    def __init__(self):
        self.counts = Counter()
        self.previous = self.previous_source = None
        self.interarrival, self.apparent = _Times(), _Times()
        self.youngest, self.oldest, self.width = _Times(), _Times(), _Times()

    def observe(self, e, probe):
        now, ts = e["mono_ns"], e["exchange_ns"]
        self.counts["events"] += 1
        if self.previous is not None:
            self.interarrival.add(now - self.previous)
            self.counts["same_receipt"] += int(now == self.previous)
        self.previous = now
        if ts is None:
            self.counts["missing_stamp"] += 1
            return
        if self.previous_source is not None:
            self.counts["source_time_regressions"] += int(ts < self.previous_source)
        self.previous_source = ts
        lag = e["utc_ns"] - ts
        self.apparent.add(lag)
        self.counts["negative_apparent_age"] += int(lag < 0)
        self.counts["over_one_second_apparent"] += int(lag > SECOND)
        # Timestamp policy matches replay. A trade has no batch allowance.
        record = e if e["kind"] == "book" else e | {"snapshot": True}
        lo, hi = replay._origins(record, probe)
        if lo is None:
            self.counts["no_probe"] += 1
        elif lo < 0 or lo > hi:
            self.counts["impossible_interval"] += 1
        else:
            self.oldest.add(now - lo)
            self.youngest.add(now - hi)
            self.width.add(hi - lo)
            self.counts["bound_exceeds_one_second"] += int(now - lo > MAX_AGE_NS)

    def report(self):
        return {
            k: self.counts[k]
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
        } | dict(
            interarrival_ms=self.interarrival.report(),
            apparent_age_ms=self.apparent.report(),
            youngest_age_ms=self.youngest.report(),
            oldest_age_ms=self.oldest.report(),
            clock_width_ms=self.width.report(),
        )


def _levels_equal(a, b):
    # The normalized recorder preserves decimal precision for Kraken CRCs.
    # Trailing zeros alone do not constitute a change in displayed quantity.
    return a == b or all(
        Decimal(p) == Decimal(q) and Decimal(x) == Decimal(y)
        for (p, x), (q, y) in zip(a, b, strict=True)
    )


def _change(previous, e):
    if previous is None:
        return "initial"
    if previous["bids"] == e["bids"] and previous["asks"] == e["asks"]:
        return "unchanged"
    for k in ("bids", "asks"):
        a, b = previous[k][0], e[k][0]
        if a != b and (
            Decimal(a[0]) != Decimal(b[0]) or Decimal(a[1]) != Decimal(b[1])
        ):
            return "top_changed"
    if all(_levels_equal(previous[k], e[k]) for k in ("bids", "asks")):
        return "unchanged"
    return "depth_only_changed"


def _issue(reason):
    # Never copy arbitrary remote error text to a public aggregate.
    if not isinstance(reason, str):
        raise ValueError("invalid gap reason")
    for group, needles in (
        ("checksum", ("checksum",)),
        ("sequence", ("trade_id", "missing_match", "sequence")),
        ("subscription", ("subscription",)),
        ("timeout", ("timeout",)),
        ("clock", ("timestamp", "time_regression", "pong")),
        ("book", ("book", "depth", "snapshot", "level")),
        ("transport", ("connection", "socket", "reconnect", "oserror")),
    ):
        if any(word in reason.lower() for word in needles):
            return group
    return "other"


def _trade_status(db, e):
    # Across reconnects, retain only hashes in a private, disposable SQLite
    # index. No growing in-process set of trade IDs or payloads.
    key = hashlib.sha256(f"{e['venue']}/{int(e['trade_id'])}".encode()).digest()
    payload = (e["exchange_ns"], e["seq"], e["side"], e["price"], e["qty"])
    fingerprint = hashlib.sha256(json.dumps(payload).encode()).digest()
    added = db.execute("INSERT OR IGNORE INTO seen VALUES(?,?)", (key, fingerprint))
    if added.rowcount == 1:
        return "first_seen"
    original = db.execute("SELECT digest FROM seen WHERE id=?", (key,)).fetchone()[0]
    return "repeated_identity" if original == fingerprint else "identity_conflict"


class _Source:
    def __init__(self, name):
        self.name = name
        self.book, self.trade = _Arrivals(), _Arrivals()
        self.probe = self.last_book = self.last_print = None
        self.connected = False
        self.counts, self.causes, self.quantity = Counter(), Counter(), Counter()
        self.rtt = _Times()
        self.coverage = _Coverage()

    def receive(self, db, e, last_jump):
        kind, n = e["kind"], self.counts
        n[kind] += 1
        if kind in ("connected", "gap"):
            if kind == "gap":
                self.causes[_issue(e["reason"])] += 1
            if kind == "gap" or self.connected:
                self.probe = None
            self.connected = kind == "connected"
            self.last_book = self.last_print = None
        elif kind == "clock":
            self.rtt.add(e["rtt_ns"])
            if (
                e["rtt_ns"] <= replay.MAX_RTT_NS
                and e["mono_ns"] - e["rtt_ns"] >= last_jump
            ):
                self.probe = e
                n["usable_probes"] += 1
        elif kind == "book":
            self.book.observe(e, self.probe)
            change = _change(self.last_book, e)
            n[change] += 1
            n["snapshots"] += int(e["snapshot"])
            n["crc_verified"] += int(e.get("crc32") is not None)
            n["repeated_snapshot_view"] += int(change == "unchanged" and e["snapshot"])
            prev = self.last_book
            if prev is not None and prev["exchange_ns"] == e["exchange_ns"]:
                if change != "unchanged":
                    n["same_timestamp_changed_view"] += 1
                elif all(
                    e.get(k) == prev.get(k)
                    for k in ("bids", "asks", "crc32", "snapshot")
                ):
                    n["exact_book_payload_repeat"] += 1
            self.last_book = e
        elif kind == "trade":
            self.trade.observe(e, self.probe)
            status = _trade_status(db, e)
            n[status] += 1
            self.quantity[e["side"]] += Decimal(e["qty"])
            if status == "first_seen":
                self.quantity["first_seen"] += Decimal(e["qty"])
            payload = (e["exchange_ns"], e["side"], e["price"], e["qty"])
            n["repeated_trade_print"] += int(payload == self.last_print)
            n["sequence_present"] += int(e["seq"] is not None)
            self.last_print = payload
        elif kind == "end":
            for k in ("heartbeats", "clock_failures"):
                n[k] = replay._uint(e["counts"].get(k, 0))

    def report(self, elapsed):
        n = self.counts
        states = n["book"] - n["initial"]
        changed = n["top_changed"] + n["depth_only_changed"]
        book = self.book.report() | {
            k: n[k]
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
            )
        }
        book["identity_conflict"] = None
        trade = self.trade.report() | {
            k: n[k]
            for k in (
                "first_seen",
                "repeated_identity",
                "identity_conflict",
                "repeated_trade_print",
                "sequence_present",
            )
        }
        trade["btc"] = {
            k: float(self.quantity[k]) for k in ("buy", "sell", "first_seen")
        }
        coverage = self.coverage.report()
        clock = replay.CLOCKS.get(self.name)
        return dict(
            book=book,
            trade=trade,
            coverage=coverage,
            clock=dict(
                source=clock[0] if clock else None,
                probes=n["clock"],
                usable_probes=n["usable_probes"],
                clock_failures=n["clock_failures"] if self.name == "coinbase" else None,
                rtt_ms=self.rtt.report(),
            ),
            transport=dict(
                connections=n["connected"],
                reconnects=max(0, n["connected"] - 1),
                recorder_gaps=n["gap"],
                gaps_per_hour=n["gap"] * 3600 / elapsed if elapsed else None,
                gap_categories=dict(self.causes),
                heartbeats=n["heartbeats"],
                lost_messages=None,
                consecutive_trade_ids_required=self.name != "bitstamp",
                book_checksum_required=self.name == "kraken",
                contiguous_book_sequence=False,
            ),
            scores=dict(
                coverage=_ratio(
                    coverage["valid_seconds"], coverage["scheduled_seconds"]
                ),
                continuity=_ratio(
                    coverage["reset_free_update_seconds"], coverage["update_seconds"]
                ),
                reset_incidence=_ratio(
                    coverage["reset_seconds"], coverage["full_seconds"]
                ),
                timestamped_books=_ratio(n["book"] - book["missing_stamp"], n["book"]),
                changed_view=_ratio(changed, states),
                first_seen_trade=_ratio(n["first_seen"], n["trade"]),
                quote_age_bounded=_ratio(self.book.oldest.n, n["book"]),
                within_one_second_bound=_ratio(
                    self.book.oldest.n - book["bound_exceeds_one_second"],
                    self.book.oldest.n,
                ),
            ),
        )


class _Coverage:
    def __init__(self):
        self.n = Counter()
        self.reasons = Counter()
        self.outages = _Times(exact=True)
        self.streak = self.outage = 0
        self.use_age, self.use_bound = _Times(), _Times()

    def tick(self, status, *, updates, trades, reset, bound=None, age=None):
        n = self.n
        n["scheduled_seconds"] += 1
        if status != "partial_initial_interval":
            n["full_seconds"] += 1
            n["reset_seconds"] += int(reset)
            n["update_seconds"] += int(updates)
            n["reset_free_update_seconds"] += int(updates and not reset)
            n["trade_seconds"] += int(trades)
        if status == "ok":
            n["valid_seconds"] += 1
            self.streak += 1
            if self.outage:
                self.outages.add(self.outage * SECOND)
                self.outage = 0
            if age is not None:
                self.use_age.add(age)
            if bound is not None:
                self.use_bound.add(bound)
            n["six_mark_seconds"] += int(self.streak >= 6)
        else:
            self.reasons[status] += 1
            self.streak = 0
            self.outage += 1

    def report(self):
        if self.outage:
            self.outages.add(self.outage * SECOND)
            self.outage = 0
        return {
            k: self.n[k]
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
            causes=dict(self.reasons),
            outage_ms=self.outages.report(),
            receipt_age_at_use_ms=self.use_age.report(),
            oldest_age_at_use_ms=self.use_bound.report(),
        )


def _calendar(source, venues, limit):
    # The observer is allowed to see replay's one-event lookahead for session
    # totals. Coverage uses frame state only, never that observer's latest quote.
    joint = _Coverage()
    size = 0
    status_order = (
        "partial_initial_interval",
        "integrity_gap",
        "missing_or_stale",
        "exchange_stamp",
        "ok",
    )
    activity = {v: Counter() for v in VENUES}
    for frame in replay._frames(source):
        if limit is not None and joint.n["scheduled_seconds"] >= limit:
            continue  # Always exhaust the gzip stream and validate every end marker.
        size += 1
        for v in VENUES:
            activity[v].update(frame.activity[v])
        now = frame.mono_ns
        if now % SECOND:
            continue
        reasons = []
        ages = []
        bounds = []
        for v, venue in venues.items():
            a = activity[v]
            b = frame.books.get(v)
            age = now - b["mono_ns"] if b else None
            bound = now - b["min_origin_ns"] if b and b["clock_ok"] else None
            if not joint.n["scheduled_seconds"] or size != 4:
                reason = "partial_initial_interval"
            elif a["gaps"]:
                reason = "integrity_gap"
            elif b is None or not 0 <= age <= SECOND:
                reason = "missing_or_stale"
            elif (
                b["exchange_ns"] is None
                or abs(b["exchange_ns"] - frame.utc_ns) > 2 * SECOND
            ):
                reason = "exchange_stamp"
            else:
                reason = "ok"
            reasons.append(reason)
            if age is not None:
                ages.append(age)
            if bound is not None:
                bounds.append(bound)
            venue.coverage.tick(
                reason,
                updates=a["updates"] > 0,
                trades=a["trades"] > 0,
                reset=a["gaps"] > 0,
                age=age,
                bound=bound,
            )
        joint.tick(
            min(reasons, key=status_order.index),
            updates=all(a["updates"] for a in activity.values()),
            trades=all(a["trades"] for a in activity.values()),
            reset=any(a["gaps"] for a in activity.values()),
            age=max(ages, default=None),
            bound=max(bounds) if len(bounds) == 3 else None,
        )
        size = 0
        activity = {v: Counter() for v in VENUES}
    return joint.report()


def _observe(path, venues, totals, db):
    last, offset, jump = None, 0, 0
    for e in replay.events(path):
        now = e["mono_ns"]
        current = e["utc_ns"] - now
        if last is not None:
            if abs(current - offset) > 50 * MS + replay._drift(now - last):
                jump = now
                totals["clock_jumps"] += 1
                for venue in venues.values():
                    venue.probe = None
        else:
            totals["first_receipt_utc_ns"] = e["utc_ns"]
            totals["start"] = now
        last, offset = now, current
        totals["last_receipt_utc_ns"] = e["utc_ns"]
        totals["records"] += 1
        venues[e["venue"]].receive(db, e, jump)
        yield e
    totals["elapsed_seconds"] = (last - totals.pop("start")) / SECOND


def _identity(path):
    st = path.stat()
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def audit(path: str | Path, *, limit: int | None = None) -> dict:
    """Audit a complete tape. Optional limit caps the scheduled grid only."""
    if limit is not None and (type(limit) is not int or limit < 1):
        raise ValueError("limit must be a positive integer number of seconds")
    path = Path(path)
    identity = _identity(path)
    with path.open("rb") as tape:
        digest = hashlib.file_digest(tape, "sha256").hexdigest()
    venues = {v: _Source(v) for v in VENUES}
    totals = {"records": 0, "clock_jumps": 0}
    # SQLite's empty filename is a connection-private temporary database.
    with closing(sqlite3.connect("")) as db, localcontext() as context:
        context.prec = 192
        db.execute("PRAGMA cache_size=-8192")
        db.execute("CREATE TABLE seen(id BLOB PRIMARY KEY,digest BLOB) WITHOUT ROWID")
        coverage = _calendar(_observe(path, venues, totals, db), venues, limit)
    if _identity(path) != identity:
        raise ValueError("Recording changed during audit")
    return dict(
        schema=1,
        pair="BTC/USD",
        sha256=digest,
        bytes=identity[2],
        replay_integrity="passed",
        **totals,
        scheduled_seconds=coverage["scheduled_seconds"],
        limit=limit,
        coverage=coverage,
        venues={v: s.report(totals["elapsed_seconds"]) for v, s in venues.items()},
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("path", type=Path)
    cli.add_argument("--limit", type=int)
    args = cli.parse_args()
    print(
        json.dumps(
            audit(args.path, limit=args.limit),
            indent=2,
            sort_keys=True,
            allow_nan=False,
        )
    )
