# Prospective GTE paper study

This runner asks whether the shared-report forecast improves on the pairwise baseline after a spread, fees and observed size constraints. It records what was available at each decision. The only remote requests read public BTC/USD market data. There is no broker connection, order submission or background service.

## Run from the repository root

The runner requires the original private snapshot in `data/raw/validation/` and `benchmarks/validation/report.json`. It reconstructs the panel from retained responses with `validation_data.verify()` and compares its SHA-256 digest with the report. An updated REST download can contain revisions. A digest mismatch stops the run.

```sh
# Record one observation now and exit.
uv run --locked python -m gte_ade.forward

# Record one now and the next 23 hourly observations in this foreground process.
uv run --locked python -m gte_ade.forward --steps 24
```

Use one foreground process per database. The first step follows initialization. Subsequent steps target two seconds past the UTC hour. A run accepts 1 through 744 steps. Keep the clock synchronized and the host awake. A single capture may come too late for a due trade. The runner still records the actual observation and can forecast before the next entry boundary. A bounded run can end with an open position or pending labels. Restart with the same database to continue.

Each step prints one JSON result on standard output. Verification progress goes to standard error. A repeated hour returns the existing decision. The application appends events to `data/raw/forward/events.sqlite3`. Keep that database and the source panels private. Use `--database data/raw/forward/another.sqlite3` for a separate study. A change in the panel, selected margins, tracked module hashes or execution settings requires a separate log.

## Forecast clock

All times are UTC. The index identifies each hour by its **start**. For a decision bar starting at midnight the sequence is as follows.

| Time | Observation or action |
|---|---|
| 01:00 | The 00:00 bar has closed. Read the most recent 96 completed hours, then log the decision before the next boundary. |
| 02:00 | The 01:00 bar has closed. An eligible long uses the current Coinbase ask if the book passes all checks. |
| 08:00 | The 07:00 bar has closed. A held long needs the current Coinbase bid to exit. The candle return can now mature. |
| 09:00 | The next hourly fit can include that return if both closing marks were observed. |

At each hour the book and due actions are committed before slower candle requests. A valid feature vector requires a complete 60-hour window of prices and volumes across Bitstamp, Bitfinex and Coinbase. The runner records predictions every hour. Only decisions starting at 00:00, 06:00, 12:00 and 18:00 can propose trades. Missing windows, unavailable feeds and predictions completed after the entry deadline generate an explicit status without a new position. Skipped hours are logged at restart. Historical quotes and forecasts are never substituted for missed observations.

The frozen model trains on the verified historical panel. The adaptive model refits on that panel plus all previously recorded valid hourly features with observed labels and exit bars strictly before the decision hour. Each arm records GTE, pairwise baseline, plain ridge, calibrated, direct, momentum and zero forecasts. Each also records the training count and latest training exit. Only GTE and the pairwise baseline drive paper trades.

For a decision at bar start `t`, the label is `close[t+7] / close[t+1] - 1`. Logging the current forecast precedes adding any newly matured labels. The first post-maturity response containing both Coinbase closes determines the label, even if the corresponding paper trade was skipped. Later revisions do not replace a recorded label. Missing marks stay pending until both are observed or the entry leaves the 96-hour response. An expired label cannot enter a fit. Hourly training outcomes overlap. Treat them as dependent observations.

## Paper accounts

Each model and arm has a separate hypothetical **$10,000** account. A qualifying forecast targets $5,000 before fees. The validation margin for each model comes from `validation.models.<model>.margin_bp`. A null margin stays in cash. The forecast must exceed `2f / (1 - f)` plus that margin in return units, with one-way fee `f = 0.001`. Fees apply to both actual simulated notionals. An exit precedes any new entry at the same boundary. Insufficient cash prevents a purchase.

The book must be requested and time-stamped at or after the boundary and usable within 30 seconds. Freshness checks reject a missing exchange timestamp, request duration or quote age over five seconds, excessive clock skew, or an invalid market. The maximum bid-to-ask gap is 10 basis points relative to the bid. A buy uses the ask and a sale uses the bid. The full requested BTC quantity must fit the displayed size. There are no partial fills. An unusable entry is unfilled. An unusable exit leaves an unresolved lot and blocks subsequent trades in that account. Realized P&L then covers only completed trades.

Book fills are simulations. A REST snapshot gives no guarantee of execution or queue priority. The four counterfactual accounts each use the same displayed book independently. The fee, size, spread and timing limits are research assumptions. They omit impact, deeper liquidity and venue-specific fees. An accurate candle forecast can lose money on these books.

## Inspect the local audit log

```sh
sqlite3 -readonly data/raw/forward/events.sqlite3 <<'SQL'
SELECT kind, count(*) FROM events GROUP BY kind;
SELECT stamp, recorded_at, json_extract(payload, '$.status'),
       json_extract(payload, '$.fits.adaptive.n_train'),
       json_extract(payload, '$.scores.adaptive.gte')
FROM events WHERE kind='forecast' ORDER BY seq DESC LIMIT 12;
SELECT stamp, payload FROM events WHERE kind='paper' ORDER BY seq DESC LIMIT 1;
SQL
```

The event key `stamp` denotes a decision bar start for `forecast` and `label`, and a wall-clock boundary for `hour`, `candles`, `paper` and `missed`. The separate `recorded_at` is the local write time. Candle records contain the observed panel and receipt metadata. Hour records include the book, quote timestamps and any rejection reason. Paper records contain account cash, lots, actions, realized dollars and closed counts. The SQLite constraints prevent duplicate event keys and reject ordinary updates and deletions. The local file is not tamper-proof.

Run the offline synthetic tests with `uv run --locked python -m pytest -q tests/test_discovery.py tests/test_forward.py`. They check timing, causal updates, restart behavior, gap handling, execution filters and fee accounting. Passing those tests conveys no evidence about prospective profitability.
