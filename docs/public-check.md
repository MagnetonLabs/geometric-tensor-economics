# Check a published V2 result without private data

The [public checker](../experiments/public_check.py) compares the released code and protocol files with their recorded SHA-256 digests and recomputes arithmetic that follows from the published summaries. It reads no exchange messages, forecast rows, order credentials or network services. A result of `consistent` can accompany a failed scientific test.

## Run

Use the checkout corresponding to the result. From its root, for a completed campaign named `first`, run

~~~sh
uv run --locked python -m experiments.public_check --run first
~~~

For an offline system with Python 3.12 or 3.13 already available, the standard library is sufficient.

~~~sh
python3 -m experiments.public_check --run first
~~~

The command writes a JSON summary to standard output. It exits with a nonzero status if a required file is absent, the source tree differs from the sealed version, or a check fails. A campaign in preparation cannot pass. The checker never modifies a report.

With a trusted digest of the completed report, append `--expect-report-sha256 "$EXPECTED_DIGEST"`. This optional value is the SHA-256 of the parsed report reserialized with Python's `json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)` in UTF-8. It differs from the digest of the indented file. The same canonical encoding applies to the links among reports. Code and protocol digests use file bytes, including line endings.

## Compare both periods

The [later-window protocol](../experiments/v2-repeat.md) commits to one primary evaluation and one descriptive stress test. The first command below only verifies consistency among the first request, two seals and method commitment. It can run before any evaluation result exists. The remaining commands require completed reports and a regenerated Markdown table for each period.

~~~sh
python3 -m experiments.v2_repeat --design-only
python3 -m experiments.v2_report --run first --check
python3 -m experiments.v2_report --run second --check
python3 -m experiments.v2_repeat
~~~

For each window, `v2_report --check` runs the aggregate checks and compares every byte of the generated Markdown with its published version. The final command checks both aggregate bundles, their common development state, chronology and nonoverlap. It reports any delay, the five signed comparisons, near-boundary Monte Carlo results and the separate decision criteria. Pass `--expect-first` and `--expect-second` with independently recorded canonical report hashes to pin them. A second favorable result cannot repair a failed first test. The comparison has no pooled score.

The [offline walkthrough](offline-example.md) illustrates the checks for one artificial campaign including private-style inputs. The [calibration](calibration-check.md) and [execution](execution-check.md) checks on market recordings need data outside the public release.

## What the check covers

The required public files live together in `benchmarks/v2/<run>/`.

| Files | Checks |
|---|---|
| `development-quality.json`, `development.json` | Scheduled seconds, counts by venue, valid marks, six-mark setup, model and encoding metadata, four fold boundaries, count-weighted pooled losses, fixed ordinary winners and the duration implied by the reported planning inputs |
| `seal.json` | Exact analytical file list and byte digests, Python and dependency metadata, canonical development summaries, calibration and fitted metadata, winners and duration |
| `request.json`, `recorded.json` | Recording request linked to the seal, receipt linked to both, distinct recording names and digests, and ordering of reported times |
| `final-quality.json`, `report.json` | Receipt and quality links, scheduled and matched counts, the seven forecast export digest fields, 26 models on two targets at three horizons, regime-weighted losses, calibration-bin arithmetic, timing-class Brier scores and selected simulation ledger identities |

The seven recorded package names must match the study's runtime manifest. Each recorded version must occur for that package in the sealed `uv.lock`. This consistency test does not resolve platform markers or attest which binaries were installed. The hash for `predictions.csv` must agree with the report's separate forecast hash. The other six digests refer to private uncertainty forecasts, one per target and horizon.

The checker rejects a missing-data category that could overwrite the valid count. For both directional trades and matched arbitrage, an unresolved settlement requires a null net result. Closed arbitrage profit must still be numeric. A Boolean cannot stand in for a dollar amount.

The checker derives mean paired differences from common-sample MSEs. It checks the five [information effects](../experiments/information-protocol.md), including both ways to compute the interaction and the decomposition of the A-to-D improvement. It also checks the liquidity, quoting, trade, venue-omission and simple-product differences.

For blocks of 60, 120 and 300 seconds, the checker recomputes the Holm adjustments from the **reported** raw p-values for the 18, five and combined 23 comparisons. It checks the bootstrap probability grid, signs, inference statuses, pointwise interval ordering and consistency between families. It applies the five-second decision rules from the [protocol](../experiments/v2-protocol.md) and [amendment](../experiments/v2-amendment.md). Untestable comparisons retain their places in each family. An empty sample has a null MSE. A measured zero remains zero. An unresolved position withholds total directional cash differences involving that strategy.

Floating-point arithmetic generally uses absolute tolerance `1e-9` and relative tolerance `1e-10`. The two reported tolerances themselves, counts, decision flags, digest strings and reconstructed Holm values require exact equality. The checker accepts a different local Python patch version because it never reconstructs fitted parameters.

## Limits of the evidence

The digest chain establishes internal consistency. It cannot authenticate the author, date of a recording, or the order in which an analyst actually inspected files. A coordinated rewrite of the files and their digest fields could remain internally consistent. A separately authenticated report digest permits a stronger comparison.

Reported private input, model, calibration and forecast digests are opaque references. The checker does not establish message freshness, timestamp accuracy, absence of leakage, correct fitting, the resampling distribution, raw p-values, statistical power, receipt of a news event, or actual fills. Consistent sample counts cannot prove equality of the underlying masks. The [separate loss reconstruction](v2-reproduce.md) needs the private forecast table. Replaying the entire pipeline also needs both source recordings.

Run `uv run --locked python -m pytest -q tests/test_public_check.py` for market-free checks of valid and deliberately altered bundles.
