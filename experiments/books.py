"""Score the pre-recorded decisions in the fixed, ten-second REST study."""

import argparse
import hashlib
import json
import math
from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from itertools import permutations
from pathlib import Path
from statistics import mean, median

import pandas as pd

from gte_ade.arbitrage import screen
from gte_ade.books import URLS, _quantity, _unique_object
from gte_ade.live_data import CLOCK_SKEW, MAX_AGE, _utc
from gte_ade.trade_stream import _id

ROOT = Path(__file__).resolve().parents[1]
BOOKS = ROOT / "data/raw/books/first.jsonl"
FLOW = ROOT / "data/raw/flow/simultaneous.jsonl"
OUTPUT = ROOT / "benchmarks/books/report.json"
VENUES = tuple(URLS)
MODELS = ("gte", "pair", "half", "zero")
SLOTS = 360
SEC = 1_000_000_000
BP = 10_000


def _jsonl(path):
    data = path.read_bytes()
    lines = [
        json.loads(line, object_pairs_hook=_unique_object) for line in data.splitlines()
    ]
    if not all(isinstance(row, dict) for row in lines):
        raise ValueError("Expected JSON objects")
    return lines, hashlib.sha256(data).hexdigest()


def _matches(recorded, replay):
    """Require exact decimals and flags. Allow tiny libm variation in log forecasts."""
    if type(recorded) is not type(replay):
        return False
    if isinstance(replay, dict):
        return recorded.keys() == replay.keys() and all(
            _matches(recorded[k], v) for k, v in replay.items()
        )
    if isinstance(replay, list):
        return len(recorded) == len(replay) and all(
            _matches(x, y) for x, y in zip(recorded, replay, strict=True)
        )
    if isinstance(replay, float):
        return math.isclose(recorded, replay, rel_tol=0, abs_tol=1e-14)
    return recorded == replay


@dataclass(frozen=True)
class Slot:
    at: int
    source: dict
    routes: dict
    forecasts: dict
    rejections: dict
    missed: bool = False


def _slots(rows):
    if len(rows) != SLOTS:
        raise ValueError(f"Require exactly {SLOTS} scheduled slots")
    previous = None
    for index, row in enumerate(rows):
        if type(row.get("index")) is not int or row["index"] != index:
            raise ValueError("Missing, repeated or reordered slot")
        if set(row) == {"index", "missed"}:
            when = _utc(row["missed"]).value
            if previous is not None and when < previous:
                raise ValueError("Clock reversal")
            previous = when
            yield Slot(when, {}, {}, {}, {}, True)
            continue
        if set(row) != {"index", "books", "decision", "recorded"} or set(
            row["books"]
        ) != set(VENUES):
            raise ValueError("Require all three book responses, including failures")
        decision, books = row["decision"], row["books"]
        at = _utc(decision["asof"]).value
        recorded = _utc(row["recorded"]).value
        if at > recorded or (previous is not None and previous >= at):
            raise ValueError("Invalid decision chronology")
        previous = recorded
        if not _matches(decision, screen(books, decision["asof"])):
            raise ValueError(f"Recorded decision disagrees with replay at slot {index}")
        rejected = decision["rejected"]
        stamps = {
            v: _utc(b["exchange_time"]).value
            for v, b in books.items()
            if v not in rejected
        }
        routes = {(r["buy"], r["sell"]): r for r in decision["routes"]}
        yield Slot(at, stamps, routes, decision["forecasts"], rejected)


def _delay(a, b, venues):
    if not 7 * SEC <= b.at - a.at <= 13 * SEC:
        return "timing"
    if any(a.source[v] >= b.source[v] for v in venues):
        return "source_not_new"
    return None


def _distribution(values):
    if not values:
        return None
    return {
        name: fn(values)
        for name, fn in (("min", min), ("median", median), ("mean", mean), ("max", max))
    }


def _route_status(slot, pair):
    return "missed" if slot.missed else slot.routes[pair]["status"]


def _retention(counts):
    checked = counts["retained"] + counts["lost"]
    return {
        "positive": counts.total(),
        "checked": checked,
        "retained": counts["retained"],
        "lost": counts["lost"],
        "retained_fraction_of_checked": counts["retained"] / checked
        if checked
        else None,
        "censored": {k: v for k, v in counts.items() if k not in ("retained", "lost")},
    }


def _routes(slots, pairs):
    counts, gross, net = Counter(), Counter(), Counter()
    observations = []
    for pair in pairs:
        for i, s in enumerate(slots):
            status = _route_status(s, pair)
            counts[status] += 1
            if status != "eligible":
                continue
            row = s.routes[pair]
            observations.append(row)
            if Decimal(row["gross"]) <= 0:
                continue
            if i + 1 == len(slots):
                reason = "end"
            elif _route_status(slots[i + 1], pair) != "eligible":
                reason = "unavailable_next"
            else:
                reason = _delay(s, slots[i + 1], pair)
            for key, counter in (("gross", gross), ("net", net)):
                if Decimal(row[key]) > 0:
                    if reason:
                        counter[reason] += 1
                    else:
                        new = Decimal(slots[i + 1].routes[pair][key])
                        counter["retained" if new > 0 else "lost"] += 1
    return {
        "status": dict(counts),
        "gross": _retention(gross),
        "net": _retention(net),
        **{
            name: _distribution([float(row[key]) for row in observations])
            for name, key in (
                ("gross_usd", "gross"),
                ("net_usd", "net"),
                ("break_even_fee_bp", "break_even_fee_bp"),
            )
        },
    }


def _transition(a, b):
    if not a.forecasts:
        return "no_forecast"
    if not b.forecasts:
        return "unavailable_next"
    return _delay(a, b, VENUES)


def _scores(slots, valid, targets):
    errors = {name: [] for name in MODELS}
    for i in valid:
        for target in targets:
            f = slots[i].forecasts[target]
            y = slots[i + 1].forecasts[target]["log_mid"] - f["log_mid"]
            for name in MODELS:
                errors[name].append((BP * (f["changes"][name] - y)) ** 2)
    return {
        "n": len(valid) * len(targets),
        "mse_bp2": {
            name: mean(series) if series else None for name, series in errors.items()
        },
    }


def _movement(slots, valid, target):
    """Signed contributions to one-step closure. Crossing the initial gap counts."""
    by_target, by_others = [], []
    narrowed, crossed = 0, 0
    for i in valid:
        a, b = slots[i].forecasts, slots[i + 1].forecasts
        start, end = a[target]["gap"], b[target]["gap"]
        if start == 0:
            continue
        sign = 1 if start > 0 else -1
        moves = {v: sign * BP * (b[v]["log_mid"] - a[v]["log_mid"]) for v in VENUES}
        by_target.append(moves.pop(target))
        by_others.append(-mean(moves.values()))
        narrowed += abs(end) < abs(start)
        crossed += sign * end < 0
    return {
        "n_nonzero": len(by_target),
        "zero_start": len(valid) - len(by_target),
        "target_contribution_bp": _distribution(by_target),
        "outside_reversal_bp": _distribution(by_others),
        "signed_closure_bp": _distribution(
            [x + y for x, y in zip(by_target, by_others, strict=True)]
        ),
        "narrowed": narrowed,
        "crossed": crossed,
    }


def _half_times(slots, reasons, target):
    times, censored = [], Counter()
    overshot = 0
    starts = 0
    for i, s in enumerate(slots):
        if not s.forecasts or (gap := s.forecasts[target]["gap"]) == 0:
            continue
        starts += 1
        j = i
        while True:
            if j == len(reasons):
                censored["end"] += 1
                break
            if reasons[j]:
                censored["gap"] += 1
                break
            j += 1
            dt = slots[j].at - s.at
            if dt <= 60 * SEC:
                remaining = slots[j].forecasts[target]["gap"] / gap
                if remaining <= 0.5:
                    times.append(dt / SEC)
                    overshot += remaining < 0
                    break
            if dt >= 60 * SEC:
                censored["window"] += 1
                break
    return {
        "starts": starts,
        "hits": len(times),
        "crossed_at_hit": overshot,
        "observed_hit_seconds": _distribution(times),
        "censored": dict(censored),
    }


@dataclass
class _Tape:
    start: int | None
    end: int
    receipts: list
    amounts: list

    def value(self, at):
        # Decisions at identical receipt times do not see these events.
        begin = at - 10 * SEC
        if self.start is None or begin < self.start or at > self.end:
            return "outside_overlap", None
        events = self.amounts[
            bisect_left(self.receipts, begin) : bisect_left(self.receipts, at)
        ]
        if None in events:
            return "feed_warning", None
        if not events:
            return "no_trades", None
        signed = sum(events)
        if not signed:
            return "balanced", None
        return ("buy" if signed > 0 else "sell"), signed


def _flow_tape(rows):
    start, end = None, None
    receipts, amounts, seen = [], [], set()
    previous = None
    for row in rows:
        now = _utc(row["received_at"]).value
        kind = row["kind"]
        if end is not None or previous is not None and now < previous:
            raise ValueError("Invalid flow chronology")
        previous = now
        if kind in ("trade", "connected") and row["pair"] != "BTC/USD":
            raise ValueError("Invalid trade pair")
        if kind == "connected":
            if start is not None:
                raise ValueError("Duplicate subscription")
            start = now
        elif kind == "end":
            end = now
        elif kind == "error":
            receipts.append(now)
            amounts.append(None)
        elif kind == "trade" and start is not None:
            number = _id(row["trade_id"])
            if number in seen or row["side"] not in ("buy", "sell"):
                raise ValueError("Duplicate ID or unknown aggressor")
            seen.add(number)
            _quantity(row["price"])
            amount = _quantity(row["quantity"]) * (1 if row["side"] == "buy" else -1)
            age = now - _utc(row["exchange_time"]).value
            receipts.append(now)
            amounts.append(
                amount if -CLOCK_SKEW.value <= age <= MAX_AGE.value else None
            )
        else:
            raise ValueError("Unexpected flow record or trade before connection")
    if end is None:
        raise ValueError("Flow capture has no end marker")
    return _Tape(start, end, receipts, amounts)


def _flows(path, slots, valid):
    if path is None:
        return None
    rows, digest = _jsonl(path)
    if any(r["venue"] not in VENUES for r in rows):
        raise ValueError("Unknown flow venue")
    result = {}
    for source in VENUES:
        tape = _flow_tape(r for r in rows if r["venue"] == source)
        counts = Counter()
        signed = {v: [] for v in VENUES}
        for i in valid:
            state, amount = tape.value(slots[i].at)
            counts[state] += 1
            if amount is not None:
                direction = 1 if amount > 0 else -1
                for v in VENUES:
                    move = (
                        slots[i + 1].forecasts[v]["log_mid"]
                        - slots[i].forecasts[v]["log_mid"]
                    )
                    signed[v].append(BP * direction * move)
        result[source] = {
            "windows": dict(counts),
            "signed_next_move_bp": {
                v: _distribution(series) for v, series in signed.items()
            },
        }
    return {"sha256": digest, "sources": result}


def evaluate(path=BOOKS, flow=None):
    rows, digest = _jsonl(path)
    slots = list(_slots(rows))
    reasons = [_transition(a, b) for a, b in zip(slots, slots[1:])]
    valid = [i for i, reason in enumerate(reasons) if reason is None]
    pairs = list(permutations(VENUES, 2))
    return {
        "study": "BTC/USD prospective REST screen",
        "book_sha256": digest,
        "quantity_btc": 0.01,
        "scheduled": len(slots),
        "first_slot": pd.Timestamp(slots[0].at, tz="UTC").isoformat(),
        "last_slot": pd.Timestamp(slots[-1].at, tz="UTC").isoformat(),
        "missed": sum(s.missed for s in slots),
        "rejected_books": {v: sum(v in s.rejections for s in slots) for v in VENUES},
        "routes": {
            "all": _routes(slots, pairs),
            **{f"{a}->{b}": _routes(slots, [(a, b)]) for a, b in pairs},
        },
        "forecast": {
            "valid_triples": sum(bool(s.forecasts) for s in slots),
            "scored_transitions": len(valid),
            "excluded": dict(Counter(r for r in reasons if r)),
            "pooled": _scores(slots, valid, VENUES),
            **{v: _scores(slots, valid, [v]) for v in VENUES},
        },
        "exploratory": {
            "one_step": {v: _movement(slots, valid, v) for v in VENUES},
            "half_close": {v: _half_times(slots, reasons, v) for v in VENUES},
            "flow": _flows(flow, slots, valid),
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--books", type=Path, default=BOOKS)
    parser.add_argument(
        "--flow",
        type=Path,
        nargs="?",
        const=FLOW,
        help="Also analyze the separate trade capture (default simultaneous.jsonl)",
    )
    args = parser.parse_args(argv)
    if any(
        path and path.resolve() == OUTPUT.resolve() for path in (args.books, args.flow)
    ):
        parser.error("The report cannot replace an input tape")
    result = evaluate(args.books, args.flow)
    data = json.dumps(result, allow_nan=False, indent=2, sort_keys=True) + "\n"
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(data, encoding="utf-8")
    print(
        "Scored transitions", result["forecast"]["scored_transitions"], "of", SLOTS - 1
    )


if __name__ == "__main__":
    main()
