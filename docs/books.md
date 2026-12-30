# Can a quoted gap survive the next observation?

This is a separate engineering check of a fixed ten-second [BTC/USD protocol](../experiments/books-protocol.md). The public REST feeds are Coinbase Exchange, Bitstamp and Bitfinex. The collector saves forecasts before seeing the next scheduled snapshot. There is no training, selection of a winning venue or order placement. The V2 receipt-time forecasting experiment changes the venues, time scale and model family.

## Collect and replay

Run these commands from the repository root with the locked Python environment. To collect a new study, start the first command and run the second in another terminal while the first is in progress. The planned book study lasts about one hour. The optional trade stream lasts forty minutes and may overlap only part of that hour. The collectors use exclusive file creation. Keep the files private and choose new names for a new run.

~~~sh
uv run --locked python -m experiments.capture --name first --samples 360
uv run --locked python -m gte_ade.trade_stream --name simultaneous --seconds 2400
~~~

After both captures have ended, run the evaluator. Omit `--flow` to evaluate just the quotes. To replay a different completed session, specify `--books PATH` and optionally `--flow PATH`. Each run replaces the aggregate `benchmarks/books/report.json`. A different recording is a different experiment.

~~~sh
uv run --locked python -m experiments.books --flow
uv run --locked python -m pytest -q tests/test_books.py tests/test_books_experiment.py tests/test_trade_stream.py
~~~

The defaults are `data/raw/books/first.jsonl` and `data/raw/flow/simultaneous.jsonl`. The report identifies inputs by SHA-256 of the exact JSONL bytes. Matching the original numbers requires the corresponding private observations. The tests use synthetic records only.

The evaluator requires all 360 ordered indices from 0 through 359, including missed starts and failed responses. At each recorded decision it reruns the same screen on the normalized books at the original decision time. Decimal amounts, eligibility flags and status fields must match exactly. Floating-point log prices, forecast changes, log gaps and geometric costs have absolute tolerance $10^{-14}$. The evaluator then scores the forecasts saved during collection. This replay checks internal consistency. It cannot recover an unrecorded response, authenticate a venue clock or independently validate the exchange's original HTTP body.

## Two separate comparisons

**Quoted spread.** Each slot has six possible directed comparisons. The `routes.all.status` counts include every missed slot six times. A failed third venue leaves the other two usable when the route itself qualifies. Require a positive uncrossed ordered book, sufficient depth on both sides, round trip and age at most five seconds, source time at most one second beyond receipt, and both receipt-time and source-time separation at most two seconds. Bitfinex supplies level update timestamps. The study takes the oldest retained level time, a conservative proxy for freshness. It supplies no simultaneous snapshot guarantee.

For one order of 0.01 BTC let $X$ equal the cost of sweeping the asks and $Y$ the proceeds of sweeping the bids on the other venue. Cash and BTC balances start separately at USD 5,000 and 0.05 BTC on each venue for every hypothetical route. The gross screen is $Y-X$. The net screen and equal break-even fee in basis points per side are

$$
N=Y-X-\frac{11(X+Y)+2X}{10^4}, \qquad
f_{\rm BE}=\frac{10^4(Y-X)-2X}{X+Y}-1.
$$

The coefficient 11 combines a 10 bp taker fee with a 1 bp adverse allowance per leg. The 2 bp reserve applies only to the buy leg. A negative break-even fee would require a rebate under these costs. The all-route and route-specific distributions describe alternatives. No sum represents earned profit.

For each strictly positive gross or net screen the evaluator rechecks the **same ordered pair and size** at the immediately following scheduled slot. The second decision must be 7 to 13 seconds later, inclusive, with strictly newer exchange timestamps on both venues and the route still eligible. For each type of screen, `positive = checked + sum(censored)` and `checked = retained + lost`. The reported retention fraction divides by checked observations only. A null fraction means no eligible recheck. A second positive quote says nothing about queue priority, simultaneous fills, inventory depletion, an intervening price reversal or trading at subsecond latency.

**Target forecast.** A valid triple additionally requires five levels per side and pairwise clock checks across all three venues. For each venue the price mark is the average of the two depth-weighted execution prices for 0.01 BTC. At depths 1, 3 and 5 the embedding concatenates the square roots of bid and ask shares, scaled by $1/\sqrt{6}$. Given Euclidean distances $d$ and target log mark $m_C$, let $g=(m_A+m_B)/2-m_C$. The four predictions of the change in $m_C$ are

| Field | Predicted log change |
|---|---|
| `gte` | $g/(1+\exp(8c))$ with $c=(d_{AC}+d_{BC}-d_{AB})/2$ |
| `pair` | $g/(1+\exp(8c))$ with $c=(d_{AC}+d_{BC})/2$ |
| `half` | $g/2$ |
| `zero` | $0$ |

All models share one mask. Of 359 possible transitions, each needs two adjacent valid triples, 7 to 13 seconds between decisions and strictly newer source times on all three venues. Errors are multiplied by 10,000 before squaring. The pooled mean squared error weights each venue and each eligible transition equally. Its observation count is three times the number of eligible transitions. Those marks share the same markets and times. They cannot be treated as independent trials.

## Exploratory diagnostics

These summaries were added to explain the screen. They do not choose trading rules, amend the forecast comparisons or test the V2 hypothesis.

* **Which side moved?** On the same scored transitions, set $s=\operatorname{sign}(g_t)$ and omit an initially zero gap. The target contribution is $10^4s\Delta m_C$. The outside reversal is $-10^4s(\Delta m_A+\Delta m_B)/2$. Their sum is signed closure $10^4s(g_t-g_{t+1})$. A positive value can include an overshoot. `narrowed` counts an actual decline in absolute gap, while `crossed` counts moves strictly beyond zero.
* **How soon?** Start a separate clock at every valid triple with nonzero $g_t$. Record the first subsequent eligible observation at which $g_u/g_t\leq 1/2$ within 60 elapsed seconds, including crossings. Stop at the first invalid adjacent transition, tape end or time limit. `starts = hits + sum(censored)`. The distribution summarizes elapsed times for observed hits only. Actual crossings between polls are unobserved. Overlapping clocks and censoring prevent interpreting this distribution as an unconditional waiting time.
* **Was prior trade flow aligned?** Each source uses the separate trade recorder's local receipts in $[t-10\,{\rm s},t)$ for each valid forecast transition. Require the whole window inside that source's confirmed subscription. Drop windows with an error marker or any trade timestamp over five seconds old or more than one second ahead of receipt. Count no trades and balanced volume separately. Coinbase maker sides are inverted by the recorder. Bitfinex contributes confirmed updates only. The report multiplies each next mark change in basis points by the sign of the source's buy BTC minus sell BTC. Positive values indicate alignment. The observation count is the sum of the buy and sell window counts. Silent feed losses, clock error, common shocks and shared responses remain possible. There are no matched news identifiers or causal claims.

## Post-capture clock and drift audit

The [collector](../src/gte_ade/books.py) takes up to 50 best aggregated levels per side on each venue. Coinbase Exchange level two uses the book time. Bitstamp group one uses its microtimestamp. Bitfinex v1 group one uses the minimum of the individual retained update times at one-second resolution. This last stamp describes the oldest visible level. It may be much earlier than the actual snapshot. The venue choices in the implementation preceded the collection. The brief protocol omitted these details. The square-root embedding at cumulative depths 1, 3 and 5 measures root-mean-square Hellinger distance for three Bernoulli distributions.

The five-second round-trip screen is an upper limit at replay. During capture the HTTP client used a two-second operation timeout. The reader also rejected any response chunk received over three seconds from the start of the attempt. The clock includes transfer and local handling. The delay from a source stamp can include clock offsets or earlier snapshot construction. No component independently identifies one-way network delay.

The [quality supplement](../benchmarks/books/quality.json) was added after inspecting the first results. It uses all accepted snapshots over 360 slots for the timing distributions. No scheduled start was missed. Placement and flow use 97 eligible transitions. Only the paired loss differences are resampled, with 262 excluded pairs retained as gaps. It independently recomputes coordinates using decimal sums of displayed quantities and checks the implied logistic weights against the saved quote changes. Distances compare volume shares at fixed level counts. Differences in tick size, aggregation and empty price bands can make those counts span different price ranges. The observed geometric ordering differs from the ordering of midquote gaps, as shown in the [report](../benchmarks/books/README.md).

All three loss differences in the supplement use **first minus second** in squared bp. Positive means the first forecast was worse. For dispersion, compute sample SD on observed values and resample the full 359-transition clock in six-slot circular blocks with replacement. Concatenate and truncate to 359 slots. Use the empirical 2.5th and 97.5th percentiles of 4,999 paired means with draw-specific denominators and seed 1729. Leave gaps on the clock and withhold intervals for fewer than 30 observations or any empty resample. These exploratory intervals make no multiplicity or regime adjustment.

The original decision cutoff allowed a flow receipt after one of the initial snapshots. The alternative end is the minimum of every current book request, receipt and exchange time. Take actual trade receipts in the preceding ten seconds, excluding the endpoint. Mark the sign unavailable if any timestamped trade used in a signed window dates at or after that end. This is a conservative sensitivity to overlap, subject to the timestamp limitations above. For sign $s$ and next move $y$, report $\overline{sy}-\bar{s}\bar{y}$. The centered quantity is invariant to adding a constant to each observed move, even if the signs are unbalanced. It can still reflect common variation. Each source's matched sensitivity uses only times where both window definitions produce nonzero flow. Full and matched counts, centered values, raw means and standard deviations appear in the supplement.

Reproduce the supplemental aggregates after the primary and compare on the same environment.

~~~sh
uv run --locked python -m experiments.books_quality > /tmp/gte-books-quality.json
diff -u benchmarks/books/quality.json /tmp/gte-books-quality.json
~~~

For prior context on persistent venue differences see [Makarov and Schoar](https://doi.org/10.1016/j.jfineco.2019.07.001). The comparison is also distinct from estimating permanent price innovations in [Hasbrouck](https://doi.org/10.1111/j.1540-6261.1995.tb04054.x) or measuring the contemporaneous impact of [order flow imbalance](https://arxiv.org/abs/1011.6402).
