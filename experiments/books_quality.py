"""Exploratory timing and drift checks on the unchanged REST forecast roster."""

import argparse
import json
import math
from bisect import bisect_left
from collections import Counter, defaultdict
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from statistics import mean, stdev

import numpy as np

from experiments import books
from experiments.books import BP, SEC, VENUES, _utc

OUT = books.OUTPUT.with_name("quality.json")
PAIRS = list(combinations(VENUES, 2))


def describe(seq):
    values = list(seq)
    return {
        "n": len(values),
        **(books._distribution(values) or {}),
        "sd": stdev(values) if len(values) > 1 else None,
    }


def timing(rows, slots, indices):
    # Apply the same sample definition to each quantity in a column.
    result = {}
    for v in VENUES:
        source, receipt, depth = [], [], []
        transfer, apparent = [], []
        for i in indices:
            spot = slots[i]
            if v in spot.source:
                b = rows[i]["books"][v]
                source.append((spot.at - spot.source[v]) / 10**6)
                arrival = _utc(b["received_at"]).value
                receipt.append((spot.at - arrival) / 10**6)
                transfer.append((arrival - _utc(b["requested_at"]).value) / 10**6)
                apparent.append((arrival - spot.source[v]) / 10**6)
                depth.extend([len(b["bids"]), len(b["asks"])])
        result[v] = {
            "source_to_decision_ms": describe(source),
            "request_to_receipt_ms": describe(transfer),
            "source_to_receipt_ms": describe(apparent),
            "receipt_to_decision_ms": describe(receipt),
            "levels_per_side": describe(depth),
        }
    return result


def placement(book):
    """Recompute the embedding without saved geometry or fitted weights."""
    terms = []
    for size in (1, 3, 5):
        bid, ask = (
            sum(Decimal(q) for _, q in book[k][:size]) for k in ("bids", "asks")
        )
        terms.extend(math.sqrt(float(a / (bid + ask)) / 6) for a in (bid, ask))
    return terms


def prices(slots, i):
    return {
        v: BP
        * (slots[i + 1].forecasts[v]["log_mid"] - slots[i].forecasts[v]["log_mid"])
        for v in VENUES
    }


def block_summary(n, indices, values):
    """Pointwise 60 s block intervals on the whole scheduled clock. Descriptive only."""
    clock = np.full(n, np.nan)
    clock[indices] = values
    out = describe(values)
    if not values:
        return out
    size = 6
    starts = np.random.default_rng(1729).integers(n, size=(4999, math.ceil(n / size)))
    draw = ((starts[:, :, None] + np.arange(size)) % n).reshape(len(starts), -1)[:, :n]
    trials = clock[draw]
    count = np.isfinite(trials).sum(1)
    active = count > 0
    means = np.nansum(trials[active], axis=1) / count[active]
    out["usable_draws"] = int(active.sum())
    # Withhold a conditional interval on thin samples.
    if len(values) >= size * 5 and active.all():
        out["lower"], out["upper"] = map(float, np.quantile(means, [0.025, 0.975]))
    return out


def placement_report(rows, slots, indices):
    distances = defaultdict(list)
    by_venue = {v: defaultdict(list) for v in VENUES}
    for i in indices:
        p = {v: placement(rows[i]["books"][v]) for v in VENUES}
        for a, b in PAIRS:
            distances[a + "-" + b].append(math.dist(p[a], p[b]))
        move = prices(slots, i)
        for v in VENUES:
            a, b = (q for q in VENUES if q != v)
            pair = (math.dist(p[v], p[a]) + math.dist(p[v], p[b])) / 2
            cost = max(0.0, pair - math.dist(p[a], p[b]) / 2)
            gap = slots[i].forecasts[v]["gap"] * BP
            f = slots[i].forecasts[v]
            out = by_venue[v]
            out["gap_bp"].append(gap)
            out["movement_bp"].append(move[v])
            if abs(cost - f["cost"]) > 1e-12:
                raise ValueError("Unexpected cost")
            for k, x in (("gte", cost), ("pair", pair)):
                w = 1 / (1 + math.exp(8 * x))
                if abs(w * gap - f["changes"][k] * BP) > 1e-9:
                    raise ValueError("Weight and archived adjustment disagree")
                out[k + "_cost"].append(x)
                out[k + "_weight"].append(w)
            loss = {k: (move[v] - BP * q) ** 2 for k, q in f["changes"].items()}
            for a, b in (("pair", "zero"), ("gte", "zero"), ("gte", "pair")):
                out[a + "_minus_" + b + "_bp2"].append(loss[a] - loss[b])

    return {
        "pair_distances": {k: describe(values) for k, values in distances.items()},
        "venues": {
            v: {
                key: block_summary(len(slots) - 1, indices, values)
                if key.endswith("_bp2")
                else describe(values)
                for key, values in items.items()
            }
            for v, items in by_venue.items()
        },
    }


def paired_flow(signs, moves):
    if not signs:
        return {"n": 0}
    aligned = [s * y for s, y in zip(signs, moves, strict=True)]
    return {
        "n": len(signs),
        "raw_bp": describe(aligned),
        "drift_product_bp": mean(signs) * mean(moves),
        "centered_bp": mean(aligned) - mean(signs) * mean(moves),
    }


def cutoff(books_at_i):
    return min(
        _utc(b[f]).value
        for b in books_at_i.values()
        for f in ("exchange_time", "requested_at", "received_at")
    )


def compare_flow(flow_rows, rows, slots, valid):
    """Shift the whole 10 s lookback before every book in the current triplet."""
    ends = {i: cutoff(rows[i]["books"]) for i in valid}
    if any(t > slots[i].at for i, t in ends.items()):
        raise ValueError("Invalid flow cutoff")
    result = {
        "shift_ms": describe((slots[i].at - t) / 1e6 for i, t in ends.items()),
        "sources": {},
    }
    for source in VENUES:
        messages = [e for e in flow_rows if e["venue"] == source]
        tape = books._flow_tape(messages)
        reported = [
            _utc(e["exchange_time"]).value if e["kind"] == "trade" else None
            for e in messages
            if e["kind"] in ("trade", "error")
        ]
        if len(reported) != len(tape.receipts):
            raise ValueError("Incomplete trade clocks")
        counts = Counter()
        prior, shifted = {}, {}
        overlap = 0
        for i in valid:
            t = slots[i].at
            _, quantity = tape.value(t)
            end = ends[i]
            if quantity is not None:
                prior[i] = 1 if quantity > 0 else -1
                overlap += int(
                    bisect_left(tape.receipts, t)
                    > bisect_left(tape.receipts, max(t - 10 * SEC, end))
                )
            flag, net = tape.value(end)
            if net is not None:
                a = bisect_left(tape.receipts, end - 10 * SEC)
                b = bisect_left(tape.receipts, end)
                if any(x is None or x >= end for x in reported[a:b]):
                    flag = "uncertain_timestamp"
                else:
                    shifted[i] = 1 if net > 0 else -1
            counts[flag] += 1

        def summarize(d, indices):
            signs = [d[i] for i in indices]
            return {
                v: paired_flow(signs, [prices(slots, i)[v] for i in indices])
                for v in VENUES
            }

        common = sorted(set(shifted).intersection(prior))
        result["sources"][source] = {
            "shifted_windows": dict(counts),
            "original_windows_with_later_receipt": overlap,
            "original": summarize(prior, list(prior)),
            "shifted": summarize(shifted, list(shifted)),
            "original_matched": summarize(prior, common),
            "shifted_matched": summarize(shifted, common),
        }
    return result


def diagnostics(path, flow, reference):
    if reference["exploratory"]["flow"] is None:
        raise ValueError("The reference requires a recorded flow run")
    rows, digest = books._jsonl(path)
    flow_rows, trade_digest = books._jsonl(flow)
    if (
        digest != reference["book_sha256"]
        or trade_digest != reference["exploratory"]["flow"]["sha256"]
    ):
        raise ValueError("Different raw observations from reference")
    if any(e["venue"] not in VENUES for e in flow_rows):
        raise ValueError("Unexpected source")
    slots = list(books._slots(rows))
    valid = [
        i
        for i in range(len(slots) - 1)
        if books._transition(slots[i], slots[i + 1]) is None
    ]
    if len(valid) != reference["forecast"]["scored_transitions"]:
        raise ValueError("Different forecast roster")
    return {
        "scope": "Post-capture geometry, timing and drift diagnostic",
        "digests": {"books": digest, "flow": trade_digest},
        "n": len(valid),
        "accepted": timing(rows, slots, range(len(slots))),
        "scored_inputs": timing(rows, slots, valid),
        "placement": placement_report(rows, slots, valid),
        "flow": compare_flow(flow_rows, rows, slots, valid),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--books", type=Path, default=books.BOOKS)
    parser.add_argument("--flow", type=Path, default=books.FLOW)
    parser.add_argument("--reference", type=Path, default=books.OUTPUT)
    parser.add_argument(
        "--save", action="store_true", help="Create the supplement once"
    )
    args = parser.parse_args()
    report = diagnostics(args.books, args.flow, json.loads(args.reference.read_text()))
    data = json.dumps(report, allow_nan=False, sort_keys=True, indent=2) + "\n"
    if args.save:
        with OUT.open("x") as f:
            f.write(data)
    else:
        print(data, end="")


if __name__ == "__main__":
    main()
