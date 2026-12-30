# Reconstructing the V2 forecast comparisons

[The reconstruction script](../experiments/v2_reproduce.py) reads a private table of frozen forecasts and subsequent observations. It recomputes the 78 mean squared errors and the 18 paired comparisons in the [decision protocol](../experiments/v2-protocol.md). It imports only the Python standard library and NumPy. It never fits a model or opens a market recording.

## Inputs

Supply one CSV row per scheduled second, target and horizon, including outages and setup. The six series must each contain exactly the same consecutive integer seconds starting at zero. Row order is immaterial. A blank numeric field means unavailable. Write finite binary64 numbers at round-trip precision. A literal NaN, infinity, missing row, duplicated key or nonzero no-change forecast fails the check.

| Columns | Values |
|---|---|
| `second` | Zero-based integer on the final session clock |
| `target` | `consensus` or `coinbase` |
| `horizon` | Integer seconds, one of 1, 5 or 30 |
| `y` | Future log price change in bp, always blank on the last horizon-length suffix |
| `linear`, `boost`, `zero`, `var`, `lead_lag`, `imbalance`, `raw_spread`, `volume`, `kalman` | Ordinary forecasts in bp |
| `geometry`, `tensor`, `gte`, `boost_gte` | Augmented forecasts in bp |

The second input is a JSON object mapping each of the three horizon strings to an ordinary model name. Copy it from the previously frozen development comparison. Choosing these names on the final data would invalidate the competitive benchmark. The script checks the candidate names but cannot tell when they were chosen.

## Running the check

Keep the prediction CSV and development file private. In the shell example the variables point to that CSV and a file containing only the three-entry JSON object.

~~~sh
uv run --locked python -m experiments.v2_reproduce "$PREDICTIONS_CSV" \
  --winners "$(cat "$DEVELOPMENT_WINNERS_JSON")" --block 120
~~~

Repeat with 60 and 300 for sensitivity. The output contains aggregate JSON only. The same calculation is available in Python.

~~~python
from experiments.v2_reproduce import reconstruct

check = reconstruct(path, development_winners)
five_second_score = check["scores"]["consensus"]["5"]["gte"]
five_second_tensor = check["contrasts"]["5_tensor"]
~~~

## What must agree

- Within each target and horizon, use only rows with the outcome and all thirteen forecasts. The `clock` section counts scheduled rows, marked outcomes, complete forecast vectors, partially populated forecast vectors and matched rows. The `scores` section gives the matched count and MSE in squared basis points for every model.
- The six consensus comparisons at each horizon have suffixes `combined`, `tensor`, `geometry`, `trees`, `zero` and `winner`. The tensor contrast uses ridge with geometry as control. The geometry contrast uses ridge with tensor terms as control. The tree contrast adds both blocks to ordinary trees. Each reported mean subtracts candidate squared error from control squared error on matched seconds.
- [The statistical specification](v2-statistics.md) defines the percentile limits, centered two-sided p-values, treatment of numerical ties, inference exclusions and Holm correction. This implementation sums losses with `math.fsum` and computes circular block sums and counts by direct convolution. It draws 4,999 shared rows of uniformly distributed starts with the NumPy default generator seeded at 1729. The last sampled block is truncated to the scheduled duration. Missing seconds remain in the timeline. Repeated and untestable contrasts retain places in the 18-member family.

Compare counts, statuses and eligibility decisions exactly. Compare numeric means and interval endpoints at a declared tolerance since arithmetic order can change their last bits. Check raw and adjusted p-values separately and investigate any difference in tail counts. Numerically unstable boundary cases deserve explicit reporting.

## Isolating the effect of richer market data

For the [information comparison](../experiments/information-protocol.md) and its [pre-scoring amendment](../experiments/v2-amendment.md), add the following forecast columns to the same CSV.

| Columns | Forecast inputs |
|---|---|
| `A`, `B` | Prices alone, first with ordinary ridge and then with the specified encoding |
| `C`, `D` | Prices and richer observations, with those same two procedures |
| `prices_depth`, `prices_depth_quotes` | Add depth, then quote dynamics, to prices |
| `without_depth`, `without_quotes`, `without_trades` | Omit one non-price group at a time |
| `without_coinbase`, `without_kraken`, `without_bitstamp` | Omit one venue's non-price fields while retaining prices |
| `product` | C with the three simple pairwise products |

Add `--information` to the command above or call the separate Python function.

~~~python
from experiments.v2_reproduce import reconstruct_information

info = reconstruct_information(path, development_winners, block=120)
rich_score = info["scores"]["consensus"]["5"]["D"]
rich_in_family = info["contrasts"]["representation_rich"]
rich_joint = info["joint"]["representation_rich"]
~~~

The extended check takes the intersection over all 26 predictions and the marked outcome for each target and horizon. Its `scores` cover the thirteen additional columns. Compare the two checks' matched counts and inspect any `clock.partial` rows before interpreting results. A shared input schedule should give identical coverage.

For the five-second consensus target, write $L_i$ for the squared error of cell $i$ on each eligible second.

| Key | Paired difference |
|---|---|
| `data_simple` | $L_A-L_C$ |
| `data_advanced` | $L_B-L_D$ |
| `representation_prices` | $L_A-L_B$ |
| `representation_rich` | $L_C-L_D$ |
| `interaction` | $(L_C-L_D)-(L_A-L_B)$ |

The `contrasts` section adjusts the five tests together. The `joint` section adjusts those same five and the original eighteen together. All use common bootstrap starts, so each effect retains the same raw p-value and interval across the two corrections. A positive interaction means the estimated representation gain is larger with the richer inputs. It can occur even if both gains are negative. Check the two gains directly and use the combined correction for attribution.

## Scope and tests

Agreement checks the calculation from the forecast export onward. A common upstream error in prices, labels, clocks, splits, model fitting or sample selection could still appear in both analyses. In particular, a uniformly shortened calendar cannot be detected from six equally shortened series. Compare the scheduled count with the original recording independently. The script makes no claim about executable returns.

~~~sh
uv run --locked python -m pytest -q tests/test_v2_reproduce.py
~~~

The tests use constructed prediction panels only. They include a direct index-by-index bootstrap calculation, nondivisible block lengths, exact two-sided ties, unavailable outcomes, sparse blocks, the family correction and malformed input checks.
