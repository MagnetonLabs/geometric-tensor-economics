# An offline example from observations to a report

The [example](../experiments/v2_example.py) generates all inputs locally. It follows the same forecasting and scoring code as the BTC/USD experiment. Its observations, clock, trade identifiers and recorded dates are artificial. This example can check the software and the path from messages to a result. It cannot reproduce a historical market event or support a claim about market behavior.

## Run in a clean checkout

Install the locked Python dependencies once. With the environment installed the commands can run offline. The default creates a temporary workspace, prints a JSON summary and removes the example. The optional `--keep` form below retains the entire run in a new directory.

~~~sh
uv sync --locked --python 3.12
parent=$(mktemp -d)
demo="$parent/example"
uv run --offline --locked python -m experiments.v2_example --keep "$demo"
book="$demo/benchmarks/v2/simulation"
raw="$demo/synthetic-fixtures"
forecasts="$raw/simulation-forecasts"
seconds=$(uv run --offline --locked python -c 'import json, sys; print(json.load(open(sys.argv[1]))["seconds"])' "$book/seal.json")
~~~

Open `$book/README.md` in a Markdown viewer. The [table generator](../experiments/v2_report.py) is the same one used for market summaries. The first line below checks the simulated report against its copied analytical code. The second verifies that the full Markdown document can be regenerated without the synthetic messages, the private-style exports or a forecasting package. Use the Python interpreter from the original checkout.

~~~sh
interpreter=$(uv run --offline --locked python -c 'import sys; print(sys.executable)')
(
  cd "$demo" || exit 1
  "$interpreter" -S -m experiments.public_check --run simulation
  "$interpreter" -S -m experiments.v2_report --run simulation --check
)
~~~

## Independent calculations

From the original checkout, the following commands read only the artificial files. The first two recount the normalized messages with standard-library Python. The third checks probabilistic forecast scores from the prediction tables. The last one starts from the delayed book frames and checks the paper ledgers.

~~~sh
uv run --offline --locked python -I -S experiments/receipt_check.py \
    "$raw/simulation_dev.jsonl.gz" "$book/development-quality.json" --limit 5400
uv run --offline --locked python -I -S experiments/receipt_check.py \
    "$raw/simulation_eval.jsonl.gz" "$book/final-quality.json" --limit "$seconds"
uv run --offline --locked python -m experiments.calibration_check \
    --report "$book/report.json" --exports "$forecasts"
uv run --offline --locked python -m experiments.execution_check \
    "$raw/simulation_eval.jsonl.gz" "$forecasts/predictions.csv" \
    "$book/report.json" --seconds "$seconds"
~~~

The [forecast check](v2-reproduce.md) runs inside scoring. The [receipt](receipt-check.md), [calibration](calibration-check.md) and [execution](execution-check.md) checks have different input boundaries. Agreement on a quiet trading path can be vacuous. The independent tests also use constructed orders, rejected observations and deliberately inconsistent ledgers.

## Scope and files

The [generator](../experiments/v2_rehearsal.py) uses seeds 7310 and 7311, a common price process with invented books, periods without observations and forced reconnects. Its purpose differs from the [planted-signal experiment](v2-synthetic.md) which has known population effects. The example applies the full duration rule to its own artificial development data. The separate short rehearsal deliberately uses a shorter calendar.

The demonstration redirects the private recording and public report directories, sets the rehearsal epoch and replaces the campaign clock and recording interface. It restores the temporary module bindings on exit. Run it as its own CLI process. The simulated dates create a known order for development, preparation, request, test and close. They give no evidence of when the software ran. Check the `SYNTHETIC_ONLY` marker and the `simulation` identifiers. Source fingerprints identify the copied analytical files. No digest certifies the data source or the operator. Numerical results can vary across runtime and linear algebra libraries.

Use a new path. Existing directories are refused, as are destinations inside the study recording and report roots. An interrupted run may leave partial example files under a requested output path. The retained folder is a verification bundle, with copies of the files needed to check public summaries. Use the original checkout for the full documentation and the independent command-line tools.
