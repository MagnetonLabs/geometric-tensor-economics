"""Exercise V2 from simulated event tapes through independent tests.

No network, market recordings, real clock, campaign seal or collector lifecycle.
"""

import gzip
import json
import random
import tempfile
from collections import Counter
from pathlib import Path

from experiments.v2_study import _export, _fit, digest_json, observe, verify_predictions
from gte_ade.v2 import panel, study
from gte_ade.v2.assessment import assess
from gte_ade.v2.replay import SECOND
from gte_ade.v2.stream import checksum

# No observations, calibrations or fitted parameters from the real study.
EPOCH = 1_600_000_000 * SECOND
MS = 1_000_000


def ticks(n, seed):
    """Artificial integer-price book paths. Force idle seconds and reconnects."""
    rng = random.Random(seed)
    venues = panel.VENUES
    counts = {v: Counter() for v in venues}
    ordinal = 0
    start = 10 * SECOND + 1

    def event(v, kind, when, **kwargs):
        nonlocal ordinal
        counts[v][kind] += 1
        ordinal += 1
        return (
            dict(
                venue=v,
                kind=kind,
                mono_ns=when,
                utc_ns=when + EPOCH,
                ordinal=ordinal,
                exchange_ns=None,
                seq=None,
            )
            | kwargs
        )

    for v in venues:
        yield event(v, "connected", start, pair="BTC/USD", session=1)
    mid = 50_000
    for i in range(n):
        mid += rng.randint(-7, 7)
        t = start + i * SECOND
        if i and i % 677 == 0:
            yield event("kraken", "gap", t + 1, reason="synthetic break")
            yield event(
                "kraken", "connected", t + 2, pair="BTC/USD", session=1 + i // 677
            )
        if i % 10 == 0 or i % 677 == 0:
            for v in ("coinbase", "kraken"):
                now = t + MS * 100
                yield event(
                    v,
                    "clock",
                    now,
                    exchange_ns=now + EPOCH - MS * 10,
                    source="rest_time" if v == "coinbase" else "ws_pong",
                    rtt_ns=MS * 20,
                    resolution_ns=MS if v == "coinbase" else 1000,
                )
        for j, v in enumerate(venues):
            stamp = t + (650 + 40 * j) * MS
            if i and i % 431 == 0 and v == "bitstamp":
                continue
            mark = mid + rng.randint(-4, 4)
            bid = [[str(mark - k), str(rng.randint(1, 5))] for k in range(1, 11)]
            ask = [[str(mark + k), str(rng.randint(1, 5))] for k in range(1, 11)]
            yield event(
                v,
                "book",
                stamp,
                bids=bid,
                asks=ask,
                exchange_ns=stamp + EPOCH - 48 * MS,
                snapshot=v == "bitstamp" or i == 0 or (v == "kraken" and i % 677 == 0),
                crc32=checksum(ask, bid) if v == "kraken" else None,
            )
            if rng.random() < 0.52:
                tid = counts[v]["trade"] + 1
                yield event(
                    v,
                    "trade",
                    stamp + MS,
                    price=str(mark),
                    qty="0.04",
                    exchange_ns=stamp + EPOCH - 47 * MS,
                    trade_id=str(tid),
                    side=rng.choice(("buy", "sell")),
                    seq=tid if v != "bitstamp" else None,
                )
    for v in venues:
        yield event(
            v,
            "end",
            start + n * SECOND + 300 * MS,
            reason="duration",
            counts=dict(counts[v]),
        )


def write_tape(path, n, seed):
    with (
        path.open("xb") as f,
        gzip.GzipFile(
            filename="",
            fileobj=f,
            mode="wb",
            mtime=0,
            compresslevel=1,
        ) as g,
    ):
        for e in ticks(n, seed):
            g.write((json.dumps(e, separators=(",", ":")) + "\n").encode("utf-8"))


def run():
    # A harness check only. A short synthetic test cannot satisfy market power gates.
    seconds = 1800
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        p, q = home / "a.gz", home / "b.gz"
        write_tape(p, study.DEVELOPMENT, 7310)
        x, first = observe(p, study.DEVELOPMENT)
        dev, models, state = _fit(x)
        write_tape(q, seconds, 7311)
        y, last = observe(q, seconds)
        frames, edges = study.evaluate(y, models)
        result = assess(y, dev, frames, edges, state)
        path = _export(home / "scores", frames, dev)
        verified = verify_predictions(path, result, state["winners"], seconds)
        if any(m.metadata() != state["fitted"][str(h)] for h, m in models.items()):
            raise RuntimeError("Fitted model changed")
        return dict(
            evidence="artificial pipeline rehearsal only",
            scheduled=[first["scheduled_seconds"], last["scheduled_seconds"]],
            six_marks=[a["coverage"]["six_mark_seconds"] for a in (first, last)],
            dev_digest=digest_json(state),
            evaluation_digest=digest_json(result),
            verification=verified,
        )


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, allow_nan=False))
