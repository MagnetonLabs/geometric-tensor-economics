# Execution in GTE-ADE V2

The two engines below use only supplied BTC/USD books. Neither has any mechanism to contact an exchange. A positive quote, a simulated fill and an observed trade represent different evidence. No order was submitted. Fees, reserves, latency and starting balances are research assumptions.

## Inputs and timing

Pass the sequence of books visible to the observer at each replay time. The keys of the outer mapping are `bitstamp`, `coinbase` and `kraken`. Each value contains the following fields.

| Field | Requirement |
|---|---|
| `bids`, `asks` | Arrays of positive price and BTC quantity pairs in best-first order, aggregated by price. Distinct prices, nonempty sides, highest bid below lowest ask. |
| `mono_ns` | Monotonic local receipt time in integer nanoseconds. |
| `min_origin_ns`, `max_origin_ns` | Earliest and latest plausible source times, mapped into the same monotonic clock. Clip the upper endpoint to local receipt before calling. |
| `clock_ok` | Boolean quality decision from the data layer. A missing or false value rejects the book. |
| `generation` | Nonnegative integer that increases after data loss or a reconnect. An interrupted generation cannot span a simulated trade. |
| `venue`, `pair` | Optional identity checks. The pair must be BTC/USD. |

Use time of receipt when replaying, even if an exchange message carries an earlier timestamp. Raw WebSocket messages need clock alignment and generation tracking before this simulation. The simulator checks that the origin interval ends no later than receipt, that receipt is no later than use and that even the earliest possible origin is at most one second old. It rejects out-of-order receipts and two different books with the same receipt time and generation. For two markets with intervals $[l_i,u_i]$, require

$$
\max(u_1-l_2,u_2-l_1)\le 500\ {\rm ms}.
$$

A small error bound on timestamps cannot prove simultaneous execution. Feed integrity, host clock uncertainty and missed packets still matter. The caller must use a separate simulation per contiguous replay session and advance generations on detected data gaps.

## Matched-size arbitrage

`Arbitrage` evaluates the six ordered venue pairs at a fixed quantity $Q=0.01$ BTC. Each venue starts with USD 5,000 and 0.05 BTC independently. Funds stay on the venue where a simulated trade occurred. There is no automatic transfer, credit facility or replenishment. Defaults use a taker charge $f=0.001$, an adverse selection allowance $a=0.0001$ on each leg and a rebalancing reserve $r=0.0002$ on the buy leg. Prices are USD per BTC. All dollar amounts multiply the observed quantity by the actual level price and sum across the levels consumed.

At a decision, let $X$ be the USD cost of sweeping the asks for $Q$ and $Y$ the proceeds of sweeping the bids elsewhere for $Q$. The instantaneous net estimate is

$$
\Pi = Y-X-(f+a)(X+Y)-rX.
$$

1. Require the full displayed quantity on both sides, enough BTC on the sell venue and enough USD to buy $Q$ at the limit including expenses. The buy limit is the last required ask increased by 1 bp. The sell limit is the last required bid reduced by 1 bp.
2. Commit only the eligible route with the greatest strictly positive $\Pi$. Resolve exact ties lexicographically by buy then sell venue. Count other eligible quotes for diagnostics. They earn no P&L.
3. Simulate paired immediate-or-cancel orders at the first replay assessment at least 250 ms later and at most 100 ms tardy. Reprice from the two observed books at that time, only at prices within the original limits. Do this even if the new prices imply a loss. The 1 bp price limit and 1 bp allowance measure different risks. The former bounds displayed marginal price movement and the latter is an additional expense.
4. Deduct filled quantities permanently from future displayed depth at that venue, side and price. Require a new receipt on each used venue before another order there. The rule can understate new supply at a used price and overstate it after an order moves to a different price. Individual order identities are unavailable.
5. If quantities match, charge both actual notionals, including partial fills. Two zero fills cost zero and the expected profit is lost to shortfall. Record both account changes in USD and BTC. Closed P&L refers to aggregate BTC neutrality. Inventory can still have moved across venues.
6. If quantities differ, debit the known legs and stop. Estimate a separate immediate replacement mark on the venue of the larger leg only when the opposing depth covers the entire imbalance. Include the same expenses. Never book the mark as an unwind or include it in closed profit.
7. Missing, stale, misaligned or discontinuous books at arrival and missed deadlines also stop the simulation. No fill can be inferred in that case. Known balances stay frozen and the possible incremental BTC exposure lies in $[-Q,Q]$. An unfinished order at the end of replay gets the same exposure bound. The overall net result is undefined in all unresolved cases.

Use a fixed decision schedule. For an event-driven replay, insert a timer at the pending due time even if no new book arrived. At each timer or event, apply every message received by that instant, call `settle` first, then call `check` only when the forecasting protocol calls for a decision.

~~~python
from gte_ade.v2.execution import Arbitrage

sim = Arbitrage()
for now_ns, books, is_decision in replay:
    outcome = sim.settle(now_ns, books)
    if is_decision:
        proposal = sim.check(now_ns, books)
        if proposal is not None:
            schedule_replay_tick(sim.due_ns)
report = sim.summary()
~~~

Here `replay` and `schedule_replay_tick` denote the caller's time-ordered iterator and insertion of a local simulation time. The engine never waits on the network. All constructor rates use basis points, times use integer nanoseconds and quantity uses BTC. Repeat an entire run at each assumed fee because fees can change the chosen route.

`routes` equals `eligible` plus the rejection counts. Each rejected pair has one primary reason. `gross_crosses` and `net_candidates` count eligible comparisons, including mutually exclusive alternatives. `committed` counts selected routes. `priced` includes matched and mismatched quantities with observable legs. `shortfall_usd` sums the difference between expected and closed P&L over matched settlements, including cancellations. `cash_change_usd` includes known mismatched legs. `net_usd` is available only when `complete` is true. All balances are conditional on displayed depth. Tick rounding, minimum sizes, order priority, unrelated market impact, venue withdrawal charges and transfer outages are outside this model.

## Directional counterfactual

Choose a side and horizon before reading later books. `directional` takes a separate Coinbase book for each time. `1` buys then sells. `-1` sells pre-funded BTC then buys it back. `0` stays flat. The quantity defaults to 0.01 BTC. Each call starts a separate hypothetical account. The books are the latest eligible observations by decision $t$, entry $t+250$ ms and exit $t+250$ ms $+h$. A stale decision or entry, insufficient depth on entry or insufficient starting balance means no entry and zero simulated return. A missing exit, a discontinuity after entry, inadequate closing depth or an unaffordable replacement leaves return undefined. Count these cases explicitly. Withhold complete-strategy performance if an active trade has an unknown exit.

~~~python
from gte_ade.v2.execution import directional

result = directional(1, t_ns, 5_000_000_000, book_at_t, book_at_entry, book_at_exit)
~~~

For entry and exit notionals $A,B$ and direction $s$, the gross and net results as fractions of entry notional are

$$
R_{\rm gross}=s(B-A)/A,\qquad R_{\rm net}=R_{\rm gross}-(f+a)(1+B/A).
$$

`net_bp` multiplies the fraction by 10,000. `net_by_fee_bp` reprices baseline fills at 0, 5, 10 and 25 bp per side, always retaining the adverse allowance. A stress case requiring financing is undefined. At zero fees, crossing the spread and walking the book still matter. The directional model requires full quantity on entry and exit. It has no simulated partial-fill recovery. The model assumes an unfilled entry incurs zero cost. No order rejection was observed.

Do not sum overlapping independent returns as a funded equity curve. Use prespecified nonoverlapping decisions or implement portfolio-level capital accounting. Compare forecast methods on the same decision schedule and record attempted, filled, unfilled and unresolved counts. Forecast accuracy and execution feasibility answer separate questions.

## Checks

~~~sh
uv run --locked python -m pytest -q tests/test_v2_execution.py
~~~

These tests use synthetic observations to check thresholds, fee denominators, partial fills, delayed losses, inventory exhaustion, clock bounds, finite inputs and deterministic replay. They establish implementation behavior on the specified inputs. They provide no evidence of realized profitability.
