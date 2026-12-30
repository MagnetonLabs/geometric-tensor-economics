"""Compare two views of the same trades at receipt-time cutoffs.

Read the small, separately collected Coinbase overlap control. No WebSocket
connection, order book, price forecast or evaluation campaign is involved.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
from decimal import Decimal, localcontext
from pathlib import Path
from statistics import median

from experiments import receipt_overlap as overlap

NS = overlap.NS
PATHS = ("websocket", "rest")
LAGS_MS = (0, 250, 1000, 5000, 30000)
OFFSETS_MS = (1000, 250, 500, 750)
OUTPUT = Path("benchmarks/overlap/deadlines.json")


def _canonical(item):
    return json.dumps(item, allow_nan=False, sort_keys=True, separators=(",", ":"))


def _ordered_keys(obj):
    keys = {}
    for key, value in obj:
        if key in keys:
            raise ValueError("Duplicate field in a source record")
        keys[key] = value
    return keys


def _index(events, reference):
    """Reconstruct first receipts only after full validation of the original sample."""
    channel = {key: overlap.PathData() for key in PATHS}
    start = events[0]["mono_ns"]
    for event in events:
        kind = event["kind"]
        if kind not in ("ws", "rest"):
            continue
        body = json.loads(event["data"], object_pairs_hook=_ordered_keys)
        if kind == "ws":
            if body["type"] != "match":  # no snapshot or heartbeat
                continue
            rows, key = [body], "websocket"
        else:
            rows, key = body, "rest"
        elapsed = event["mono_ns"] - start
        for trade in rows:
            channel[key].add(trade, elapsed, event["utc_ns"])

    for key, data in channel.items():
        if data.conflicts or len(data.first) != reference[key]["all_distinct_ids"]:
            raise ValueError("Conflicting or unreconciled trade identities")
    ws, rest = (channel[k] for k in PATHS)
    common = ws.first.keys() & rest.first.keys()
    for k in common:
        x, y = ws.first[k][0], rest.first[k][0]
        if (x.price, x.size, x.maker_side) != (y.price, y.size, y.maker_side) or abs(
            x.ts - y.ts
        ) >= 1_000_000:
            raise ValueError("A shared ID has incompatible content")
    lo, hi = max(ws.early, rest.early), min(ws.late, rest.late)
    pairs = [(ws.first[k][1], rest.first[k][1]) for k in sorted(common) if lo < k < hi]
    paths = dict(
        websocket=sum(a < b for a, b in pairs),
        rest=sum(a > b for a, b in pairs),
        tied=sum(a == b for a, b in pairs),
    )
    if (
        not pairs
        or len(pairs) != reference["overlap"]["both"]
        or paths != reference["first_path"]
    ):
        raise ValueError("Matched identities differ from the overlap study")
    return ws.first, rest.first, pairs


def deadlines(pairs, *, stop_ns=overlap.SECONDS * NS):
    """Count arrivals by a relative deadline. An absent copy has time SECONDS."""
    output = {}
    for lag in LAGS_MS:
        row = dict(websocket_only=0, rest_only=0, both=0, censored=0)
        for a, b in pairs:
            limit = min(a, b) + lag * 1_000_000
            if limit >= stop_ns:
                row["censored"] += 1
            elif max(a, b) <= limit:
                row["both"] += 1
            elif a < b:
                row["websocket_only"] += 1
            else:
                row["rest_only"] += 1
        row["eligible"] = len(pairs) - row["censored"]
        output[str(lag)] = row
    return output


def _latest(index, cuts):
    """Highest ID delivered by each cutoff, using *all* first receipts on this path."""
    items = sorted((t, k, trade.price) for k, (trade, t, _) in index.items())
    j, high = 0, None
    for t in cuts:
        while j < len(items) and items[j][0] <= t:
            if high is None or items[j][1] > high[1]:
                high = items[j]
            j += 1
        yield high


def first_seen(ws, rest, *, stop_ns=overlap.SECONDS * NS):
    """All IDs first received on either path after setup, including unpaired IDs."""
    missing = overlap.SECONDS * NS
    arrivals = [
        (ws[k][1] if k in ws else missing, rest[k][1] if k in rest else missing)
        for k in ws.keys() | rest.keys()
    ]
    # The sentinel can never be counted because the last admissible time is exclusive.
    return deadlines(
        [(a, b) for a, b in arrivals if min(a, b) >= overlap.TRIM * NS], stop_ns=stop_ns
    )


def _weighted(deltas):
    """Absolute bp at a uniform instant with both paths, weighted by nanoseconds."""
    duration = sum(dt for _, dt in deltas)
    if not duration:
        return dict(observable_ns=0, mean=None, median=None, p95=None, maximum=None)
    ordered = sorted(deltas)

    def quantile(p):
        mass = 0
        for x, dt in ordered:
            mass += dt
            if 100 * mass >= p * duration:
                return float(x)
        raise ValueError("Inconsistent duration")

    with localcontext() as ctx:
        ctx.prec = 64
        return dict(
            observable_ns=duration,
            mean=float(sum(x * dt for x, dt in ordered) / duration),
            median=quantile(50),
            p95=quantile(95),
            maximum=float(ordered[-1][0]),
        )


def timeline(ws, rest):
    """Duration in each state on the continuous receiver clock, independent of grid phase."""
    start = overlap.TRIM * NS
    stop = (overlap.SECONDS - overlap.TRIM) * NS
    ticks = sorted(
        {start, stop}
        | {t for path in (ws, rest) for _, t, _ in path.values() if start < t < stop}
    )
    out = dict(missing=0, same_id=0, other_id_same_price=0, different_price=0)
    starts = ticks[:-1]
    deltas = []
    for t, u, w, r in zip(
        starts, ticks[1:], _latest(ws, starts), _latest(rest, starts), strict=True
    ):
        if w is None or r is None:
            state = "missing"
        elif w[1] == r[1]:
            state = "same_id"
        elif w[2] == r[2]:
            state = "other_id_same_price"
        else:
            state = "different_price"
        out[state] += u - t
        if state != "missing":
            with localcontext() as ctx:
                ctx.prec = 64
                deltas.append((Decimal(10000) * abs(w[2] - r[2]) / r[2], u - t))
    return out, _weighted(deltas)


def pages(events, ws):
    """Actual response timing relative to nominal poll slots and advance in maximum ID."""
    epoch = events[0]["mono_ns"]
    peak = 0
    delays = []
    stationary = []
    last_page = 0
    for e in events:
        if e["kind"] != "rest":
            continue
        rows = json.loads(e["data"])
        if not rows:
            continue
        last_page = e["mono_ns"] - epoch
        high = max(trade["trade_id"] for trade in rows)
        start = e["slot"] * overlap.PERIOD
        if overlap.TRIM <= start < overlap.SECONDS - overlap.TRIM:
            delays.append(e["mono_ns"] - epoch - start * NS)
            if high <= peak:
                stationary.append((last_page, peak))
        peak = max(peak, high)
    prior = _latest(ws, [t for t, _ in stationary])
    ahead = sum(
        w is not None and w[1] > k for w, (_, k) in zip(prior, stationary, strict=True)
    )
    return dict(
        pages=len(delays),
        no_advance=len(stationary),
        no_advance_socket_ahead=ahead,
        min_offset_ns=min(delays, default=None),
        max_offset_ns=max(delays, default=None),
    ), last_page


def _distribution(absolute):
    """Unweighted across comparable cutoffs, nearest-rank upper percentile."""
    n = len(absolute)
    if not n:
        return dict(n=0, mean=None, median=None, p95=None, maximum=None)
    xs = sorted(absolute)

    def as_number(x):
        return float(x)

    return dict(
        n=n,
        mean=as_number(sum(xs) / n),
        median=as_number(median(xs)),
        p95=as_number(xs[(95 * n + 99) // 100 - 1]),
        maximum=as_number(xs[-1]),
    )


def cutoffs(ws, rest, offset_ms):
    """Cutoffs are relative to local acquisition start, with equality admissible."""
    if type(offset_ms) is not int or not 1 <= offset_ms <= 1000:
        raise ValueError("Invalid grid offset")
    grid = [
        s * NS + offset_ms * 1_000_000
        for s in range(overlap.TRIM, overlap.SECONDS - overlap.TRIM)
    ]
    rows = dict(
        scheduled=len(grid),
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
    diffs = []
    with localcontext() as ctx:
        ctx.prec = 64
        for cutoff, w, r in zip(
            grid, _latest(ws, grid), _latest(rest, grid), strict=True
        ):
            if w is None or r is None:
                rows["missing"] += 1
                continue
            rows["both"] += 1
            rows["websocket_older_than_second"] += cutoff - w[0] > NS
            rows["rest_older_than_second"] += cutoff - r[0] > NS
            rows["same_id"] += w[1] == r[1]
            rows["websocket_higher_id"] += w[1] > r[1]
            rows["rest_higher_id"] += w[1] < r[1]
            rows["same_price"] += w[2] == r[2]
            rows["websocket_higher_price"] += w[2] > r[2]
            rows["rest_higher_price"] += w[2] < r[2]
            diffs.append(Decimal(10000) * abs(w[2] - r[2]) / r[2])
        rows["absolute_gap_bp_of_rest"] = _distribution(diffs)
    return rows


def analyze(data, historical):
    """Read exactly the bytes whose digest was recorded by the overlap study."""
    sha = hashlib.sha256(data).hexdigest()
    if sha != historical.get("archive_sha256"):
        raise ValueError("Different archive")
    events = [
        json.loads(line, object_pairs_hook=_ordered_keys)
        for line in gzip.decompress(data).splitlines()
    ]
    actual = dict(archive_sha256=sha, **overlap.analyze(events))
    if _canonical(actual) != _canonical(historical):
        raise ValueError("Historical summary differs")
    ws, rest, pairs = _index(events, actual)
    durations, spread = timeline(ws, rest)
    poll, last_page = pages(events, ws)
    fast_final = sum(
        rest[k][1] == last_page
        and overlap.TRIM * NS <= ws[k][1] < (overlap.SECONDS - 1) * NS
        and ws[k][1] < last_page <= ws[k][1] + NS
        for k in ws.keys() & rest.keys()
    )
    return dict(
        schema=1,
        archive_sha256=sha,
        start_utc=actual["start_utc"],
        pair=overlap.PAIR,
        seconds=overlap.SECONDS,
        trim_seconds=overlap.TRIM,
        both_interior=len(pairs),
        from_first_receipt_ms=deadlines(pairs),
        by_first_seen_ms=first_seen(ws, rest),
        last_page_ns=last_page,
        last_page_after_socket_within_second=fast_final,
        before_last_page_ms=first_seen(ws, rest, stop_ns=last_page),
        elapsed_ns=durations,
        time_weighted_gap_bp_of_rest=spread,
        interior_poll_slots=poll,
        grid_offset_ms={
            str(offset): cutoffs(ws, rest, offset) for offset in OFFSETS_MS
        },
        scope="Post hoc delivery diagnostic on a separate capture. No forecast, independent innovation or executable price.",
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--check", action="store_true", help="Compare against the saved delivery report"
    )
    args = cli.parse_args()
    try:
        report = analyze(
            overlap._path("first").read_bytes(),
            json.loads(overlap.OUTPUT.read_bytes(), object_pairs_hook=_ordered_keys),
        )
        rendered = (
            json.dumps(report, indent=2, allow_nan=False, sort_keys=True) + "\n"
        ).encode()
        if args.check:
            if OUTPUT.read_bytes() != rendered:
                raise ValueError("Delivery report differs")
            print("Reproduced deadlines and all four observation grids.")
        else:
            sys.stdout.buffer.write(rendered)
    except (OSError, ValueError, KeyError, EOFError, ArithmeticError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
