# Information experiment · prospective addendum

**Pre-scoring amendment.** Read the [dated correction](v2-amendment.md) first. It supersedes the whitening step below and defines warmup, continuity, calibration and inference limits. The prior specification is retained here for traceability.

This separate test was specified after the original [V2 protocol](v2-protocol.md) and before scoring development or collecting the final tape. It keeps that protocol, family, clock, holdout ceiling and success criteria intact. It makes no new learner or parameter selection. It asks what changed when the same analysis was given better measurements.

## Matching

Use the exact first 5,400 scheduled seconds of development, its four purged expanding folds, and the separately recorded fixed-duration evaluation session. At each horizon use **one intersection mask** across the four cells and all ablations, including the same input times and purged training outcomes. Keep a row for every scheduled second even if missing. Use the same log consensus target at 1, 5 and 30 seconds and the same secondary Coinbase target. The five-second consensus is primary. Neither tape supplies a true fundamental value. Prices on a venue can mechanically move a median, so a consensus result must be reported beside the separate venue outcome.

The existing-information condition is a **price-only coarsening of the same recording**. Replaying 2025 hourly candles against 2026 subsecond books would change the calendar, target, asset coverage and regime. The old paper and six-hour report stand separately. The price-only tier still knows the decision schedule and which marks are usable. The measured increment concerns the quality-controlled overlap. It does not estimate benefits during outages or the effect of a higher sample rate.

## Four cells

The common simple estimator is standardized ridge on an unpenalized intercept and fixed sum-of-squares penalty 10. Advanced means the same regression with the already specified directed law summaries and centered tensor contrasts, residualized and whitened on training only. Every symbol and context used by an advanced fit is available in its corresponding simple matrix.

| Cell | Available information | Estimator |
|---|---|---|
| A | Three midquote histories P | Simple |
| B | P | Simple plus the existing G and T maps on P |
| C | P plus received depth, changes, trade and timing fields M | Simple |
| D | P and M | Simple plus the same G and T maps on P and on M |

P comprises each venue's deviation from the current median and its five consecutive one-second log returns. The price source symbol is one plus the sign of the latest return. The context is that symbol plus three if the venue is at or above the median. Include the price codes as ordinary features. M uses the exact ordinary fields and codes of [the V2 specification](../docs/v2-math.md). Use no Wasserstein terms in this four-cell test because the ordinary inputs summarize order-book shape without retaining every mass. Keep those terms in the separately frozen original V2 analysis. Both comparisons include favorable and adverse outcomes.

### Information ladder

Use the same simple estimator at every step. Add, in order, the following groups to A.

1. Liquidity L includes current spread, depth, imbalance, distribution moments and the corresponding target context.
2. Quoting Q includes update intensity, order flow imbalance, variation, age and apparent offset.
3. Trades X include trade count and directional quantities. At the full step include pressure and its symbol, which require all three groups. This final step is C.

Also fit C with L, Q or X removed in turn, removing dependent derived fields too. For each venue remove only its M fields while retaining the common P. This evaluates conditional contribution beyond price. It does not estimate the effect of removing a venue from the reference. Distinguish order-dependent increments from conditional omissions. Use the simple product of each outside pair of centered source codes as a low-complexity diagnostic on the same C observations. Do not promote it to the main family. Test an exact copy of an existing column through the innovation code. Report source dependence via coding redundancy and observed co-movement. Uncorrelated measurements may still be dependent.

## Estimands and guardrails

With per-second squared losses $L_A,\ldots,L_D$, report five prespecified paired means. Positive is favorable to the added ingredient.

| Question | Loss difference |
|---|---|
| Data under the simple rule | $L_A-L_C$ |
| Data under the advanced rule | $L_B-L_D$ |
| Representation on prices | $L_A-L_B$ |
| Representation on richer information | $L_C-L_D$ |
| Does richer information raise the gain from representation? | $(L_C-L_D)-(L_A-L_B)$ |

The last contrast is equally $(L_B-L_D)-(L_A-L_C)$. Report average data and average representation effects as descriptive decompositions, each the average of its two conditional effects. They add to $L_A-L_D$. These are finite-sample forecast comparisons. No claim of market causality follows. A wide interval means unresolved. A statistically adverse result differs from an absence of detectable improvement.

Use the V2 120-second circular blocks, 4,999 shared draws and seed 1729 for the five primary five-second contrasts. Report two-sided Holm across these five and conservative sensitivity across all 23 comparisons including the existing 18. Other horizons, secondary outcomes, source omissions, products and income scenarios are descriptive. Show 60 and 300 second blocks. Estimate required duration for each five-second effect using the original power method with family size five, effect 1% of A MSE (1% of C for representation on rich data). Do not change recording length. Never select the best input on the holdout. No method is promoted merely by beating a weaker model.

For five-second Coinbase forecasts apply the fixed decision threshold to every cell and record the original paper-trading ledgers, always supplying the same current execution books independently of forecast inputs. Compare net USD for the 0.01 BTC size before licensing and infrastructure expenses. An unclosed position withholds the comparison. An observed difference is a sample-specific gross budget for an extra source under this fixed policy. It cannot be annualized into a price for data. A policy with no orders supplies no evidence about profitable fills.

## Evidence sequence

1. Check source registry, receipt clocks, continuity, duplication and common coverage before producing model results. Reject damaged files and inconsistent clocks. Save digests and identify unavailable source-specific claims.
2. Run the simple information ladder first. Report all increments, then estimate the other already fixed cells even if the first result is negative. Freeze outcomes, fitted state digests, calibration and power scheduling before taking the final recording.
3. Evaluate once on fresh records. Independently recompute losses from the private export and publish aggregates only. No live execution. Keep the legacy reporting separate.
