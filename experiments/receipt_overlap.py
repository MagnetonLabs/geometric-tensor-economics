"""Independent, read-only overlap sample. See docs/receipt-overlap.md."""

import argparse
import asyncio
import gzip
import hashlib
import json
import os
import re
import time
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import httpx
import numpy as np
import pandas as pd
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

NS = 1_000_000_000
PAIR = "BTC-USD"
REST = "https://api.exchange.coinbase.com/products/BTC-USD/trades"
WS = "wss://ws-feed.exchange.coinbase.com"
SECONDS, PERIOD, LIMIT, TRIM = 180, 3, 500, 15
SLOTS = SECONDS // PERIOD
OUTPUT = Path("benchmarks/overlap/report.json")
PROTOCOL = Path("docs/receipt-overlap.md")
PLAN = dict(
    pair=PAIR, rest=REST, ws=WS, seconds=SECONDS, period=PERIOD, limit=LIMIT, trim=TRIM
)


def _path(label):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", label):
        raise ValueError("Invalid recording label")
    return Path("data/raw/overlap") / (label + ".jsonl.gz")


def _time():
    return time.monotonic_ns(), time.time_ns()


async def _socket(start, send):
    sub = dict(type="subscribe", product_ids=[PAIR], channels=["matches", "heartbeat"])
    deadline = start + SECONDS * NS
    try:
        async with connect(
            WS, open_timeout=8, close_timeout=2, max_size=1_048_576, max_queue=32
        ) as ws:
            await ws.send(json.dumps(sub))
            while (remaining := deadline - time.monotonic_ns()) > 0:
                try:
                    data = await asyncio.wait_for(ws.recv(decode=False), remaining / NS)
                except TimeoutError:
                    break
                at = _time()
                if at[0] < deadline:
                    send("ws", at, data=data.decode("utf8"))
    except (TimeoutError, WebSocketException, OSError, UnicodeDecodeError) as exc:
        send("disconnect", _time(), error=type(exc).__name__)


async def _poll(start, client, send):
    limited = False
    for slot in range(SLOTS):
        planned = start + slot * PERIOD * NS
        while (delay := planned - time.monotonic_ns()) > 0:
            await asyncio.sleep(delay / NS)
        sent = time.monotonic_ns()
        if limited or sent > planned + NS // 2:
            send(
                "skip", _time(), slot=slot, error="rate_limited" if limited else "late"
            )
            continue
        try:
            async with asyncio.timeout(2.5):
                res = await client.get(REST, params={"limit": LIMIT})
            at = _time()
            if res.status_code != 200:
                limited = res.status_code == 429
                send(
                    "failure",
                    at,
                    slot=slot,
                    sent_ns=sent,
                    error=f"http_{res.status_code}",
                )
            elif at[0] >= start + SECONDS * NS or at[0] - sent > 5 * NS // 2:
                send("failure", at, slot=slot, sent_ns=sent, error="LatePage")
            else:
                send(
                    "rest", at, slot=slot, sent_ns=sent, data=res.content.decode("utf8")
                )
        except (httpx.HTTPError, TimeoutError, UnicodeDecodeError) as exc:
            send("failure", _time(), slot=slot, sent_ns=sent, error=type(exc).__name__)


def _protocol_hash():
    section = PROTOCOL.read_bytes().split(b"\n## Replay\n")[0]
    return hashlib.sha256(section).hexdigest()


async def capture(path):
    """One producer event loop, no replacement requests and no tape reuse."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with (
        open(path, "xb", opener=lambda p, f: os.open(p, f, 0o600)) as raw,
        gzip.GzipFile(fileobj=raw, mode="wb", compresslevel=1) as tape,
    ):
        ordinal = 0

        def send(kind, at, **payload):
            nonlocal ordinal
            ordinal += 1
            item = dict(
                ordinal=ordinal, kind=kind, mono_ns=at[0], utc_ns=at[1], **payload
            )
            tape.write(
                (
                    json.dumps(item, allow_nan=False, separators=(",", ":")) + "\n"
                ).encode()
            )

        async with httpx.AsyncClient(timeout=2.5, follow_redirects=False) as client:
            at = _time()
            start = at[0]
            send("start", at, plan=PLAN, protocol_sha256=_protocol_hash())
            async with asyncio.TaskGroup() as jobs:
                jobs.create_task(_socket(start, send))
                jobs.create_task(_poll(start, client, send))
            while (remaining := start + SECONDS * NS - time.monotonic_ns()) > 0:
                await asyncio.sleep(remaining / NS)
            send("end", _time())
    print("Completed bounded capture")


def _uint(value):
    if type(value) is not int or not 0 <= value < 10**22:
        raise ValueError("Invalid integer")
    return value


def _id(n):
    if _uint(n) == 0:
        raise ValueError("Invalid trade ID")
    return n


def _quantity(s):
    if (
        not isinstance(s, str)
        or not re.fullmatch(r"[0-9]{1,24}(?:\.[0-9]{1,24})?", s)
        or Decimal(s) <= 0
    ):
        raise ValueError("Malformed decimal trade amount")
    return Decimal(s)


def _timestamp(s):
    if not isinstance(s, str) or not re.fullmatch(
        r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?Z", s
    ):
        raise ValueError("Expected UTC trade or heartbeat time")
    return _uint(pd.Timestamp(s).value)


@dataclass(frozen=True)
class Trade:
    price: Decimal
    size: Decimal
    maker_side: str
    ts: int


class PathData:
    def __init__(self):
        self.first = {}
        self.repeats = Counter()
        self.conflicts = Counter()
        self.digits = Counter()
        self.receipts = 0
        self.top = 0
        self.early = 0
        self.late = 0

    def add(self, row, mono, wall):
        number = _id(row["trade_id"])
        if row.get("product_id", PAIR) != PAIR or row["side"] not in ("buy", "sell"):
            raise ValueError("Unexpected instrument or maker side")
        trade = Trade(
            _quantity(row["price"]),
            _quantity(row["size"]),
            row["side"],
            _timestamp(row["time"]),
        )
        self.receipts += 1
        self.top = max(number, self.top)
        if mono <= TRIM * NS:
            self.early = self.top
        if mono <= (SECONDS - TRIM) * NS:
            self.late = self.top
        if number in self.first:
            collection = (
                self.repeats if trade == self.first[number][0] else self.conflicts
            )
            collection[number] += 1
        else:
            self.first[number] = (trade, mono, wall)
            self.digits[str(len(row["time"][:-1].partition(".")[2]))] += 1
        return number

    def summary(self, interior):
        ids = interior.intersection(self.first)
        valid = ids.difference(self.conflicts)
        ages = [self.first[k][2] - self.first[k][0].ts for k in sorted(valid)]
        return dict(
            all_deliveries=self.receipts,
            all_distinct_ids=len(self.first),
            all_repeats_of_first=sum(self.repeats.values()),
            all_conflicting_deliveries=sum(self.conflicts.values()),
            all_first_timestamp_digits=dict(self.digits),
            edge_ids_removed=len(self.first) - len(ids),
            interior_ids=len(ids),
            interior_conflicting_ids=len(ids.intersection(self.conflicts)),
            interior_repeats_of_first=sum(self.repeats[k] for k in ids),
            interior_conflicting_deliveries=sum(self.conflicts[k] for k in ids),
            first_apparent_age_ms=_summary(ages),
            first_negative=sum(x < 0 for x in ages),
            first_fresh=sum(0 <= x <= NS for x in ages),
            first_over_second=sum(x > NS for x in ages),
            first_maker_buy=sum(self.first[k][0].maker_side == "buy" for k in valid),
            first_maker_sell=sum(self.first[k][0].maker_side == "sell" for k in valid),
        )


def _summary(sample_ns):
    fields = ("min", "p05", "median", "p95", "max")
    values = (
        np.quantile(np.array(sample_ns) / 1e6, [0, 0.05, 0.5, 0.95, 1])
        if sample_ns
        else [None] * 5
    )
    return dict(
        n=len(sample_ns),
        **{
            k: float(v) if v is not None else None
            for k, v in zip(fields, values, strict=True)
        },
    )


def _comparison(ws, rest, pages):
    low = max(ws.early, rest.early)
    high = min(ws.late, rest.late)
    if not all((ws.early, rest.early, ws.late, rest.late)) or high <= low:
        raise ValueError("Missing or disjoint interior watermarks")
    union = {k for k in ws.first.keys() | rest.first.keys() if low < k < high}
    if not union:
        raise ValueError("No interior observations")
    common = union & ws.first.keys() & rest.first.keys()
    ws_only = union - rest.first.keys()
    rest_only = union - ws.first.keys()
    conflict = common & (ws.conflicts.keys() | rest.conflicts.keys())
    compared = common - conflict
    misses = Counter()
    for k in ws_only:
        if any(lo < k < hi for lo, hi, _ in pages):
            misses["inside_page_range"] += 1
        elif any(
            prev[1] < k < nxt[0] and nxt[2] == LIMIT
            for prev, nxt in zip(pages, pages[1:])
        ):
            misses["possible_page_truncation"] += 1
        else:
            misses["unresolved"] += 1
    count = Counter()
    delays = []
    offsets = []
    for k in sorted(compared):
        a, ta, _ = ws.first[k]
        b, tb, _ = rest.first[k]
        count["price_mismatch"] += a.price != b.price
        count["size_mismatch"] += a.size != b.size
        count["maker_side_mismatch"] += a.maker_side != b.maker_side
        content = (a.price, a.size, a.maker_side) == (b.price, b.size, b.maker_side)
        count["same_price_size_side"] += content
        count["exact_match"] += a == b
        if a.ts == b.ts:
            count["exact_source_time"] += 1
        elif a.ts // 1_000_000 == b.ts // 1_000_000:
            count["different_time_same_ms"] += 1
        elif abs(a.ts - b.ts) < 1_000_000:
            count["different_ms_under_1ms"] += 1
        else:
            count["time_gap_at_least_1ms"] += 1
        offsets.append(b.ts - a.ts)
        if content and abs(a.ts - b.ts) < 1_000_000:
            delays.append(tb - ta)
    return dict(
        websocket=ws.summary(union),
        rest=rest.summary(union),
        overlap=dict(
            union=len(union),
            both=len(common),
            both_fraction=len(common) / len(union),
            excluded_conflicting_pairs=len(conflict),
            compared=len(compared),
            rest_only=len(rest_only),
            websocket_only=len(ws_only),
            ws_only_inside_page_range=misses["inside_page_range"],
            ws_only_possible_page_truncation=misses["possible_page_truncation"],
            ws_only_unresolved=misses["unresolved"],
            integers_absent_on_both=high - low - 1 - len(union),
        ),
        fields={
            k: count[k]
            for k in (
                "price_mismatch",
                "size_mismatch",
                "maker_side_mismatch",
                "same_price_size_side",
                "exact_match",
                "exact_source_time",
                "different_time_same_ms",
                "different_ms_under_1ms",
                "time_gap_at_least_1ms",
            )
        },
        rest_minus_ws_source_ms=_summary(offsets),
        rest_source_one_microsecond_later=offsets.count(1_000),
        rest_minus_ws_first_receipt_ms=_summary(delays),
        first_path=dict(
            websocket=sum(d > 0 for d in delays),
            rest=sum(d < 0 for d in delays),
            tied=delays.count(0),
        ),
    )


def _analyze(events):
    ws, rest = PathData(), PathData()
    pages, heartbeats, rtts, skews = [], [], [], []
    start, previous, end = None, None, None
    counts = Counter()
    failures = Counter()
    next_slot = 0
    previous_sequence = 0
    max_seen = 0
    last_page = None
    for i, event in enumerate(events, 1):
        if _uint(event["ordinal"]) != i or end is not None:
            raise ValueError("Corrupt envelope sequence")
        now, wall = _uint(event["mono_ns"]), _uint(event["utc_ns"])
        if previous is not None and now < previous:
            raise ValueError("Local receipt clock reversed")
        previous = now
        kind = event["kind"]
        if start is None:
            if (
                kind != "start"
                or event["plan"] != PLAN
                or event["protocol_sha256"] != _protocol_hash()
            ):
                raise ValueError("Unexpected acquisition plan")
            start = now
            epoch = wall
            skews.append(0)
            continue
        elapsed = now - start
        skews.append(wall - epoch - elapsed)
        if kind == "end":
            end = elapsed
            continue
        if kind == "disconnect":
            counts["socket_disconnects"] += 1
            continue
        if kind == "ws":
            if elapsed >= SECONDS * NS:
                raise ValueError("WebSocket capture beyond deadline")
            message = json.loads(event["data"])
            msg = message["type"]
            if msg == "error":
                # Do not expose text returned by the server in a public report.
                counts["websocket_errors"] += 1
                continue
            if msg == "subscriptions":
                channels = {
                    c["name"] for c in message["channels"] if PAIR in c["product_ids"]
                }
                if not {"matches", "heartbeat"} <= channels:
                    raise ValueError("Inadequate WebSocket subscription")
                counts["subscriptions"] += 1
                continue
            if (
                msg not in ("match", "last_match", "heartbeat")
                or message["product_id"] != PAIR
            ):
                raise ValueError("Unexpected websocket envelope")
            seq = _uint(message["sequence"])
            counts["sequence_regressions"] += seq < previous_sequence
            previous_sequence = seq
            if msg == "heartbeat":
                _timestamp(message["time"])
                last = _id(message["last_trade_id"])
                heartbeats.append(elapsed)
                counts["heartbeats_ahead_of_seen"] += last > max_seen
                continue
            if msg == "last_match":
                if max_seen:
                    raise ValueError("Repeated or late snapshot")
                counts["snapshots_excluded"] += 1
                max_seen = _id(message["trade_id"])
            else:
                number = ws.add(message, elapsed, wall)
                counts["trade_id_forward_jumps"] += bool(
                    max_seen and number > max_seen + 1
                )
                counts["trade_id_regressions"] += number < max_seen
                max_seen = max(max_seen, number)
            continue
        if (
            kind not in ("rest", "failure", "skip")
            or _uint(event["slot"]) != next_slot
            or next_slot >= SLOTS
        ):
            raise ValueError("Unexpected request schedule")
        target = start + next_slot * PERIOD * NS
        next_slot += 1
        if now < target:
            raise ValueError("Early poll")
        if kind == "skip":
            reason = event["error"]
            if not (
                (reason == "late" and now > target + NS // 2)
                or (reason == "rate_limited" and failures["http_429"])
            ):
                raise ValueError("Unexplained skipped request")
            failures[reason] += 1
            continue
        sent = _uint(event["sent_ns"])
        if failures["http_429"] or not target <= sent <= min(target + NS // 2, now):
            raise ValueError("Invalid request time")
        if kind == "failure":
            code = event["error"]
            if not re.fullmatch(r"http_[1-5]\d\d|[A-Za-z]{2,40}", code):
                raise ValueError("Malformed request error")
            failures[code] += 1
            continue
        if elapsed >= SECONDS * NS or now - sent > 5 * NS // 2:
            raise ValueError("Page outside capture")
        page = json.loads(event["data"])
        if not isinstance(page, list) or len(page) > LIMIT:
            raise ValueError("Invalid product trades page")
        if not page:
            failures["empty_page"] += 1
            continue
        rtts.append(now - sent)
        numbers = [rest.add(item, elapsed, wall) for item in page]
        if last_page is not None and last_page[0] + 1 == event["slot"]:
            counts["adjacent_successful_poll_pairs"] += 1
            counts["unchanged_page_ids"] += last_page[1] == numbers
            counts["unchanged_page_bodies"] += last_page[2] == event["data"]
        last_page = (event["slot"], numbers, event["data"])
        counts["non_descending_pages"] += any(
            a <= b for a, b in zip(numbers, numbers[1:])
        )
        counts["full_pages"] += len(page) == LIMIT
        counts["page_high_regressions"] += bool(pages and max(numbers) < pages[-1][1])
        pages.append((min(numbers), max(numbers), len(numbers)))
    if (
        end is None
        or end < SECONDS * NS
        or next_slot != SLOTS
        or counts["subscriptions"] != 1
        or not heartbeats
    ):
        raise ValueError("Missing coverage or incomplete recording")
    gaps = np.diff([0, *heartbeats, SECONDS * NS])
    return dict(
        plan=PLAN,
        protocol_sha256=_protocol_hash(),
        start_utc=pd.Timestamp(epoch, unit="ns", tz="UTC").isoformat(),
        transport=dict(
            envelopes=i,
            final_marker_elapsed_s=end / NS,
            successful_pages=len(pages),
            failures=dict(failures),
            rtt_ms=_summary(rtts),
            heartbeats=len(heartbeats),
            max_heartbeat_gap_ms=float(gaps.max() / 1e6),
            heartbeat_intervals_over_two_seconds=int((gaps > 2 * NS).sum()),
            local_offset_span_ms=(max(skews) - min(skews)) / 1e6,
            **(
                {"websocket_errors": counts["websocket_errors"]}
                if counts["websocket_errors"]
                else {}
            ),
            **{
                k: counts[k]
                for k in (
                    "subscriptions",
                    "socket_disconnects",
                    "snapshots_excluded",
                    "heartbeats_ahead_of_seen",
                    "sequence_regressions",
                    "trade_id_forward_jumps",
                    "trade_id_regressions",
                    "non_descending_pages",
                    "full_pages",
                    "page_high_regressions",
                    "adjacent_successful_poll_pairs",
                    "unchanged_page_ids",
                    "unchanged_page_bodies",
                )
            },
        ),
        **_comparison(ws, rest, pages),
    )


def analyze(events):
    try:
        return _analyze(events)
    except (TypeError, IndexError, AttributeError, KeyError, OverflowError) as exc:
        raise ValueError("Malformed capture") from exc


def replay(path):
    with open(path, "rb") as raw:
        digest = hashlib.file_digest(raw, "sha256").hexdigest()
        raw.seek(0)
        with gzip.GzipFile(fileobj=raw, mode="rb") as tape:
            report = analyze(json.loads(line) for line in tape)
    return dict(archive_sha256=digest, **report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="verb", required=True)
    commands.add_parser("capture").add_argument("label")
    read = commands.add_parser("replay")
    read.add_argument("label")
    actions = read.add_mutually_exclusive_group()
    actions.add_argument("--verify", action="store_true")
    actions.add_argument("--save", action="store_true")
    args = parser.parse_args()
    path = _path(args.label)
    if args.verb == "capture":
        asyncio.run(capture(path))
        return
    result = replay(path)
    data = json.dumps(result, allow_nan=False, sort_keys=True, indent=2) + "\n"
    if args.verify:
        if OUTPUT.read_text() != data:
            raise SystemExit("Recording or results differ from archived report")
        print("Matched every aggregate field and archive digest")
    elif args.save:
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        with OUTPUT.open("x") as stream:
            stream.write(data)
    else:
        print(data, end="")


if __name__ == "__main__":
    main()
