# Independent receipt reconciliation

[receipt_check.py](../experiments/receipt_check.py) checks a closed V2 BTC/USD normalized gzip recording against one saved schema 1 quality report. It has no imports from GTE, no network path and no forecast or execution logic. It reconstructs the one-second calendar directly from receipt order. This gives a second calculation of the reported input availability without going through the study's quarter-second replay frames.

## Run locally

Use a Python 3.12 or 3.13 interpreter from the repository root. Give the checker the same calendar limit used for the archived report. For uncapped reports omit the option. The checker never infers the limit from the report. Both forms read through all end markers and the gzip trailer, even when only a short calendar was scored.

~~~sh
python -I -S experiments/receipt_check.py "$TAPE" "$QUALITY_JSON"
python -I -S experiments/receipt_check.py "$TAPE" "$CAPPED_QUALITY_JSON" --limit 30
~~~

A successful comparison prints a compact JSON receipt with the tape digest, leaf count, record count and joint coverage. A missing or additional field, different type or value, malformed recording or failed integrity check gives a nonzero exit status. Keep the original report for comparison. Regenerating it from the same input tests agreement between implementations and cannot detect replacement of both artifacts.

For a reproducible local implementation check with a private closed smoke tape, use a temporary file for the reference. Only the first command inside the loop invokes the production quality module. The independent checker runs with site packages disabled.

~~~sh
set -e
scratch=$(mktemp -d)
for tape in data/raw/v2/smoke-v2*.jsonl.gz
do
    uv run --locked python -m gte_ade.v2.quality "$tape" > "$scratch/smoke-quality.json"
    uv run --locked python -I -S experiments/receipt_check.py "$tape" "$scratch/smoke-quality.json"
done
uv run --locked pytest -q tests/test_receipt_check.py
~~~

The tests use synthetic receipts only and can run without the smoke recordings.

## What gets checked

* The compressed bytes determine SHA-256 and size. The reader checks file metadata before and after decoding and rejects repeated JSON keys and non-finite numeric constants. It verifies ordinals, nondecreasing monotonic time, venue and session rules, terminal causes and message totals. A two-day span guard prevents corrupted timestamps from allocating an enormous grid. The recorder accepts at most one requested day.
* Each displayed book has ten ordered levels per side and positive prices and quantities. The reader recomputes Kraken checksums from the decimal strings. It compares all twenty pairs numerically for top, depth-only and unchanged views. An exact repeated payload also requires identical strings, checksum, snapshot flag and exchange time. Changed views at the same timestamp count separately.
* Within a connection Coinbase and Kraken require consecutive trade IDs. Bitstamp allows increasing IDs with gaps. The reader checks venue-specific sequence rules. It keys the first trade by venue and numeric ID across reconnects and compares the original exchange time, side, price, quantity and sequence on reuse. It reports repeat identities, conflicts, adjacent identical prints and BTC volume by side and first occurrence. A temporary SQLite index stores only digests. Identical prints with different IDs can be separate fills.
* Timing summaries include ties, missing and regressing source timestamps, receipt interarrival, apparent lag, probe usability, age estimates and clock jumps. Counts, sums and extrema use integer nanoseconds. Quantiles use nearest ranks from durations rounded toward zero to ten significant binary digits and clipped to the observed range. Outage durations use exact whole seconds.
* The calendar admits all ties on the boundary and excludes later receipts. The UTC offset comes from the last receipt through the tick. A gap, reconnection while connected, invalid bounded book or wall-clock jump invalidates that second, even if the book recovers immediately. The first scheduled second is partial. At a valid tick the latest visible receipt is at most one second old, any available oldest age is at most one second, and the exchange stamp lies within two seconds of local UTC. Six-mark counts require six consecutive valid ticks, including the current tick. The checker compares per-venue and joint coverage, failure causes, use-time ages, outage durations and all source score numerators, denominators and fractions.

For probe timing, let `u` be elapsed monotonic time since probe receipt, `d` the exchange stamp minus the probe's exchange time and `r` the probe round trip. The center age is `u - d`. Error allowance is 2 ms plus timestamp resolution and 100 ppm of `abs(d) + r`, rounded upward to nanoseconds. Subtract the allowance and clip at zero for the youngest age. Add the allowance, round trip and a 50 ms Coinbase batch allowance for non-snapshot book updates to obtain the oldest age. The reader rejects impossible intervals and marks over-age books as breaks. Probe round trips above 500 ms and probes more than 65 seconds old cannot establish an age bound. An accepted quote can therefore have unknown origin age, especially on Bitstamp. No jointly bounded age can be inferred from two probed venues alone.

## Scope of the smoke check

On December 30, 2026 the two short closed smoke tapes agreed with separately generated quality reports on every field. Each tape was also checked with a 30-second calendar cap. The table gives joint coverage. Varying leaf counts reflect observed cause keys.

| UTC recording label | Records | Calendar | Valid seconds | Six-mark seconds | Fields matched |
|---|---:|---:|---:|---:|---:|
| 05:17 | 12,639 | 60 | 59 | 54 | 582 |
| 05:19 ack | 12,161 | 61 | 59 | 49 | 584 |
| 05:17 | 12,639 | 30 | 29 | 24 | 582 |
| 05:19 ack | 12,161 | 30 | 29 | 24 | 582 |

No development or holdout tapes were opened for this check. Agreement means the two calculations produced the same aggregates under the same conventions. An accurate recount can still describe an unusable feed. Neither implementation can recover missing wire messages or deleted intrabatch changes from normalized views. Heartbeat and clock-failure counts come from the recorder's terminal counters. No continuous book sequence or independent origin timestamp exists for every source. The report omits individual tick masks, so compensating differences can evade aggregate comparisons. The check establishes neither the quality of a forecast nor the economic value of any source.
