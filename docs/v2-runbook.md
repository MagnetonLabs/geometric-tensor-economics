# Reproducing the information experiment

Read the [architecture](architecture.md), [V2 protocol](../experiments/v2-protocol.md), [matched design](../experiments/information-protocol.md) and [dated amendment](../experiments/v2-amendment.md). The amendment takes precedence over the initial whitening proposal. Use a checkout containing the matching version of the analytical code. All commands run from the repository root.

For the named `first` and `second` campaigns, read the [Information Quality Report](information-quality.md) and [later-window protocol](../experiments/v2-repeat.md). The two campaigns share one development sample and one fitted state. Their hard timing rules belong to this specific study. Wait until **both recordings close** before inspecting either. Each window needs its own independent input checks. Keep the windows, report files and simulated accounts separate.

## Which run answers which question?

| Question | Command | Input |
|---|---|---|
| How do I inspect a campaign without exchange access? | [Offline example](offline-example.md) using `uv run --locked python -m experiments.v2_example --keep NEWPATH` | Generated development, evaluation and export files |
| Can the pipeline run end to end? | `uv run --locked python -m experiments.v2_rehearsal` | Generated messages on two artificial clocks |
| Can the estimator recognize a constructed effect and its negative controls? | `uv run --locked python -m experiments.v2_synthetic` | [Constructed pulse experiments](v2-synthetic.md), updates the local synthetic report |
| Do the reported summaries agree with each other and with the checked-out sources? | `uv run --locked python -m experiments.public_check --run first` | Completed [aggregate evidence](public-check.md) only |
| Can the losses be reconstructed without refitting? | [Independent calculation](v2-reproduce.md) | Private forecast rows and sealed winners |
| Can calibration, timing classes and balances be reconstructed? | [Calibration](calibration-check.md) and [paper execution](execution-check.md) | Private exports and evaluation recording |
| Can every forecast and the evaluation be reproduced? | `uv run --locked python -m experiments.v2_study reproduce --run first` | Both original recordings, matching runtime and completed report |
| Will this result repeat? | Collect a new campaign below | A different market interval |

Reconstructing the statistics, refitting and testing at a new time are distinct operations. Price messages and private forecasts are excluded from the public repository. Digest matching does not restore access. Synthetic checks cannot demonstrate market predictability. A new recording cannot reproduce the original market session exactly.

## Offline first

~~~sh
uv sync --locked --python 3.12
uv run --locked python -m gte_ade.data.registry --check
uv run --locked ruff check src tests experiments dashboard
uv run --locked python -m pytest -q
uv run --locked python -m experiments.v2_rehearsal
~~~

The [separate receipt checker](receipt-check.md) reconstructs the input quality report with the standard library alone. It counts messages, identities, clock bounds and gaps directly from normalized local observations.

The rehearsal uses 5,400 development and 1,800 artificial evaluation seconds. It checks the matched models, private export and separate arithmetic without a market connection. The [campaign test](../tests/test_v2_campaign.py) also shortens a simulated campaign, drives the recording interface with a fixture and exercises failure recovery. Neither changes the duration rule for a real recording.

## Collect a new campaign

The next commands use public WebSockets and a public clock endpoint. Use only on a host and connection where you have permission to collect those feeds. No API key is needed. Keep the machine awake, ensure adequate disk space and keep the Python and numerical runtime fixed. The exchange histories and timestamps are private working data. For each run use unused filenames. Replace `trial01` below with a new label. Use at most 60 characters for this example so the appended suffixes fit. The study commands restrict each complete name to at most 66 ASCII letters, numbers, hyphens or underscores, with an alphanumeric first character.

~~~sh
run=trial01
dev="${run}_dev"
final="${run}_final"
uv run --locked python -m gte_ade.v2.stream --name "$dev" --seconds 5405
uv run --locked python -m gte_ade.v2.quality "data/raw/v2/$dev.jsonl.gz" --limit 5400
~~~

Inspect the [quality report](v2-quality.md) first. Review source events, duplicate or conflicting trade IDs, clock probes, resets, book ages, lost history and available paths. Do not impute a missing second. A complete gzip file does not establish that every source message was received. Five extra seconds in a new recording allow setup and closure. Only the first 5,400 scheduled seconds enter development. The original development recorder ran for 5,400 seconds. The replay requires the entire decision grid and verifies the entire container, including any suffix.

~~~sh
uv run --locked python -m experiments.v2_study prepare --run "$run" \
  --development "$dev" --final "$final" \
  --development-recorder src/gte_ade/v2/stream.py
~~~

Preparation checks the tape, compares two coverage calculations, runs the fixed folds and writes `development-quality.json`, `development.json` and `seal.json` under `benchmarks/v2/$run/`. The seal includes the duration, data identity, analytical source and dependency digests, runtime versions, ordinary winners and fitted-state fingerprints. It is a consistency record. For an external timestamp, preserve it in separately witnessed history before evaluation. Store the actual collector file at capture time if it differs from the intended analysis version. The optional recorder digest fingerprints the file supplied by the operator. The study cannot prove which executable produced an archive.

A two-to-twelve-hour final duration follows the fixed [power rule](v2-statistics.md), independently of the signs of the observed gains. The ceiling can leave the test underpowered. Do not alter inputs, choose a new learner, change duration, inspect interim performance or splice recordings.

~~~sh
uv run --locked python -I -S experiments/receipt_check.py "data/raw/v2/$dev.jsonl.gz" \
  "benchmarks/v2/$run/development-quality.json" --limit 5400
uv run --locked python -m experiments.v2_study collect --run "$run"
~~~

For an independent single-window campaign, first compare the two quality calculations on the closed evaluation recording. For a multi-window design obey the timing and inspection restrictions for the whole study before running this step.

~~~sh
set -e
scratch=$(mktemp -d)
tape="data/raw/v2/$final.jsonl.gz"
out="benchmarks/v2/$run"
seconds=$(uv run --locked python -c 'import json, sys; print(json.load(open(sys.argv[1]))["seconds"])' "$out/seal.json")
uv run --locked python -m gte_ade.v2.quality "$tape" --limit "$seconds" > "$scratch/quality.json"
uv run --locked python -I -S experiments/receipt_check.py "$tape" "$scratch/quality.json" --limit "$seconds"
~~~

Stop if the file, clock, coverage or identity checks fail. Review the [quality fields](v2-quality.md), including the trade identity counts. Preserve all evidence even on failure. Scoring checks the mandatory conditions again.

~~~sh
uv run --locked python -m experiments.v2_study score --run "$run"
cmp "$scratch/quality.json" "$out/final-quality.json"
uv run --locked python -I -S experiments/receipt_check.py "data/raw/v2/$final.jsonl.gz" \
  "benchmarks/v2/$run/final-quality.json" --limit "$seconds"
uv run --locked python -m experiments.v2_study reproduce --run "$run"
uv run --locked python -m experiments.public_check --run "$run"
exports="data/raw/v2/$run-forecasts"
uv run --locked python -m experiments.calibration_check --report "$out/report.json" --exports "$exports"
uv run --locked python -m experiments.execution_check "$tape" "$exports/predictions.csv" "$out/report.json" --seconds "$seconds"
uv run --locked python -m experiments.measurement --run "$run" --phase evaluation > "$scratch/measurement.json"
uv run --locked python -m experiments.v2_report --run "$run" > "$scratch/README.md"
~~~

The [measurement summary](../experiments/measurement.py) counts interrupted histories, target availability and execution thresholds. It is a descriptive diagnostic. The tables in the scratch directory can be compared with a released version using the [public checks](public-check.md).

Collection writes a request before receiving the first event and a recording receipt after the new file closes. Five additional seconds are reserved for the collector. Scoring and reproduction rebuild the development state in memory. No serialized model is loaded. Replay verifies chronology, file digests, the common masks, unchanged fitted state and the exported loss tables. The final files include `final-quality.json` and `report.json`. Per-decision exports remain in `data/raw/v2/` in a private directory named after the run with the suffix `-forecasts`. Use the [dashboard](../dashboard/information.py) to read the default campaign. The benchmark CLI is independent of the dashboard.

### Failure and evidence handling

* Preserve the original file and any reports, even if validation fails. A damaged recording is a failed campaign. Use a new run and a new prospective recording after explaining the issue. Never fill an outage from a later HTTP snapshot.
* If the scoring process was interrupted before committing the report, rerun `score` only with unchanged files. Existing quality records and any completed private exports must agree exactly. A completed report is read through `reproduce`. A mismatch requires investigation, including numerical libraries, architecture and runtime. Do not overwrite the seal to bypass a difference.
* A no-trade outcome, an inconclusive forecast and a broken dataset have different meanings. An unfilled entry can have zero cash flow. An unresolved position withholds dependent totals. Check the fee, size, two clocks and actual attempts before quoting a result. The engine never sends an order.

## Exact first-run collector

The first development session began before additional decimal-format and subscription-acknowledgement guards were installed. To recover the collector source for inspection without modifying the locked code, run

~~~sh
tmp=$(mktemp -d)
patch -s -o "$tmp/development-stream.py" src/gte_ade/v2/stream.py < experiments/recorders/first-development.patch
shasum -a 256 "$tmp/development-stream.py"
~~~

Compare with `development_recorder_sha256` in the first seal. The patch describes that earlier version only. Use the current validated recorder for new sessions. Both versions retain normalized events. Wire messages discarded before normalization and unrecorded acknowledgements cannot be recovered.
