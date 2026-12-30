# Can we form the forecasts one decision at a time?

On a replay of the development recording, 170,404 incremental forecasts agreed with the batch run to within 0.00000001 log bp. Every sign agreed. The median time to prepare the final input row and compute the 52 outputs was **12.50 ms**. The slowest row took **36.41 ms**. These measurements cover part of the delay budget at the receiver. The time an order would need to reach a venue remains unknown.

## What was timed

For each valid decision the [incremental replay](../experiments/decision_time.py) takes the current frame, adds the last quarter second of activity, screens the books, updates the history and filter, constructs the ordinary and distance inputs, applies the frozen encoders, and evaluates all 26 methods for the median and Coinbase at a five-second horizon. Both outputs for every method are available when the clock stops. This is one local process, one row per call, on an Apple M5 Max. The timing includes the overhead of constructing feature tables and checking encoder signatures. There is no discarded warm-up sample. Batch fitting and prediction have already loaded the code and models. The first single-row call in each fold counts. This test leaves cyclic garbage collection enabled. It interleaves replay and parity checks between measurements. Pauses in a measured call count even if they arise from garbage collection, the operating system or other tasks. The test does not allocate the cost among individual methods.

We ran on Darwin 27.3.0 at reduced scheduling priority (nice value 15) to leave capacity for recording. We requested one thread from each numerical library recognized by threadpoolctl. It reported one OpenMP pool with a limit of one. This does not pin a processor core or establish the thread count of undetected libraries. The [initial timing run](../benchmarks/v2/first/development-timing-pilot.json) at reduced priority gave a median of 12.56 ms and maximum of 36.77 ms. The pilot command requested reduced priority. Only the repeat logs the achieved nice level in JSON. We repeated the measurement after adding the explicit pool limit, a nonfinite input guard and runtime metadata. This second run supplies the table. The two maxima do not establish a worst-case delay.

| Duration in milliseconds | Median | 95th percentile | 99th percentile | Maximum |
|---|---:|---:|---:|---:|
| Final frame to inputs, distances and four simple forecasts | 0.48 | 0.56 | 0.75 | 0.98 |
| Encoding, prediction and assembly | 12.02 | 13.94 | 20.70 | 35.88 |
| Total for the same row | 12.50 | 14.53 | 21.31 | 36.41 |

The timer begins **after** the replay has prepared the whole-second frame. It excludes the network, decoding, ordering messages, normalizing book changes, accumulation at the preceding three quarter seconds, the work of advancing replay to the frame, training, reading future outcomes, calibration, the comparison against the batch predictions, order logic, routing and settlement. Replay uses the next receipt to know that an earlier timer can close. Only the frame containing receipts through the cutoff enters the calculation. A live service would need an independent timer and a rule for late inputs.

None of the 3,277 eligible rows took 250 ms or longer in this run. The [simulator](v2-execution.md) assumes a 250 ms delay. A local run with spare time cannot establish a live latency distribution. The clock starts too late and stops too early to test that assumption. In particular a trade already lost to network delay cannot be made available by faster inference. Use timestamps at physical receipt, normalization, forecast completion, submission and acknowledgement before making an execution claim.

## What was checked

* The development tape and original fit must match the [seal](../benchmarks/v2/first/seal.json). Each of four expanding-window fits uses strictly earlier training outcomes and must match the corresponding model and encoding fingerprints.
* The incremental path retains six consecutive sets of marks, the current activity counters and a recursive state estimate. A gap invalidates the history. It reuses the same frame parser, feature formulas and fitted forecasting code. This checks the effect of sequential processing and batch size. It cannot detect a shared formula error.
* The clock, eligibility, ordinary features and book distances agreed across all 3,600 scheduled validation seconds. A total of 323 were unavailable. On 3,277 valid rows, the largest absolute difference from a batch forecast was about 5.33 × 10⁻¹⁵ log bp. All 3,277 input-eligible seconds entered the timing and parity checks. Of those, 204 lacked a complete five-second outcome (199 interrupted and five beyond the grid). Only the other 3,073 enter the original forecast loss.
* Of 360 ten-second slots, 333 admitted a Coinbase forecast. Neither calculation crossed the fixed threshold of one spread plus 22 bp in absolute value for any method. The threshold is written directly in the [sealed evaluation](../src/gte_ade/v2/assessment.py). The tests check the equality case and both sides against that implementation and exercise nonzero intentions on artificial inputs. We checked the signed intentions independently of any fill data. The comparison requires exact equality of actions even when the forecasts differ by less than the numerical tolerance. These data cannot establish how often the implementations would agree on a nonzero order.

## Reproduce the check

The [aggregate](../benchmarks/v2/first/development-timing.json) gives the software versions, data and fit digests, denominators and elapsed times. The first command below needs the private development recording. It does not access either evaluation recording. Output times vary with software, scheduling, temperature and background load. The second command uses constructed books, missing observations, fold boundaries and an artificial clock. It runs without market access.

~~~sh
nice -n 15 uv run --locked python -m experiments.decision_time --run first
uv run --locked python -m pytest -q tests/test_decision_time.py
~~~
