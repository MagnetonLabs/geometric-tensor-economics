# Audit of the two hourly experiments

## What could be reproduced

The original paper and the later hourly test have different venues, holding periods and accounting. We reproduced them separately. The [independent calculation](../experiments/reconcile.py) uses no engine imports or saved forecasts. It reconstructs the return tensor, histograms, entropy differences, distances, valuations, regression estimates, purges and BTC-unit ledgers from two digest-checked panels. Only then does it open the reference results. The [aggregate check](../benchmarks/audit/replay.json) covers 65 fields in the original pilot and 297 in the follow-up. All matched the declared tolerances. The largest discrepancy in net profit was below 6 × 10⁻¹³ of initial capital.

We separately replayed five pilot HTTP responses through the original parsers and verified every page and the normalized file for the follow-up (84 requests). An isolated rerun of the original scripts also matched the ten files including forecasts, features and curves. Those scripts share implementation with the paper. The independent calculation covers the primary comparisons, not a second implementation of every auxiliary model. Same input archives, same research team, no external replication. The public release excludes vendor records and per-decision values.

For exact local replay, restore the files described in [the pilot](../data/pilot/manifest.json) to data/pilot and the follow-up archive to data/raw/validation. From the repository root run

```sh
uv run --locked python -m pytest -q tests/test_snapshot.py tests/test_reconcile.py
uv run --locked python -m gte_ade.validation_data --verify
uv run --locked python experiments/reconcile.py
```

## Confirmed defects and remedies

| Affected code | Reproduction and consequence | Correction and automated evidence |
|---|---|---|
| [geometry.quote](../src/gte_ade/geometry.py) | NaN source distance bypassed comparisons. The numeric clamp returned a free copy and put half the gap in the quote. | Require three finite log prices, finite distances and finite penalty. [test_missing_data_never_gives_a_free_copy](../tests/test_audit_guards.py) |
| [geometry.graph](../src/gte_ade/geometry.py) | The binning step assigned missing returns to the last bin. An entirely missing input could yield three zero distances. Wrong axis counts could silently change the normalization. | Validate three venues, three horizons, finite observations and a usable time axis before binning. [test_missing_data_never_gives_a_free_copy](../tests/test_audit_guards.py) |
| [geometry.transfer](../src/gte_ade/geometry.py) | Integer conversion truncated fractional inputs. With one observation, the calculation divided by zero and reported zero bits from an empty sum. | Reject nonbinary or unaligned sequences and require a transition. [test_undefined_transfer_is_not_zero](../tests/test_audit_guards.py) |
| [backtest._calendar](../src/gte_ade/backtest.py) and [history](../src/gte_ade/history.py) | Spacing alone admitted clocks such as 00:10 and 01:10. A misaligned candle could be silently lost while intersecting the calendar. | Require exact UTC hour boundaries on requests, raw marks and decision grids. [test_off_grid_hours_fail_before_estimation_or_network](../tests/test_audit_guards.py) |
| [forward.Study](../src/gte_ade/forward.py) | The prospective runner omitted the source of model column lists from its run identity. Restarts could mix incompatible specifications. | Include backtest.py and uv.lock in the digest set. [test_restart_and_audit](../tests/test_forward.py) |
| [forward.capture and main](../src/gte_ade/forward.py) | Two readings could straddle the entry deadline. An early timer wake could repeat a decision instead of observing the next one. | Use one observation time for the status and event row. Recheck the wall clock after wake. [test_exact_deadline_is_late_and_cannot_enter and test_cli_bounds_and_hourly_steps](../tests/test_forward.py) |
| [forward._account](../src/gte_ade/forward.py) | Sell provenance assumed every lot still had its original duration. An invalid negative buy request could be accepted internally. | Read the opening decision from the actual lot and reject unsupported sizing. [test_book_paper_path_and_no_reconstructed_entries and test_exact_deadline_is_late_and_cannot_enter](../tests/test_forward.py) |

These validation failures were reproduced with constructed inputs. They did not change either archived result. The prospective code was added after the publication.

## What the evidence says about model design

* **Availability.** All 18 historical fits had a latest eligible exit index at least one hour before the refit index. Data revisions and real-time availability cannot be reconstructed from completed candles. The pilot admits labels ending before each fold and holds from close t+1 to t+2. The follow-up holds to t+7. Neither measures simultaneous routing.
* **Tensor and loss.** The axes are asset, venue, time and horizon. The cross-check recomputes venue distances from 48 observations with three horizons, half-count smoothing and square-root scaling. The uncentered rank-two projection almost flattened the triangle. The full-distance comparison still had a loss interval spanning zero. Direct log gaps approximate simple returns only to first order. The separate log-unit check in [posthoc.json](../benchmarks/posthoc.json) avoids that approximation.
* **Redundancy.** In ridge, splitting a coefficient equally over two copies halves its penalty. In the pilot, [adding an exact copy](../benchmarks/posthoc.json) improved squared error by 1.131 bp², more than the proposed 0.225 bp². Dropping just one of [10 particularly influential hours](../benchmarks/audit/replay.json), one at a time without refitting, reversed the sign of the loss comparison. The [follow-up](../src/gte_ade/discovery.py) projects out the control span on training data, drops a numerically empty contribution and verifies a duplicate has no effect in [test_duplicate_signal_cannot_change_ridge_penalty](../tests/test_discovery.py).
* **Lead and lag.** The pilot placements discard event order. The transfer statistic uses ordered signs but misses receipt times, causal identification and intrabar movements. No shared event identifier or executable quote was observed. A historical price gap alone does not identify which venue was informed.
* **Claims.** Seeing contemporaneous market prices, predicting the next consensus, and making money after fills require different evidence. The [fee reconciliation](../benchmarks/validation/README.md) finds no missing leg. A failed hypothesis is not a software defect.

## Reconciliation details

The floating-point checks use absolute tolerance $10^{-6}$ for MSE in squared basis points, $10^{-8}$ for turnover, $10^{-9}$ for other floats and exact comparisons for counts and categorical results. In the follow-up there were 1,336 possible six-hour marks. The last, November 30 at 18:00, would exit outside the archive. This leaves 1,335 decision marks on the clock, of which 21 have insufficient inputs. May 31 at 18:00 has a June exit. Purging it from validation gives 1,334 scheduled decisions across the two evaluated windows, 603 plus 731.

For both hourly panels form 1, 4 and 12 hour log returns. Each venue contributes its latest three returns and log of one plus reported volume, plus the common log gap. The six directed controls are empirical $I(X_{s-1};Y_s\mid Y_{s-1})$ in bits using the 47 transitions in the last 48 hourly return signs, positive versus nonpositive. For each venue and horizon bin 48 returns at −5 and +5 bp, including each cutoff in the higher bin. Each of nine coordinates is $\sqrt{(n+0.5)/(49.5\cdot6)}$. Follow-up uses the full nine-dimensional distances at this scale. No compression or renormalization occurs there.

The pilot table's **full** replaces only the shared adjustment, keeping the compressed pair adjustment and three compressed distances. Compare 4516.690 bp² to 4517.731 for its pair control. In [the placement check](../benchmarks/placement.json) the comparison replaces **both** adjustments and **all three** distances using the full coordinates, yielding 4520.05 versus 4520.43. The two nets therefore also differ. In that file, the mean and median ratios summarize minor over major singular value for centered triangle coordinates, conditional on the leading squared singular value exceeding $10^{-20}$ (270 of 274 each). Transport sums compressed pair distances times the two directed information estimates. The zero days are December 20 and 21, two of the 14 calendar days taken as flat for annualization when no forecasts were usable.

All three historical studies use population standard deviations and the sum of squared errors plus $10\|\beta\|^2$ with the intercept unpenalized for the main ridge fits. This corresponds to decreasing penalty per observation as the sample grows. Follow-up and industry regressions remove the fitted affine projection of the shared signal on the baseline in training and standardize a residual with standard deviation at least $10^{-10}$. The [diagnostic](../benchmarks/audit/residuals.json) shows how little survives. The residual variance fraction $1-R^2$ ranges from **0.0693% to 0.0728%** across 11 monthly BTC fits and **2.27% to 3.81%** across 16 annual industry fits. Scaling these residuals to unit variance can magnify noise. Recreate the diagnostic with both archives using `uv run --locked python -m experiments.collinearity`.

## Implications

A venue's histogram is invariant to reordering the returns at each horizon. At one horizon two exactly opposite, sign-balanced streams with matching counts have zero distance. This representation cannot identify who reacted first. The three-site extra cost is the Gromov product at the target, also the three-leaf tree branch length. The weight $1/(1+\exp(8c))$ is capped at one half, including when cost vanishes. The unadjusted outside gap can reflect a persistent basis as well as a brief discrepancy. See [Makarov and Schoar](https://doi.org/10.1016/j.jfineco.2019.07.001) on cross-market segmentation. These are modeling limitations.

No change had lower squared error than the main ridge variants in the pilot, both follow-up windows and the industry experiment. The raw nested losses include estimation noise. They have no [Clark–West adjustment](https://doi.org/10.1016/j.jeconom.2006.05.023). Only two individual trades differed between the reporting-window GTE and pair portfolios. Their block interval is discrete, built from repetitions of those same contributions. It contains little independent information about the expected return of another trade.

## Additional input guards

| Affected file | Mechanism and consequence | Correction and test |
|---|---|---|
| [arbitrage.py](../src/gte_ade/arbitrage.py) | A missing custom account hid a cross-clock mismatch and could permit an asynchronous triple forecast. | Compare book times before account checks. [Incomplete-account regression](../tests/test_books_experiment.py) |
| [trade_stream.py](../src/gte_ade/trade_stream.py) | Exceptionally deep JSON on one feed could cancel the entire recorder, dropping observations on unrelated venues. | Isolate parser recursion errors. [Malformed-feed regression](../tests/test_trade_stream.py) |
| [V2 execution](../src/gte_ade/v2/execution.py) | An invalid arrival mapping could escape before recording the missing fill. | Stop with unknown exposure. [Missing market regression](../tests/test_v2_execution.py) |
| [V2 panel](../src/gte_ade/v2/panel.py) | Four ticks on startup need not cover a full second. Variable side depth could change the number of levels used in a comparison. | Flag the first row, require at least ten levels and truncate to ten. Normalized replay already requires ten. [Startup and depth test](../tests/test_v2_panel.py) |
| [V2 provenance](../src/gte_ade/data/provenance.py) | Filtering on clock quality before resolving identity could hide a conflicting copy. A failed write could leave a partial file. | Resolve visible conflicts first. Archive atomically, reject malformed records and treat unusable keys as unknown. [Regression tests](../tests/test_provenance.py) |
| [V2 projection](../src/gte_ade/v2/predict.py) | Inverse scaling of tiny residual directions defeated the intended regularization. | Retain their native residual scale. [Weak direction test](../tests/test_v2_predict.py) and [methods correction](../experiments/v2-amendment.md) |

These guard changes do not retroactively alter the published numbers. The ten-second recorder used all default accounts. Its trade feeds closed normally. The V2 design corrections preceded market scoring.

## Timing sensitivity in the later quote screen

[The original flow diagnostic](../experiments/books.py) uses receipts up to the local decision. A trade arriving after the oldest underlying book can appear to anticipate the next book update. This timing is feasible for a local decision, but it does not establish who learned first. Also, a persistent price drift can produce a positive raw signed move whenever one sign predominates. Both are interpretation hazards. Neither affected the forecast or the route screen, which used no trades. We retained those original results.

[The supplement](../experiments/books_quality.py) also ends the window before every initial request, receipt and recorded book time, then compares both cutoffs on common signed windows after removing the product of sample means. See [test_trade_after_earliest_book_is_not_prior_information and test_drift_alone_cannot_raise_centered_flow](../tests/test_books_experiment.py). The [report](../benchmarks/books/README.md) documents the dispersion, changes of sign and the remaining clock uncertainty.
