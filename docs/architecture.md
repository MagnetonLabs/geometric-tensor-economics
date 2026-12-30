# From an observation to a decision

YonedaAI Research studies how much an observation changes a forecast. Magneton Labs implements the measurement in GTE-ADE. Version 2 keeps the continuous data collection, the forecast comparison and the two paper-trading simulations separate. Live orders are absent.

## What changes between versions

The [original paper](../paper/main.pdf) prices a shared label by a Euclidean three-site construction. The hourly [implementation](../src/gte_ade/geometry.py) used price histograms to stand in for that label. It cannot say whether two exchanges saw the same event. The [forensic audit](defects.md) preserves its results and explains timing, redundancy and accounting.

The new question is narrower. Given information available on a single receiver at time $t$, which observations reduce error in predicting the next change of a visible market reference? A median of three log midquotes is a proxy. Neither its current level nor a future realization is an observation of fundamental value.

```mermaid
flowchart TD
  A[Source registry] --> B[Public feeds and private recording]
  B --> C[Validate time, identity, depth and continuity]
  C --> D[Preserve the receipt clock and mark gaps]
  D --> E[Price history]
  D --> F[Depth, flow, trades and timing]
  E --> G[Four matched comparisons]
  F --> G
  G --> H[Forecast loss and uncertainty]
  G --> I[Directional decisions]
  D --> J[Simultaneous route screen]
  D --> K[Later depth at order arrival]
  K --> I
  K --> J
  I --> L[Cash ledger and missed fills]
  J --> L
  H --> M[Reports and public checks]
  L --> M
```

Later depth can settle a prior decision. It cannot enter a signal at the earlier clock. The route screen does not depend on the directional forecast.

## Which evidence passes between stages

| Stage | Contract | Stop or qualify the claim when |
|---|---|---|
| Find | [Registry](source-registry.md) names origin, path, revisions, availability, permissions and evidence. | A proposed path has no data. A tested adapter may have run only on fixtures. A provider may redistribute another source. |
| Record | [Market stream](v2-stream.md) stores BTC/USD top ten levels, clock observations, trades and faults. [Provenance](provenance.md) and [notice matching](v2-news.md) handle other data paths separately. | A version or clock is ambiguous. Absence of an ID prevents claiming that two stories match. |
| Qualify | [Replay](v2-replay.md) accepts a complete ordered file. [Quality](v2-quality.md) reports coverage, delays, repetitions and an explicit denominator for each rate. | Truncation, broken checksums, unresolved trade duplicates, missing clocks or weak coverage limit which questions can be answered. A checksum cannot certify market truth. |
| Compare | [Panel](../src/gte_ade/v2/panel.py) forms one row per scheduled second. [Views](../src/gte_ade/v2/value.py) expose a common price view and a richer one. | A gap interrupts history or a label path. Report the reduction in sample size. A silent second can reflect inactivity or a missing message. |
| Extract | [Predictors](v2-predict.md) compare a fixed linear estimator with the existing [directed and tensor summaries](v2-math.md). | An encoding is already in the linear span, carries little support or depends on a future outcome. Deterministic recoding can change fitted forecasts without adding an observation. |
| Test | [Campaign](v2-runbook.md) freezes laws and models on earlier data. [Inference](v2-statistics.md) uses paired losses on the scheduled clock. | Missing labels, low effective sample size or unstable results across block lengths weaken the inference. |
| Simulate | [Execution](v2-execution.md) evaluates delayed depth and keeps inventory, fees, adverse allowances and failed legs visible. | An unobserved exit prevents closing the ledger. No attempted trades give no evidence of profitable execution. |
| Disclose | [Reconstruction](v2-reproduce.md) recomputes the loss comparisons privately. [Public checks](public-check.md) validate evidence links and aggregate arithmetic. | A broken link withholds the result. Public checks alone cannot establish that a particular message arrived on time. |

## Measuring a source

The [design](../experiments/information-protocol.md) changes one input set at a time. A and B have price history. C and D add received book state, quote changes, trades and clock fields. B and D use the same representation procedure on their available inputs. All four cases use the same clock, purges and future reference. The comparison is conditional on common observability. A standalone price feed might be available more often. That potential advantage is outside this comparison.

A sequential test adds depth, then quote activity, then transactions and joint quantities. A second test removes a group and its dependent features. The two estimates can disagree when several groups describe the same event. Removing one venue's non-price fields retains that venue's prices in the reference. No fitted difference is a universal ranking of data vendors. The [information plan](information-plan.md) explains the population quantities and the conditions needed to translate measurements into money.

| Decision | Measurement | Unit |
|---|---|---|
| Is a feed available? | Eligible local seconds and time without a recent valid quote | seconds and fraction |
| Is a record novel? | Previously unseen version of a verifiable origin key | count within a defined lineage |
| Is it useful for predicting a distribution? | Difference in out-of-sample log scores for a stated conditional model | nats when using natural logarithms |
| Is it useful for the target mean? | Paired difference in squared log-price-change errors | bp² |
| Is it worth acquiring? | Difference in achievable net cash flows under comparable policies, less incremental costs | USD per fixed interval |

Missing cost is unknown, even for a public endpoint. An identical trade delivered earlier can improve availability while adding no new trade ID. A source can predict dispersion yet leave the conditional mean unchanged. The [Lean examples](../lean/InformationValue.md) distinguish these questions.

## Which clock is the observer using?

The [same-trade control](delivery-deadlines.md) uses two paths on one host and checks timing independently of content. The [development selection check](information-quality.md#the-coinbase-paths-we-can-recover) restores a venue's own observable outcomes when a peer interruption removes the common label. Both checks feed the [public arithmetic verification](../experiments/quality_brief.py). Neither changes a feature, forecast or trading rule.

The [incremental replay](decision-time.md) checks row-by-row predictions and measures local computation once the final input frame is ready. The prospective comparison approximates availability by local receipt. A desk also needs the completion time of parsing, normalization and computation. A remote receiver supplies a second observation point. Its recording becomes an input to the desk only when the desk actually receives and processes it. The [next decision study](information-plan.md#next-study-after-both-windows) distinguishes primary production, dissemination, local readiness, a decision, order arrival and the later observation of an outcome.

## Boundaries for the next observation

A second independent receiver would help separate venue timing from local network effects. A corporate-release study needs original publication and first usable receipt, amended versions, point-in-time expectations, constituents, adjustments and contemporaneous controls. The [industry experiment](../benchmarks/industries/README.md) uses daily portfolio returns. It does not supply any of these intraday clocks. Keep new source studies separate from the held-out BTC/USD campaign and leave the forecasting methods fixed until a new source earns further investigation.
