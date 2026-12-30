# Independent check of held-out calibration

[The calibration checker](../experiments/calibration_check.py) compares the final aggregate report against the seven private CSVs written when scoring finishes. It runs offline with Python 3.12 and NumPy. It imports no engine modules, fits no model, opens no market recording and writes no files. The check is separate from the original study. It leaves its report and seal unchanged.

## Run on a completed evaluation

Set `REPORT` to the completed `report.json` and `EXPORTS` to the private directory containing `predictions.csv` and the six `uncertainty-<target>-<horizon>.csv` files. Keep the CSVs private.

~~~sh
uv run --locked python -m experiments.calibration_check \
  --report "$REPORT" --exports "$EXPORTS"
~~~

The Python API is `check(report_path, exports_directory)` in `experiments.calibration_check`. It returns an aggregate dictionary. A successful command prints the same dictionary as JSON, including the canonical SHA-256 of the report, counts, maximum absolute numeric discrepancy and any passage tables with no evaluation observations. A mismatch stops the command with a nonzero status. The [public aggregate check](public-check.md) works without these CSVs. The [separate forecast comparison](v2-reproduce.md) addresses paired losses and inference.

## Which quantities can be recomputed?

1. **Export identity and clocks.** Hash the exact bytes parsed for each of the seven declared files. Require the separate forecast digest to agree, unique named columns, the specified targets and horizons, and consecutive seconds starting at zero within each series. A blank numeric field means missing. Reject literal infinities and NaNs. Use the full reported schedule, including interruptions and unmarked decisions.
2. **Eligibility and labels.** Use the exported one-second changes for each target, including changes before forecast eligibility. Five consecutive past increments require six valid marks. Every model must have the same forecast mask. Reconstruct the previous nonzero sign within the uninterrupted segment, resetting after missing increments. Reconcile five- and thirty-second changes with the sums over their complete one-second paths. Require common observation masks across targets and matching variation across all six panels.
3. **Point forecasts and direction.** For each of 26 models, two targets and three horizons, recompute coverage, MSE, RMSE, MAE, signed bias, hit count, ties and directional accuracy. Accuracy excludes zero predictions and zero outcomes. Errors use forecast minus outcome in log basis points.
4. **Calibration.** Treat a flat outcome as a non-event for upward probability. Recompute Brier loss, ten equal-width probability bins and their count-weighted mean absolute calibration gap. Bins include their lower endpoints and the last includes one. Reversal means a strictly opposite move relative to the prior nonzero sign. Before that sign exists, reversal probability must be missing. After a decline it equals upward probability. After a rise the two probabilities can sum to less than one because flat outcomes are possible. Check monotonicity of the available empirical residual probabilities and the fixed additive offsets of the interval endpoints. Recompute mean interval width and inclusive coverage.
5. **Regimes and first passage.** Take the reported development variation cutoff as given. Ties are in the low group. Recompute 312 regime MSEs on complete outcomes. Separately accumulate one-second changes to find the first absolute move of at least one log basis point. Classes are one second, two to five seconds, six to thirty seconds, no hit through thirty seconds, or unresolved. A gap or the end of the file before a crossing gives the unresolved class. A later gap cannot undo an earlier hit. Score all eligible decisions, including unresolved outcomes, against exported five-class probabilities. Check their normalization, constancy within regime, observed class counts and multiclass Brier loss.

The export follows the [panel calendar](../src/gte_ade/v2/panel.py). The first scheduled mark always has status `partial_initial_interval`, even with a full second of startup messages. Its forward change is unavailable. The final scheduled change is also unavailable because it requires a mark outside the grid. The extra five seconds of recording do not shift the starting index or add forecasts.

The checker requires exact counts, labels, missingness and field identities. It compares floating statistics and summed horizon changes at absolute tolerance `1e-9` and relative tolerance `1e-10`. A first-passage class disagreement fails the check even near a threshold. For an empty evaluation group, no exported forecast reveals the unused development distribution. Its reported probabilities receive only shape, range and normalization checks. The output lists these exceptions in `unverified_passage_laws`.

## Scope

Agreement establishes arithmetic consistency **given** the exports, reported schedule and reported cutoff. It cannot recover original quotes, validate clock synchronization or determine whether prices were observable by a decision time. It cannot independently estimate the cutoff, conditional counts, development residuals, interval quantiles or fitted models. The uncertainty tables identify a target and horizon through their fixed filenames and recorded hashes. They carry only a second index within the file. Coordinated changes to inputs and hashes could remain consistent. No result from this checker establishes market causality, valid bootstrap inference or profitable execution.

Run `uv run --locked python -m pytest -q tests/test_calibration_check.py` for synthetic examples, boundary cases and altered-export tests. The fixtures use generated data only.
