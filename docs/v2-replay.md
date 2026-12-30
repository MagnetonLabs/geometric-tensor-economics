# Causal replay of V2 BTC/USD recordings

Use one complete [recorder](v2-stream.md) session per replay. The replay module needs only Python's standard library. The following check runs locally against the two smoke sessions, when present.

```sh
uv run pytest tests/test_v2_replay.py
uv run python - <<'PY'
from collections import Counter
from pathlib import Path
from gte_ade.v2.replay import events, frames

for name in ("smoke-v2-20261230T0517", "smoke-v2-ack-20261230T0519"):
    path = Path("data/raw/v2") / (name + ".jsonl.gz")
    counts = Counter(e["kind"] for e in events(path))
    totals = Counter()
    for f in frames(path):
        totals["frames"] += 1
        totals["all_books"] += len(f.books) == 3
        totals["resets"] += sum(x["gaps"] for x in f.activity.values())
        a, b = (f.books.get(v) for v in ("coinbase", "kraken"))
        if a and b and a["clock_ok"] and b["clock_ok"]:
            totals["clock_pair"] += 1
            worst = max(a["max_origin_ns"] - b["min_origin_ns"],
                        b["max_origin_ns"] - a["min_origin_ns"])
            totals["within_500ms"] += worst <= 500_000_000
    print(name, sum(counts.values()), counts, totals)
PY
```

Each call to `frames(path)` is a single streaming pass with one event of lookahead. The optional call to `events(path)` above counts raw records in a separate pass. Both iterators validate the recording. **Exhaust the iterator before accepting any results.** A truncated gzip trailer, missing termination marker or incorrect final count can invalidate earlier provisional output. Never concatenate sessions. The private tapes remain outside Git. The tests construct synthetic normalized records in memory using `frames_from_events(iterable)`.

## Decision times and admissible observations

The replay validates a global ordinal sequence starting at 1 and nondecreasing integer monotonic nanoseconds. It rejects malformed market identifiers, invalid decimal levels, crossed or unordered books, incorrect snapshot order, regressing book times, invalid trade identifiers or sequences and bad checksums. Kraken requires its original depth-ten CRC32. Validation recomputes each supplied checksum on the exact decimal strings. Coinbase and Kraken trade IDs must be consecutive within the connection. Coinbase product sequences can skip. Bitstamp IDs only have to increase. Subscription acknowledgments are checked by the current recorder internally. Replay accepts both smoke formats and cannot reconstruct missing wire-level acknowledgments.

Normal completion requires one `end` per venue with reason `duration` and matching event counts. Heartbeat and probe failure counters have no corresponding rows. End records advance the observation horizon without deleting the last book. No new market records are legal once shutdown begins.

For a grid interval $h=250{,}000{,}000$ ns, frames run from $h\lceil t_1/h\rceil$ through $h\lfloor t_N/h\rfloor$. At each tick $t$ the engine includes every observation received by $t$, in file order including ties. Exchange timestamps never determine sample membership. The first interval can be partial. No frame is extrapolated beyond the final event. `Frame.mono_ns` is the decision time. `Frame.utc_ns` adds the most recent observed wall-minus-monotonic offset to that tick. A future offset change cannot alter earlier frames.

`Frame.books` maps lower-case venue names to the most recent eligible normalized book. Original decimal strings, receipt time and ordinal are retained. The dictionaries and depth arrays may be shared across ticks. Treat them as read-only. A missing or stale book has no entry. A new connection requires a snapshot. A gap or direct reconnect clears the prior top, quote and probe and increments `generation` so [paper execution](v2-execution.md) can reject a fill across the interruption. A clock probe arriving after a gap but before reconnection can seed the next session. A trade alone never reopens a book.

`Frame.activity` includes every venue each tick and covers $(t-h,t]$. It counts received `trades`, aggressor `buy_qty` and `sell_qty` in BTC, received book `updates` (including initial snapshots) and continuity resets (`gaps`). These are receipt-time observations. They can include delayed messages. Use the gap count to identify intervals containing interruptions.

For consecutive admissible top quotes $(b,x,a,y)$ with bid price and quantity followed by ask price and quantity, and previous values indexed by 0, each update adds

$$
x\mathbf{1}_{b\ge b_0}-x_0\mathbf{1}_{b\le b_0}
-y\mathbf{1}_{a\le a_0}+y_0\mathbf{1}_{a\ge a_0}
$$

to `ofi` in BTC and $10^4|\log((b+a)/(b_0+a_0))|$ to `variation` in basis points. All intermediate top changes contribute. The first top after a reset seeds both measures. Activity counters start fresh at each tick.

## Clock model and limitations

Only Coinbase REST time and Kraken WebSocket pong qualify as probes. Let $m$ be local monotonic receipt time of a probe, $R$ its round trip, $q$ its reported precision and $C$ its exchange timestamp, all in nanoseconds. For a book received at $r$ with exchange time $B$, define

$$
d=B-C,\qquad E=q+2{,}000{,}000+\left\lceil (|d|+R)/10{,}000\right\rceil.
$$

If the server sampled its time during $[m-R,m]$, the book and probe reference compatible exchange clocks, and relative timing error stays within this allowance, use

$$
[\texttt{min\_origin\_ns},\texttt{max\_origin\_ns}]
=[m-R+d-E-A,\;\min(r,m+d+E)].
$$

The allowance includes 100 ppm drift. $A$ adds 50 ms on the early side of Coinbase batch updates and zero otherwise. A batch timestamp describes a recent event in that batch. It cannot establish the individual age of every resting order. These are assumed bounds for the replay model. Neither clock agreement between matching engines and time servers nor exchange-side processing order is independently verified.

The probe must be visible when the book arrives, with $R\le500$ ms. The last usable probe expires 65 seconds after receipt. Later probes never recalculate an older book. A jump in wall-minus-monotonic offset larger than 50 ms plus 100 ppm of elapsed time invalidates all books and clocks. Probes straddling the detected jump are ignored. Fresh observations can resume without using pre-jump state.

A quote must be at most one second old using the earliest bounded origin or, when no bound exists, local receipt. An impossible interval or a quote already too old when received clears the book and breaks generation continuity, even if a replacement arrives in the same quarter. An independently measured probe can still serve subsequent updates. An expired clock, missing timestamp or absent probe gives `clock_ok=False` and null origin bounds on an otherwise fresh quote. This applies to all Bitstamp books. Receipt-only observations support forecasting. The simulator requires `clock_ok=True` plus a separate worst-case pair skew check.

## Observed smoke replay

Both local recordings on 30 December 2026 passed full gzip, order, trade, checksum and termination checks. The clock pair columns refer to Coinbase and Kraken. The 500 ms column applies the pairwise time bound only.

| UTC start label | Records | Books | Trades | Frames | Three books | Clock pair | Within 500 ms | Resets |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 05:17 | 12,639 | 9,865 | 2,764 | 243 | 237 | 237 | 213 | 0 |
| 05:19 | 12,161 | 10,147 | 2,004 | 243 | 237 | 237 | 233 | 2 |

Neither tape contained a recorder gap. In the second tape, Coinbase records 6,909 and 6,920 had worst-case ages of 1,069.83 and 1,009.86 ms at receipt. Both failed the age bound in a single interval. A later fresh quote restored visibility in that interval while the generation change preserved the break. The two smoke sessions measure data handling only. They provide no evidence about forecasting or profitability.
