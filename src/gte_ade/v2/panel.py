"""One row for every local second, including gaps. No backfill or resampling by exchange time."""

from collections import Counter
from dataclasses import dataclass
from itertools import combinations
from math import log

import numpy as np
import pandas as pd
from scipy.stats import wasserstein_distance

from .execution import FEES, Arbitrage, directional
from .replay import SECOND, STEP_NS, frames

VENUES = ("coinbase", "kraken", "bitstamp")
HORIZONS = (1, 5, 30)
TARGETS = ("consensus", "coinbase")


def _sides(book):
    bids, asks = (np.asarray(book[key][:10], float) for key in ("bids", "asks"))
    mid = (bids[0, 0] + asks[0, 0]) * 0.5
    return mid, bids, asks


def _features(books, activity, now):
    raw, positions, shape = {}, [], []
    for j, venue in enumerate(VENUES):
        b = books[venue]
        mid, bids, asks = _sides(b)
        positions.append(1e4 * log(mid))
        a = activity[venue]
        bid = np.cumsum(bids[:, 1])
        ask = np.cumsum(asks[:, 1])
        raw[f"spread{j}"] = 1e4 * (asks[0, 0] - bids[0, 0]) / mid
        for k, ix in (("best", 0), ("imb", 4), ("deep", 9)):
            raw[f"{k}{j}"] = (bid[ix] - ask[ix]) / (bid[ix] + ask[ix])
        depth = bid[4] + ask[4]
        raw[f"log_depth{j}"] = log(depth)
        raw[f"log_top{j}"] = log(bid[0] + ask[0])
        raw[f"age{j}"] = (now - b["mono_ns"]) / SECOND
        raw[f"offset{j}"] = (b["utc_ns"] - b["exchange_ns"]) / SECOND
        for field in ("updates", "trades", "variation", "ofi", "buy_qty", "sell_qty"):
            raw[f"{field}{j}"] = a[field]
        pressure = (a["ofi"] + a["buy_qty"] - a["sell_qty"]) / depth
        raw[f"pressure{j}"] = np.arcsinh(pressure)
        raw[f"symbol{j}"] = 2 if pressure > 0.1 else (0 if pressure < -0.1 else 1)
        profile = []
        for side, levels in enumerate((bids, asks)):
            offset = 1e4 * np.abs(levels[:, 0] / mid - 1)
            mass = levels[:, 1]
            profile.append((offset, mass))
            # Supply distributional summaries to the ordinary competitors too.
            mean = np.average(offset, weights=mass)
            raw[f"radius{side}_{j}"] = mean
            raw[f"dispersion{side}_{j}"] = np.sqrt(
                np.average((offset - mean) ** 2, weights=mass)
            )
        shape.append(profile)
    w = {}
    for a, b in combinations(range(3), 2):
        for k in (0, 1):
            u, uw = shape[a][k]
            v, vw = shape[b][k]
            w[f"w{k}_{a}_{b}"] = wasserstein_distance(u, v, uw, vw)
    return raw, positions, w


def _kalman(mid):
    """Causal random walk in log bp, Q=1 bp²/s, R=1 bp², reset on missing."""
    out = np.full(len(mid), np.nan)
    x, variance = np.nan, 1.0
    for t, m in enumerate(mid):
        if not np.isfinite(m):
            x = np.nan
            continue
        if np.isnan(x):
            x, variance = m, 1.0
        else:
            gain = (variance + 1) / (variance + 2)
            x += gain * (m - x)
            variance = gain
        out[t] = x
    return out


def _last_move(x):
    signed = np.zeros(len(x), dtype=float)
    for t in range(1, len(x)):
        change = x[t] - x[t - 1]
        if np.isfinite(change):
            signed[t] = np.sign(change) if change else signed[t - 1]
    return signed


@dataclass
class Panel:
    base: pd.DataFrame
    distances: pd.DataFrame
    levels: np.ndarray
    clocks: pd.DataFrame
    arbitrage: dict
    slots: dict
    quality: dict

    def __len__(self):
        return len(self.clocks)

    def reference(self, target):
        if target not in TARGETS:
            raise ValueError("Invalid target")
        return (
            np.median(self.levels, axis=1)
            if target == "consensus"
            else self.levels[:, 0]
        )

    def moves(self, target):
        return _last_move(self.reference(target))

    def simple(self, target):
        mid = self.reference(target)
        # Exclude the directional target venue. For the consensus use the
        # mean outside pair relative to the middle (lowest and highest mark).
        others = (
            np.mean(self.levels[:, 1:], axis=1)
            if target == "coinbase"
            else (self.levels.min(1) + self.levels.max(1)) * 0.5
        )
        size = np.exp(self.base[[f"log_depth{i}" for i in range(3)]].to_numpy())
        volume = (self.levels * size).sum(axis=1) / size.sum(axis=1)
        center = np.median(self.levels, axis=1)
        return dict(
            zero=np.zeros(len(self)),
            raw_spread=others - mid,
            volume=volume - mid,
            kalman=_kalman(center) - mid,
        )

    def changes(self, h):
        if not isinstance(h, int) or not 0 < h < len(self):
            raise ValueError("Invalid horizon")
        result = np.full_like(self.levels, np.nan)
        segments = self.clocks["segment"].to_numpy()
        keep = segments[h:] == segments[:-h]
        result[:-h][keep] = (self.levels[h:] - self.levels[:-h])[keep]
        return result

    def outcome(self, target, h):
        changes = self.changes(h)
        if target == "coinbase":
            return changes[:, 0]
        x = self.reference(target)
        y = np.full(len(self), np.nan)
        y[:-h] = x[h:] - x[:-h]
        y[~np.isfinite(changes).all(axis=1)] = np.nan
        return y

    def first_passage(self, target, threshold=1.0):
        """First one-second crossing of an absolute move in bp. Require the observed prefix."""
        x = self.reference(target)
        classes = np.full(len(x), np.nan)
        alive = np.isfinite(x)
        for h in range(1, 31):
            if h >= len(x):
                alive[:] = False
                break
            alive[-h:] = False
            y = np.roll(x, -h)
            alive &= np.isfinite(y)
            hit = alive & (np.abs(y - x) >= threshold)
            classes[hit] = 0 if h == 1 else (1 if h <= 5 else 2)
            alive[hit] = False
        classes[alive] = 3
        return classes


def _current(frame):
    return {
        v: b
        for v, b in frame.books.items()
        if b.get("exchange_ns") is not None
        and abs(b["exchange_ns"] - frame.utc_ns) <= 2 * SECOND
        and 0 <= frame.mono_ns - b["mono_ns"] <= SECOND
    }


def from_frames(source, limit=None):
    """Exhaust the replay, keeping at most limit scheduled seconds plus order timers."""
    rows, prices, water, clocks = [], [], [], []
    arb = {str(f): Arbitrage(fee_bp=f) for f in FEES}
    slots, pending = {}, {}
    activity = {v: Counter() for v in VENUES}
    totals = {v: Counter() for v in VENUES}
    ticks = Counter()
    segment, count, previous = 0, 0, None
    for frame in source:
        now = frame.mono_ns
        if previous is not None and now - previous != STEP_NS:
            raise ValueError("Missing or unordered replay timer")
        previous = now
        books = _current(frame)
        for sim in arb.values():
            if sim.due_ns is not None:
                sim.settle(now, books)
        for t, (start, decision, entry) in list(pending.items()):
            if now == start + STEP_NS:
                pending[t] = (start, decision, books.get("coinbase"))
            if now == start + 5 * SECOND + STEP_NS:
                slots[t] = _slot(start, decision, entry, books.get("coinbase"))
                del pending[t]
        if limit is not None and len(rows) >= limit:
            continue
        count += 1
        for venue in VENUES:
            activity[venue].update(frame.activity[venue])
            totals[venue].update(frame.activity[venue])
        if now % SECOND:
            continue
        i = len(rows)
        if i % 10 == 0:
            pending[i] = (now, books.get("coinbase"), None)
        for sim in arb.values():
            sim.check(now, books)
        gaps = sum(x["gaps"] for x in activity.values())
        if not i or count != 4:
            reason = "partial_initial_interval"
        elif gaps:
            reason = "integrity_gap"
        elif any(v not in frame.books for v in VENUES):
            reason = "missing_or_stale"
        elif len(books) != 3:
            reason = "exchange_stamp"
        elif any(len(b[k]) < 10 for b in books.values() for k in ("bids", "asks")):
            reason = "shallow_book"
        else:
            reason = "ok"
        ticks[reason] += 1
        if reason != "ok":
            segment += 1
            raw, level, distance = {}, [np.nan] * 3, {}
        else:
            raw, level, distance = _features(books, activity, now)
        rows.append(raw)
        prices.append(level)
        water.append(distance)
        clocks.append(
            {
                "mono_ns": now,
                "utc_ns": frame.utc_ns,
                "segment": segment,
                "status": reason,
            }
        )
        activity = {v: Counter() for v in VENUES}
        count = 0
    for t, (start, decision, entry) in pending.items():
        slots[t] = _slot(start, decision, entry, None)
    if not ticks["ok"]:
        raise ValueError("No valid three-venue observation")
    levels = np.array(prices)
    raw = pd.DataFrame(rows)
    distances = pd.DataFrame(water)
    center = np.median(levels, axis=1)
    for j in range(3):
        raw[f"deviation{j}"] = levels[:, j] - center
        delta = pd.Series(levels[:, j]).diff()
        for lag in range(5):
            raw[f"r{j}_{lag}"] = delta.shift(lag)
        raw[f"context{j}"] = (raw[f"imb{j}"] >= 0).astype(int) * 3 + np.sign(delta) + 1
    eligible = np.isfinite(raw).all(axis=1) & np.isfinite(distances).all(axis=1)
    raw.loc[~eligible, :] = np.nan
    distances.loc[~eligible, :] = np.nan
    x = pd.DataFrame(clocks)
    quality = dict(
        scheduled=len(raw),
        observations=int(eligible.sum()),
        status=dict(ticks),
        activity={v: dict(a) for v, a in totals.items()},
        start_utc_ns=int(x.utc_ns.iloc[0]),
        end_utc_ns=int(x.utc_ns.iloc[-1]),
    )
    return Panel(
        raw,
        distances,
        levels,
        x,
        {f: s.summary() for f, s in arb.items()},
        slots,
        quality,
    )


def _slot(start, decision, entry, exit_):
    """Precompute both fills outside the feature matrix. Never filter forecasts by fills."""
    return {
        s: directional(s, start, 5 * SECOND, decision, entry, exit_) for s in (-1, 1)
    }


def replay(path, limit=None):
    return from_frames(frames(path), limit)
