"""Independent recomputation of the Coinbase deadlines. Requires only Python 3.12.

Checks the counts, price discrepancies and durations from receipt envelopes.
Run after receipt_overlap --verify (protocol and original bracket) and
delivery --check (including cross-path identity outside the bracket).
"""

import gzip
import hashlib
import json
from fractions import Fraction
from pathlib import Path
from statistics import median

NS = 10**9
LOW = 15 * NS
HIGH = 165 * NS
END = 180 * NS
LAGS = (0, 250, 1000, 5000, 30000)
GRIDS = (250, 500, 750, 1000)


def _check(x, expected, name):
    if json.dumps(x, sort_keys=True, allow_nan=False) != json.dumps(
        expected, sort_keys=True, allow_nan=False
    ):
        raise ValueError("Difference in " + name)


def _deadlines(times, end=END):
    results = {}
    for ms in LAGS:
        dt = ms * 10**6
        tested = [(a, b) for a, b in times if min(a, b) < end - dt]
        results[str(ms)] = dict(
            both=sum(abs(a - b) <= dt for a, b in tested),
            eligible=len(tested),
            censored=len(times) - len(tested),
            websocket_only=sum(b - a > dt for a, b in tested),
            rest_only=sum(a - b > dt for a, b in tested),
        )
    return results


def _grid(channels, ms):
    rows = dict(
        scheduled=150,
        missing=0,
        both=0,
        same_id=0,
        websocket_higher_id=0,
        rest_higher_id=0,
        same_price=0,
        websocket_higher_price=0,
        rest_higher_price=0,
        websocket_older_than_second=0,
        rest_older_than_second=0,
    )
    gaps = []
    for i in range(15, 165):
        at = i * NS + ms * 10**6
        keys = [
            max((k for k, (t, v) in items.items() if t <= at), default=None)
            for items in channels
        ]
        if None in keys:
            rows["missing"] += 1
            continue
        ta, a = channels[0][keys[0]]
        tb, b = channels[1][keys[1]]
        rows["both"] += 1
        rows["websocket_older_than_second"] += at - ta > NS
        rows["rest_older_than_second"] += at - tb > NS
        rows[
            ["rest_higher_price", "same_price", "websocket_higher_price"][
                1 + (a > b) - (b > a)
            ]
        ] += 1
        rows[
            ["rest_higher_id", "same_id", "websocket_higher_id"][
                1 + (keys[0] > keys[1]) - (keys[0] < keys[1])
            ]
        ] += 1
        gaps.append(10000 * abs(a / b - 1))
    n = len(gaps)
    rows["absolute_gap_bp_of_rest"] = dict(
        n=n,
        mean=float(sum(gaps) / n) if n else None,
        median=float(median(gaps)) if n else None,
        p95=float(sorted(gaps, reverse=True)[n // 20]) if n else None,
        maximum=float(max(gaps)) if n else None,
    )
    return rows


def _time_stats(parts):
    from itertools import accumulate

    amounts = sorted(parts.items())
    limits = list(accumulate(n for _, n in amounts))
    if not limits:
        return dict(observable_ns=0, mean=None, median=None, p95=None, maximum=None)
    seconds = limits[-1]

    def at(rank):
        return float(
            next(
                x
                for (x, _), total in zip(amounts, limits, strict=True)
                if total >= rank
            )
        )

    return dict(
        observable_ns=seconds,
        mean=float(sum(x * n for x, n in amounts) / seconds),
        median=at((seconds + 1) // 2),
        p95=at((19 * seconds + 19) // 20),
        maximum=at(seconds),
    )


def verify(raw, historical, report):
    digest = hashlib.sha256(raw).hexdigest()
    _check(digest, historical["archive_sha256"], "original archive")
    _check(digest, report["archive_sha256"], "archive")
    _check(
        [
            report["seconds"],
            report["trim_seconds"],
            report["pair"],
            report["schema"],
            report["start_utc"],
        ],
        [180, 15, "BTC-USD", 1, historical["start_utc"]],
        "observation schedule",
    )
    records = [json.loads(x) for x in gzip.decompress(raw).splitlines()]
    epoch = records[0]["mono_ns"]
    channels = ({}, {})
    total = dict(missing=0, same_id=0, other_id_same_price=0, different_price=0)
    last = LOW
    state = "missing"
    peak = [0, 0]
    offsets = []
    repeats = []
    last_page = 0
    times = {}

    def step(now):
        nonlocal last
        width = now - last
        total[state] += width
        if state != "missing" and width:
            a, b = [path[k][1] for k, path in zip(peak, channels, strict=True)]
            ratio = 10000 * abs(a / b - 1)
            times[ratio] = times.get(ratio, 0) + width
        last = now

    for e in records:
        t = e["mono_ns"] - epoch
        if e["kind"] not in ("ws", "rest"):
            continue
        doc = json.loads(e["data"])
        if e["kind"] == "ws":
            if doc["type"] != "match":
                continue
            j, batch = 0, [doc]
        elif doc:
            j, batch = 1, doc
            last_page = t
            scheduled = e["slot"] * 3 * NS
            if LOW <= scheduled < HIGH:
                offsets.append(t - scheduled)
                if max(x["trade_id"] for x in doc) <= peak[1]:
                    repeats.append((t, peak[1]))
        else:
            continue
        if t >= LOW:
            step(min(t, HIGH))
        for trade in batch:
            k = trade["trade_id"]
            channels[j].setdefault(k, (t, Fraction(trade["price"])))
            peak[j] = max(peak[j], k)
        if all(peak):
            a, b = [path[k][1] for k, path in zip(peak, channels, strict=True)]
            state = (
                "same_id"
                if peak[0] == peak[1]
                else ("other_id_same_price" if a == b else "different_price")
            )
    step(HIGH)
    _check(_time_stats(times), report["time_weighted_gap_bp_of_rest"], "time weighting")
    _check(last_page, report["last_page_ns"], "last poll")
    ahead = sum(
        any(
            ident > high and received <= at
            for ident, (received, _) in channels[0].items()
        )
        for at, high in repeats
    )
    _check(total, report["elapsed_ns"], "duration")
    _check(
        dict(
            pages=len(offsets),
            no_advance=len(repeats),
            no_advance_socket_ahead=ahead,
            min_offset_ns=min(offsets, default=None),
            max_offset_ns=max(offsets, default=None),
        ),
        report["interior_poll_slots"],
        "polls",
    )
    ws, rest = channels

    def high(t):
        return [
            max(k for k, (time, _) in path.items() if time <= t) for path in channels
        ]

    last_fast = [
        k
        for k, (t, price) in rest.items()
        if t == last_page
        and k in ws
        and LOW <= ws[k][0] < END - NS
        and 0 < t - ws[k][0] <= NS
    ]
    _check(
        len(last_fast),
        report["last_page_after_socket_within_second"],
        "final page burst",
    )
    lo, hi = max(high(LOW)), min(high(HIGH))
    bracket = [(ws[k][0], rest[k][0]) for k in ws.keys() & rest.keys() if lo < k < hi]
    _check(len(bracket), report["both_interior"], "cohort")
    _check(_deadlines(bracket), report["from_first_receipt_ms"], "matched deadlines")
    sentry = (2 * END, None)
    union = [
        (ws.get(k, sentry)[0], rest.get(k, sentry)[0]) for k in ws.keys() | rest.keys()
    ]
    _check(
        _deadlines([(a, b) for a, b in union if a >= LOW and b >= LOW], last_page),
        report["before_last_page_ms"],
        "last page cut",
    )
    _check(
        _deadlines([(a, b) for a, b in union if a >= LOW and b >= LOW]),
        report["by_first_seen_ms"],
        "first-receipt deadlines",
    )
    _check(
        {str(ms): _grid(channels, ms) for ms in GRIDS},
        report["grid_offset_ms"],
        "grids",
    )


if __name__ == "__main__":
    verify(
        Path("data/raw/overlap/first.jsonl.gz").read_bytes(),
        json.loads(Path("benchmarks/overlap/report.json").read_bytes()),
        json.loads(Path("benchmarks/overlap/deadlines.json").read_bytes()),
    )
    print(
        "Verified deadlines, time-weighted gaps, last page, poll timing and four grids."
    )
