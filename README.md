# Geometric Tensor Economics

**Matthew Long** · YonedaAI Research · Magneton Labs

[![Research checks](https://github.com/MagnetonLabs/geometric-tensor-economics/actions/workflows/research.yml/badge.svg)](https://github.com/MagnetonLabs/geometric-tensor-economics/actions/workflows/research.yml)

If two markets already carry the same report, how much should a third market pay to learn it? This project derives a quote adjustment from a geometric cost of sharing information and tests it on hourly Bitcoin prices. The economic interpretation is a hypothesis.

**YonedaAI Research** develops the pricing model and proofs. **Magneton Labs** implements the GTE Alpha Discovery Engine (GTE-ADE). This is a research implementation. Live order submission is absent.

[Research website](https://geometric-tensor-economics.vercel.app/) · [Interactive experiments](https://geometric-tensor-economics.vercel.app/experiments/) · [Paper on alphaXiv](https://www.alphaxiv.org/abs/2612.geometric-tensor-economics) · [PDF](paper/main.pdf) · [Companion blog](docs/gte-price-discovery.md) · [LaTeX](paper/main.tex) · [Lean results](lean/README.md) · [Pilot report](benchmarks/report.md) · [Feed guide](docs/feeds.md)

**[Can Information Geometry Explain Bitcoin Price Discovery?](docs/gte-price-discovery.md)** explains why a duplicate predictor changed how we interpret the experiment.

## What the pilot found

The data do not establish incremental alpha. The shared signal lowered test MSE by 0.225 squared basis points relative to the pair model. The descriptive block interval for the signed difference was −5.108 to 4.646. Adding a duplicate of the pair signal lowered MSE by 1.131 in a post-hoc check. A zero forecast achieved the smallest MSE of the eleven main specifications.

| Strategy | Net at 10 bp | Net at 25 bp |
|---|---:|---:|
| Shared feature in ridge | +3.28% | −4.92% |
| Pair model | +3.14% | −5.05% |
| Direct shared valuation signal | −0.74% | −1.84% |

The simulation evaluates 274 forecasts across 14 UTC dates. These are fractions of starting capital using hypothetical short exposure and last-trade marks. Fees are scenarios. Market impact, funding, attainable fills and real borrowing have not been measured. The three currently listed BTC/USD venues were selected for data access. A broader universe would need point-in-time membership and delisting histories.

## Local dashboards

Start each command in its own terminal from this directory after installing the environment.

```sh
uv sync --locked --python 3.12
uv run python dashboard/jobs.py
```

```sh
uv run streamlit run dashboard/research.py --server.address 127.0.0.1 --server.port 8767 --server.headless true --browser.gatherUsageStats false
```

[Agent monitor](http://127.0.0.1:8766/) refreshes every three seconds. It reads native Codex thread metadata for this checkout and lifecycle events from associated local sessions, plus review outputs in this repository. It requires the local Codex state_5.sqlite schema. It shows the latest turn per native thread and one row per file-based review attempt. A completed native turn indicates that the turn ended. Check the linked artifacts for the substantive result. A later passing review supersedes an unsuccessful attempt. Unknown means evidence is missing or ten minutes have passed without activity. A session file timestamp can advance without new scientific results. Live indicates the page reached its local server.

[Experiment explorer](http://127.0.0.1:8767/) displays performance and fee scenarios from the published tables. Replaying the pilot adds P&L curves, geometry and decision-level inspection. Use Reload after rerunning the analysis. Both servers are local, with no external publication or order controls.

## Verification

The public release includes the aggregate model results, transaction cost scenarios, folds, diagnostics and input digests. Python tests, Lean proofs and the paper build work without exchange data. The test that replays actual HTTP responses skips when the responses are absent. A separate synthetic fixture exercises each parser on every run.

```sh
uv sync --locked --python 3.12
uv run python -m pytest -q
uv run ruff check src tests experiments dashboard
(cd lean && lake exe cache get && lake build && lake env lean Audit.lean && lake env lean RotationAudit.lean)
(cd paper && latexmk -g -pdf -interaction=nonstopmode -halt-on-error main.tex)
```

## Replaying the original study

Exact replay requires the original `data/pilot/bars.csv` matching the published SHA-256. Obtain the panel independently under applicable data terms. For parser replay, place the five original responses in the same directory using the filenames in the manifest. The public repository excludes the responses, panel, individual forecasts, features and cumulative curves. A new download may differ or be unavailable. Run these commands from a clean checkout with the original panel in place. They replace the working copies of the benchmark tables and figure.

```sh
reference=$(mktemp -d)
cp benchmarks/* "$reference/"
uv run python experiments/pilot.py
uv run python experiments/diagnostic.py
uv run python experiments/placement.py
uv run python experiments/compare.py "$reference"
```

Initial package and Mathlib installation require network access. Replaying the panel needs no vendor keys. The [protocol](experiments/protocol.md) preceded model fitting. The [post-hoc diagnostics](benchmarks/posthoc.json) followed inspection of the main comparison. The [exact-distance diagnostic](benchmarks/placement.json) restores the full triangle in all distance controls and both scores. Its loss interval also crosses zero. The scripts regenerate the figure, metrics, fee scenarios, scores, forecasts, folds and performance curves. The paper discusses this snapshot. Refresh its numerical text and tables explicitly for a new experiment.

The [manifest](data/pilot/manifest.json) records the five exchange requests, retrieval times and digests of the responses and normalized hourly panel. The original HTTP bodies and panel are retained privately. The offline replay test feeds the saved responses back through the HTTP parsers. The default fetch command `uv run python -m gte_ade.history` writes only to ignored `data/raw`. Kraken returns a rolling window of at most 720 bars, so the archived interval will age out. To collect a fresh interval call `history.fetch(start="YYYY-MM-DD", end="YYYY-MM-DD")` with at most 28 recent completed days. Do not mix archived and newly retrieved responses. A missing source hour removes 60 forecasts. No missing Kraken marks are allowed.

## Research interfaces

- `geometry.tensor` builds asset × venue × time × horizon returns. `geometry.features` computes rolling placements, directional information, transport scores and the three-venue valuation using a validated hourly panel. Venue order is Coinbase, Bitstamp, Kraken.
- `network.recover` tests whether a complete array of adjustment shares admits a common Euclidean placement. `network.clear` solves the anchored simultaneous system. `network.allocate` supplies separate multi-asset risk limits. These functions are tested independently of the one-asset pilot.
- `backtest.walk` refits on expanding windows. `backtest.score` uses a paper ledger with position drift, explicit costs and exit accounting. `execution.PaperLedger` can also be stepped directly using target exposure and a subsequent observed return. No broker or exchange ever receives an order.
- [Data adapters](docs/feeds.md) provide event-time and availability-time records for stocks, options, fundamentals, macro releases, news and crypto. Only the three-venue spot panel entered the experiment. Optional Databento and Interactive Brokers clients require their own SDKs and authorized access.
- [The mathematical starting point](https://github.com/openai/math/tree/main/preprints/Euclidean-geometry-in-the-asymptotic-spectrum-of-tensors-November-24-2026) supplies a tensor resource price. Treating reports as a shared label and mapping this cost into demand are economic hypotheses.

## Next decisive test

Use at least four venues with common event identifiers and independently observed receipt times. Estimate each venue's response share without imposing the geometric law. Compare rotated log-odds sums at fixed pair distances across holders and test the centered Gram matrix before projecting it. Use a fresh holdout for any trading evaluation, with matched regularization and explicit duplicate-feature controls.
