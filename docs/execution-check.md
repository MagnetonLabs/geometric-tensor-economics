# Independent check of V2 paper execution

[The checker](../experiments/execution_check.py) recomputes the `execution` section of a completed V2 report from a local evaluation tape and its private prediction export. It has no broker or network interface. Only [replay](../src/gte_ade/v2/replay.py) is shared with the research engine. The checker writes no study artifacts.

## Local use

Run from the repository root with the locked environment. Supply the closed normalized gzip, exported `predictions.csv`, completed `report.json` and scheduled second count from the seal. Keep `seal.json` and `recorded.json` beside the report. Supply the canonical report digest if it was recorded separately.

~~~sh
uv run --locked python -m experiments.execution_check \
    "$tape" "$predictions" "$report" --seconds "$scheduled" \
    --expect-report-sha256 "$expected_report_digest"
~~~

The digest flag is optional. A mismatch gives a nonzero exit and identifies the failed check or report field. Success prints one JSON receipt with digests, schedule length, counts of comparisons and the largest absolute numerical discrepancy. That last number combines different units and has no economic interpretation. All financial quantities remain in the original report. The Python entry point is `experiments.execution_check.verify(tape, predictions, report, seconds=scheduled)`.

The checker compares the SHA-256 of each private file against its recorded digest. It verifies that the report points to the supplied recording receipt and seal, the evaluation tape differs from the sealed development digest, the replay source matches the seal, and the export digest appears under both report references. JSON digests use sorted keys, compact separators and UTF-8, matching the study. File metadata must remain stable throughout the check. A digest supplied by a trusted source can identify a particular report. Internal consistency alone cannot authenticate an entire collection of replaced files.

## Decisions and accounts

The entry point reads a recording through the same normalized replay frames as the engine. Replay rejects a malformed book before either implementation can price it. It requires exactly ten strictly ordered levels on each side, a positive spread, finite positive decimal prices and quantities, and the venue checksum when required. A short side invalidates the file at this boundary. The panel also has a defensive shallow-book status for separately supplied frames. The independent cash calculation cannot detect a shared error in the replay rules.

The [execution specification](v2-execution.md) and [protocol](../experiments/v2-protocol.md) fix the economics. The checker uses decimal cash amounts. For side \(s=+1\) on buys and \(s=-1\) on sells, the signed USD posting on a fill with notional \(V=\sum_j p_j q_j\) is

$$
  \Delta C=\frac{V}{10{,}000}(-10{,}000s-f-1-r).
$$

Here \(f\) is the fee in basis points per leg. The additional 1 bp is the adverse-selection allowance. The reserve \(r\) is 2 bp on a matched-route buy and zero otherwise. Walking the displayed levels already includes the spread and any cost of exceeding the best level.

* The reader checks one row for each target, horizon and second, all 26 forecast columns and a shared availability mask. A prediction needs six consecutive valid three-venue marks. A break in any quarter of the second interrupts the history. The checker compares the scheduled and eligible counts, clock endpoints and failure counts to the report. Future outcome columns cannot select trades.
* Directional signals use only five-second Coinbase predictions at second indices 0, 10, 20 and so on. The hurdle is 22 bp plus the contemporaneous full spread in bp. Equality stays flat. Each attempt starts with USD 5,000 and 0.05 BTC. A 0.01 BTC trade needs full depth 250 ms later and an opposite fill five seconds after entry. A failed entry earns zero. An unknown exit withholds affected cash and path statistics. The stress cases reprice the baseline decisions at 0, 5, 10 and 25 bp per side and check funding again.
* Directional returns divide signed net cash by USD 5,000 for every ten-second slot, including idle slots. The checker sums those increments, computes peak-to-trough drawdown, sample volatility and downside root mean square, and checks the unannualized ratios and turnover. It also checks the report's differences in cash before acquisition costs. These counterfactuals have separate accounts.
* Matched arbitrage considers six ordered pairs each whole second, including seconds unusable for forecasting. Every fee scenario independently selects the best strictly positive fully funded route, breaks ties by venue names and commits limits one basis point beyond marginal depth. It checks the committed legs 250 ms later, even after an adverse price move. A known origin interval no older than one second and at most 500 ms worst-case pair skew are required. Bitstamp currently lacks an independent probe and can inform a forecast while failing this execution check.
* Each venue starts with its own USD 5,000 and 0.05 BTC. Balances carry forward. Consumed quantities remain deducted by venue, side and price. After settlement, both venues require newer receipts for reuse. Equal partial quantities earn only their actual cash change. Unequal quantities stop that scenario, keep the known inventory change and withhold overall profit. A possible replacement mark stays outside closed profit. Missing observations after commitment and pending orders at tape end preserve exposure bounds.
* The tape reader exhausts the recording. After the sealed calendar ends, it can settle earlier commitments but cannot create another decision.

## Comparison rules and limits

The checker requires identical execution keys, types, reason counts, missing values and paired-route balances and totals. It independently sums directional postings in USD. The study converts through entry-normalized returns and floating-point VWAP. USD comparisons allow the larger of absolute \(10^{-10}\) and relative \(10^{-12}\) error. Fractional path statistics and ratios allow the larger of absolute \(2\times10^{-13}\) and relative \(2\times10^{-11}\) error. Cadence, zero turnover and zero charges compare exactly. No discrepancy can change the number of trades or the disposition of an unresolved position.

The [synthetic tests](../tests/test_execution_check.py) include hand calculations, comparisons against the production simulator and deliberately altered reports. In one constructed paired fill, the buy costs USD 100.01 and the sale receives USD 101.01. Fees at 10 bp per side total USD 0.20102. The allowance is USD 0.020102 and the reserve USD 0.020002. The net cash change is USD 0.758876. This is an arithmetic fixture with no market observations.

~~~sh
uv run --locked pytest -q tests/test_execution_check.py
~~~

This reconciliation starts at the existing quarter-second frame boundary. A defect in that shared boundary could affect both calculations. The [separate receipt check](receipt-check.md) recounts source-quality aggregates without the frame module. The [public checker](public-check.md) covers additional campaign and report consistency checks. The execution check does not refit estimators, validate the forecast targets, authenticate exchange packets or recover hidden queue priority, unavailable orders or actual fills. Aggregates can hide offsetting per-trade discrepancies. A match is evidence about paper accounting only.
