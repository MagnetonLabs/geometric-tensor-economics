"""Render matched public results after checking the aggregate bundle. No raw data."""

from __future__ import annotations

import argparse
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Iterable

from experiments import public_check

ROOT = Path(__file__).resolve().parents[1]
VENUES = ("Coinbase", "Kraken", "Bitstamp")
H = ("1", "5", "30")
FEES = ("0", "5", "10", "25")
METHODS = {
    "A": "A · prices",
    "B": "B · prices with encodings",
    "C": "C · richer inputs",
    "D": "D · richer inputs with encodings",
    "prices_depth": "A with liquidity",
    "prices_depth_quotes": "A with liquidity and quoting",
    "without_depth": "C without liquidity",
    "without_quotes": "C without quoting",
    "without_trades": "C without trades",
    "without_coinbase": "C without Coinbase extras",
    "without_kraken": "C without Kraken extras",
    "without_bitstamp": "C without Bitstamp extras",
    "product": "C with pair products",
    "zero": "No change",
    "raw_spread": "Outside reference",
    "volume": "Volume-weighted reference",
    "kalman": "Kalman level",
    "imbalance": "Depth imbalance",
    "lead_lag": "Lead–lag regression",
    "var": "Five-lag projection",
    "linear": "Ordinary ridge",
    "geometry": "Ridge + G",
    "tensor": "Ridge + T",
    "gte": "Ridge + G + T",
    "boost": "Ordinary trees",
    "boost_gte": "Trees + G + T",
}
INFO = {
    "data_simple": "A − C · data, ordinary",
    "data_advanced": "B − D · data, encoded",
    "representation_prices": "A − B · encoding, prices",
    "representation_rich": "C − D · encoding, rich",
    "interaction": "(C − D) − (A − B) · interaction",
}
ENGINE = {
    "combined": "Ordinary ridge − full",
    "tensor": "Ridge + G − full",
    "geometry": "Ridge + T − full",
    "trees": "Ordinary trees − augmented trees",
    "zero": "No change − full",
    "winner": "Development winner − full",
}
DIAGNOSTICS = {
    "liquidity": "Add liquidity to A",
    "quote_flow_after_liquidity": "Then add quoting",
    "trades_after_both": "Then add trades and joint fields",
    "depth_conditional": "Restore liquidity to reach C",
    "quotes_conditional": "Restore quoting to reach C",
    "trades_conditional": "Restore trades to reach C",
    "coinbase_conditional": "Restore Coinbase extras to reach C",
    "kraken_conditional": "Restore Kraken extras to reach C",
    "bitstamp_conditional": "Restore Bitstamp extras to reach C",
    "source_product_control": "Add pair products to C",
}


def number(x, digits=5, *, signed=False):
    if x is None:
        return "—"
    if type(x) not in (int, float) or not math.isfinite(x):
        raise ValueError("Expected a finite number or null")
    if x == 0:
        return "0"
    if abs(x) < 10 ** (-digits):
        return format(x, ("+" if signed else "") + ".3g")
    return format(x, ("+" if signed else "") + f".{digits}f")


def effect(x):
    return number(x, signed=True)


def count(n):
    if n is None:
        return "—"
    if type(n) is not int or n < 0:
        raise ValueError("Expected a count")
    return f"{n:,}"


def when(ns):
    try:
        return datetime.fromtimestamp(ns // 10**9, UTC).strftime("%Y-%m-%d %H:%M:%S")
    except (OverflowError, ValueError, OSError) as error:
        raise ValueError("Receipt timestamp is not representable") from error


def interval(test):
    if test["lower"] is None or test["upper"] is None:
        return "—"
    return f"{effect(test['lower'])} to {effect(test['upper'])}"


def table(columns, rows: Iterable):
    def line(values):
        values = list(values)
        if len(values) != len(columns) or any(
            any(c in str(v) for c in "|\r\n") for v in values
        ):
            raise ValueError("Invalid Markdown table row")
        return "| " + " | ".join(map(str, values)) + " |"

    sep = ["---"] + ["---:"] * (len(columns) - 1)
    return "\n".join([line(columns), line(sep), *(line(row) for row in rows)])


def _load(root, run, expected):
    """Tie every displayed record to a single public_check result."""
    root = root.resolve()
    ok = public_check.check(run, root=root, expected_report_sha256=expected)
    folder = Path("benchmarks/v2") / run
    seal, dev, dq, fq, report = (
        public_check._read(root, folder, filename)
        for filename in (
            "seal",
            "development",
            "development-quality",
            "final-quality",
            "report",
        )
    )
    for record, digest in (
        (seal, ok["seal_sha256"]),
        (dev, seal["development_result_sha256"]),
        (dq, seal["quality_sha256"]),
        (fq, report["quality_sha256"]),
        (report, ok["report_sha256"]),
    ):
        if public_check._digest(record) != digest:
            raise ValueError("Aggregate changed after verification")
    _display_checks(dq, fq, report)
    return ok, seal, dev, dq, fq, report


def _display_checks(dq, fq, report):
    """Check ranges of the diagnostic fields quoted beyond the main public check."""
    integer, numeric = public_check._int, public_check._num
    for q in (dq, fq):
        integer(q["coverage"]["trade_seconds"], 0, q["scheduled_seconds"] - 1)
        for venue in q["venues"].values():
            numeric(venue["coverage"]["receipt_age_at_use_ms"]["p95"], 0, 1000)
            n = venue["book"]["events"]
            integer(venue["book"]["unchanged"], 0, n - 1)
            integer(
                venue["trade"]["repeated_trade_print"], 0, venue["trade"]["events"] - 1
            )
            age = venue["scores"]["quote_age_bounded"]
            bounded = integer(age["n"], 0, n)
            public_check._check(age, denominator=n, fraction=bounded / n)
    numeric(report["volatility_threshold_bp"], 0)
    n = report["scores"]["consensus"]["5"]["linear"]["n"]
    for j in range(3):
        edge = report["edge_diagnostics"]["5"][str(j)]
        public_check._check(edge, n=n)
        for i in range(3):
            if i == j:
                continue
            row = edge[str(i)]
            if n:
                numeric(row["avg_conditional_kl_nats"], -1e-12)
                numeric(row["observed_gain_nats"])
                numeric(edge["joint_gain_nats"])
            elif any(
                x is not None
                for x in (
                    row["avg_conditional_kl_nats"],
                    row["observed_gain_nats"],
                    edge["joint_gain_nats"],
                )
            ):
                raise ValueError("Sign diagnostic without observed paths")
    for row in report["execution"]["arbitrage"].values():
        gross = integer(row["gross_crosses"], 0, row["eligible"])
        integer(row["net_candidates"], row["committed"], gross)
    for direction in report["execution"]["direction"].values():
        path = direction["by_fee_bp"]["10"]
        if path["status"] == "ok":
            numeric(path["drawdown"], 0)
            if not direction["filled"]:
                public_check._check(path, drawdown=0.0, sharpe=None, sortino=None)
        else:
            public_check._check(path, sharpe=None, sortino=None)


def _coverage(dq, fq, dev, ok):
    rows = []
    for label, q in (("Development", dq), ("Evaluation", fq)):
        c = q["coverage"]
        rows.append(
            (
                label,
                when(q["first_receipt_utc_ns"]),
                when(q["last_receipt_utc_ns"]),
                count(q["records"]),
                count(q["scheduled_seconds"]),
                count(c["valid_seconds"]),
                count(c["six_mark_seconds"]),
                count(c["trade_seconds"]),
            )
        )
    yield table(
        [
            "Recording",
            "First UTC",
            "Last UTC",
            "Messages",
            "Seconds",
            "Valid",
            "Six marks",
            "All trade",
        ],
        rows,
    )
    yield (
        "Times are first and last local receipts to whole seconds. Message counts include "
        "clock and connection records and any closing buffer. The grid covers scheduled "
        "seconds only. A valid mark requires a current depth-ten book on all three venues. "
        "Six marks are needed for five lagged "
        "returns. All trade counts full seconds with a print on every venue, including "
        "seconds that later failed a quality screen."
    )
    rows = []
    for label, q in (("Dev", dq), ("Test", fq)):
        for name in VENUES:
            v = q["venues"][name.lower()]
            b, trade, c = v["book"], v["trade"], v["coverage"]
            rows.append(
                (
                    f"{label} · {name}",
                    count(b["events"]),
                    count(b["unchanged"]),
                    count(trade["events"]),
                    count(trade["repeated_trade_print"]),
                    count(trade["repeated_identity"]),
                    count(v["transport"]["recorder_gaps"]),
                    count(c["valid_seconds"]),
                    number(c["receipt_age_at_use_ms"]["p95"], 2),
                    number(v["scores"]["quote_age_bounded"]["fraction"], 4),
                )
            )
    yield table(
        [
            "Source",
            "Books",
            "Same view",
            "Prints",
            "Lookalikes",
            "Repeat IDs",
            "Gaps",
            "Valid s",
            "Age p95 (ms)",
            "Bounded share",
        ],
        rows,
    )
    yield (
        "Same view compares adjacent top-ten books per connection. Lookalikes share time, side, "
        "price and size with the preceding print. An ID distinguishes separate records. "
        "Age is time since local receipt at valid marks on that venue. Bounded share is the "
        "fraction of recorded books with a plausible clock interval. Zero means no bound. "
        "Bitstamp cannot qualify for execution. Full input diagnostics are in "
        "[development quality](development-quality.json) and [evaluation quality](final-quality.json)."
    )
    yield table(
        [
            "Horizon",
            "Development matched / 3,600",
            "Evaluation matched",
            "Development winner",
        ],
        [
            (
                f"{h} s",
                count(dev["pooled"]["consensus"][h]["n"]),
                count(ok["scored"][h]),
                METHODS[dev["winners"][h]],
            )
            for h in H
        ],
    )
    yield (
        "The development comparisons pool four successive 900-second validation folds, "
        "after an initial 1,800 seconds. A complete intervening path and endpoint are required. "
        "The horizon changes the matched set. Scores concern usable paths, including on the "
        "price-only side of the comparison."
    )


def _contrasts(tests, names, family):
    rows = []
    for name, label in names.items():
        c = tests["120"][family][name]
        rows.append(
            (
                label,
                effect(c["mean"]),
                interval(c),
                number(c["p_raw"], 4),
                number(c["p_holm"], 4),
                *(
                    number(tests[str(b)]["joint"][name]["p_holm"], 4)
                    for b in (60, 120, 300)
                ),
            )
        )
    m = {"engine": 18, "information": 5}[family]
    return table(
        [
            "Control − alternative",
            "Gain (bp²)",
            "95% interval",
            "Raw p",
            f"Holm {m}",
            "23 at 60 s",
            "23 at 120 s",
            "23 at 300 s",
        ],
        rows,
    )


def _tests(report, dev):
    tests = report["tests"]
    yield "## Five-second information experiment"
    yield (
        "A and B use only price history. C and D add liquidity, quote activity, trades "
        "and timing. B and D use directed distribution summaries and interaction tensors "
        "of their own inputs. Every cell uses the same ridge rule. Positive gains reduce "
        "mean squared error (MSE) of the future median log midquote change. Positive "
        "interaction means the representation gain rises with the richer input set."
    )
    yield table(
        [
            "Cell",
            "Development MSE",
            "Evaluation MSE",
            "Evaluation MAE",
            "Evaluation Coinbase MSE",
        ],
        [
            (
                METHODS[k],
                number(dev["pooled"]["consensus"]["5"]["mse_bp2"][k]),
                number(report["scores"]["consensus"]["5"][k]["mse_bp2"]),
                number(report["scores"]["consensus"]["5"][k]["mae_bp"]),
                number(report["scores"]["coinbase"]["5"][k]["mse_bp2"]),
            )
            for k in "ABCD"
        ],
    )
    yield (
        "MSE is in bp² and mean absolute error (MAE) in bp. All contrast tables use 4,999 "
        "paired draws of circular time blocks. Intervals are pointwise 95% percentiles. "
        "Two-sided raw p and within-family Holm use 120-second blocks. The last three "
        "columns apply Holm across all 23 tests at the indicated block lengths. "
        "Joint claims use the 120-second column. Percentile intervals and centered tests can disagree."
    )
    yield _contrasts(tests, INFO, "information")
    a = tests["factorial_bp2"]
    yield (
        f"Average contribution of data {effect(a['average_data'])} bp². Average contribution "
        f"of representation {effect(a['average_representation'])} bp². Their sum before "
        f"rounding equals A − D, {effect(a['total'])} bp². These are paired fitted differences. "
        "More features can raise estimation error."
    )
    yield "## Descriptive source comparisons"
    yield (
        "The first three rows add groups in order. The next six restore a group after "
        "removing it and dependent fields. Venue omissions retain all prices. The last "
        "row adds centered products as a simple interaction control. Intervals are "
        "pointwise diagnostics, outside the 23 tests."
    )
    yield table(
        ["Comparison", "Gain (bp²)", "95% interval"],
        [
            (
                v,
                effect(tests["information_gain_bp2"][k]),
                interval(tests["diagnostic_intervals"][k]),
            )
            for k, v in DIAGNOSTICS.items()
        ],
    )
    yield "## Comparison with conventional methods"
    yield (
        "Full means ridge with the G and T blocks of the original V2 design. "
        "G includes distances between book distributions, which are excluded in A to D. "
        "Full uses market codes, while D uses price and market codes. The tree comparison "
        "adds both blocks to the same tree learner. The six contrasts at each horizon "
        "form the family of 18. Repeated comparisons stay in the family."
    )
    yield _contrasts(
        tests,
        {f"{h}_{k}": f"{h} s · {v}" for h in H for k, v in ENGINE.items()},
        "engine",
    )


def _summary(report):
    g = report["gating"]
    yield "## Decision rules"
    yield table(
        ["Required evidence", "Outcome"],
        [
            (label, "Met" if g[key] else "Unmet")
            for key, label in (
                (
                    "original_gate",
                    "Five-second full model against ridge, no change and the selected control",
                ),
                (
                    "jointly_supported_representation",
                    "Joint support including C versus D",
                ),
                (
                    "tensor_increment",
                    "Incremental tensor contribution under the joint rules",
                ),
                (
                    "across_learner_families",
                    "Support for both ridge and trees under the joint rules",
                ),
            )
        ],
    )
    ratio = g["primary_relative_gain"]
    pct = "unavailable" if ratio is None else f"{effect(100 * ratio)}%"
    yield (
        f"The full model’s relative reduction in five-second consensus MSE versus ordinary ridge was {pct}. "
        "The original rule requires at least 1% and three favorable corrected tests. The "
        "joint rule requires those three plus C − D after correction over 23. The last two "
        "decisions also require their specific incremental test. See the "
        "[protocol](../../../experiments/v2-protocol.md), [four-cell design](../../../experiments/information-protocol.md) "
        "and [amendment](../../../experiments/v2-amendment.md). These rules concern prediction. "
        "No rule establishes trading profit or an identified fundamental value."
    )


def _power(dev, g):
    plan = dev["planning"]
    yield "## Development-based sample size"
    yield (
        "The first row sets the duration. It uses the variability and dependence of "
        "out-of-fold paired differences at a 1% reduction in development ridge MSE. "
        "The other rows use 1% of A MSE except for C − D, which uses 1% of C. "
        "The power targets are 80% with Bonferroni cutoffs for 18 and five respectively. "
        "They assume similar variance and availability. These are planning approximations, "
        "with no guarantee of joint power or of future precision."
    )

    def row(label, p, shortfall):
        if p["status"] == "unavailable_reference":
            return (label, "—", "—", "—", "—")
        return (
            label,
            number(p.get("effect")),
            number(p.get("effective_n"), 1),
            count(p["required_seconds"]),
            count(shortfall),
        )

    yield table(
        [
            "Comparison",
            "Target bp²",
            "Effective development n",
            "Required s",
            "Shortfall s",
        ],
        [
            row(
                "Ordinary ridge − full", plan["primary"], g["primary_shortfall_seconds"]
            ),
            *(
                row(
                    label,
                    plan["information"][key],
                    g["information_shortfall_seconds"][key],
                )
                for key, label in INFO.items()
            ),
        ],
    )


def _forecasts(report):
    yield "## All forecast errors"
    yield (
        "MSE in bp². Read horizontally for the three horizons and the two targets. "
        "No change is also the driftless random walk forecast. No model is selected on these rows."
    )
    scores = report["scores"]
    yield table(
        ["Method", *(f"{label} {h} s" for label in ("Median", "Coinbase") for h in H)],
        [
            (
                label,
                *(
                    number(scores[t][h][k]["mse_bp2"])
                    for t in ("consensus", "coinbase")
                    for h in H
                ),
            )
            for k, label in METHODS.items()
        ],
    )
    yield "## Direction, calibration and activity"
    yield (
        "Five-second median. Sign accuracy excludes ties in either series. Up is strictly positive. "
        "Reversal uses the latest nonzero direction when available. Lower Brier scores mean better "
        "probability forecasts. Coverage concerns a nominal central 90% outcome interval. "
        "These frequencies and the activity split are descriptive."
    )
    rows = []
    for k, label in METHODS.items():
        x = scores["consensus"]["5"][k]
        rows.append(
            (
                label,
                number(x["hit"], 4),
                count(x["hit_n"]),
                number(x["brier"]),
                number(x["reversal"]["brier"]),
                count(x["reversal"]["n"]),
                number(x["interval_coverage"], 4),
                number(x["interval_width_bp"], 4),
            )
        )
    yield table(
        [
            "Method",
            "Sign accuracy",
            "Non-ties",
            "Up Brier",
            "Reversal Brier",
            "Reversal n",
            "Coverage",
            "Width bp",
        ],
        rows,
    )
    low, high = (report["regimes"]["consensus"]["5"][v] for v in ("low", "high"))
    yield (
        "The activity split uses the development median of recent absolute variation "
        f"({number(report['volatility_threshold_bp'])} bp). The lower group includes ties. "
        f"Matched counts are {count(low['n'])} and {count(high['n'])}."
    )
    yield table(
        ["Method", "Low MSE", "High MSE"],
        [
            (METHODS[k], number(low["mse_bp2"][k]), number(high["mse_bp2"][k]))
            for k in (
                *"ABCD",
                "zero",
                "imbalance",
                "linear",
                "gte",
                "boost",
                "boost_gte",
            )
        ],
    )
    yield (
        "First absolute move of at least one log bp within 30 seconds. The empirical "
        "distribution is fixed by target and development activity group. Counts include "
        "unresolved paths. Brier is the sum over five classes averaged across decisions."
    )
    rows = []
    for t, target in (("consensus", "Median"), ("coinbase", "Coinbase")):
        for level in ("low", "high"):
            x = report["time_to_movement"][t][level]
            rows.append(
                (
                    target + " · " + level,
                    count(x["n"]),
                    *(count(i) for i in x["observed"]),
                    number(x["brier"]),
                )
            )
    yield table(
        ["Target", "Inputs", "1 s", "2–5 s", "6–30 s", "No hit", "Unresolved", "Brier"],
        rows,
    )


def _laws(report):
    yield "## Directional information diagnostics"
    yield (
        "Each target law predicts its own five-second sign. Conditional KL measures "
        "how far a fitted forecast moves when given one source. Log gain measures how "
        "well that change predicts the observed sign versus the fitted target prior. "
        "Both are averaged in nats. The two-source log gain repeats once per target. "
        "These empirical scores can be negative even when the fitted divergence is positive."
    )
    rows = []
    for j, target in enumerate(VENUES):
        law = report["edge_diagnostics"]["5"][str(j)]
        for i, source in enumerate(VENUES):
            if i == j:
                continue
            d = law[str(i)]
            rows.append(
                (
                    f"{source} → {target}",
                    count(law["n"]),
                    number(d["avg_conditional_kl_nats"], 6),
                    number(d["observed_gain_nats"], 6),
                    number(law["joint_gain_nats"], 6),
                )
            )
    yield table(
        ["Direction", "Matched n", "Conditional KL", "Log gain", "Two-source log gain"],
        rows,
    )


def _cash(execution):
    yield "## Directional paper trading"
    yield (
        "Five-second Coinbase forecasts on ten-second slots. The trigger is 22 bp plus "
        "the observed spread. The hypothetical size is 0.01 BTC. Entry and exit use "
        "displayed depth at a 250 ms delay. Fees are bp per leg. All scenarios retain "
        "a further 1 bp allowance per leg. A missing close withholds dependent totals. "
        "An idle strategy has zero cash change and no observed evidence of profitable fills."
    )
    directions = execution["direction"]
    rows = []
    for k, name in METHODS.items():
        x = directions[k]
        rows.append(
            (
                name,
                count(x["unavailable"]),
                count(x["flat"]),
                count(x["attempts"]),
                count(x["filled"]),
                count(x["unfilled"]),
                count(x["unresolved"]),
                *(number(x["usd"][f], 4) for f in FEES),
            )
        )
    yield table(
        [
            "Method",
            "Unavailable",
            "Flat",
            "Attempts",
            "Filled",
            "Unfilled",
            "Open",
            *(f"Net USD at {f}" for f in FEES),
        ],
        rows,
    )
    yield (
        "At 10 bp per leg, turnover, fees and the adverse allowance are USD. "
        "Returns and drawdown divide cash changes by USD 5,000. They exclude "
        "returns on prefunded BTC inventory. Risk ratios use unannualized ten-second "
        "increments including flat periods and are undefined at zero denominators."
    )
    rows = []
    for k, name in METHODS.items():
        x = directions[k]
        b = x["by_fee_bp"]["10"]
        rows.append(
            (
                name,
                *(
                    number(x["usd"][v], 4)
                    for v in ("turnover", "gross", "fees", "adverse")
                ),
                *(number(b[v], 6) for v in ("net", "drawdown", "sharpe", "sortino")),
            )
        )
    yield table(
        [
            "Method",
            "Turnover",
            "Gross",
            "Fees",
            "Adverse",
            "Net fraction",
            "Drawdown",
            "Sharpe",
            "Sortino",
        ],
        rows,
    )
    yield "## Matched-size arbitrage"
    yield (
        "The separate route simulation chooses at most one positive estimated route at "
        "each decision and reprices both orders after 250 ms. It reruns route selection "
        "at each fee with independent initial balances. The allowance is 1 bp per leg "
        "plus a 2 bp rebalancing reserve on the purchase. Eligible comparisons overlap. "
        "A mismatch or unknown fill withholds net profit. No exchange received an order."
    )
    rows = []
    for fee in FEES:
        a = execution["arbitrage"][fee]
        rows.append(
            (
                fee,
                *(
                    count(a[k])
                    for k in (
                        "routes",
                        "eligible",
                        "gross_crosses",
                        "net_candidates",
                        "committed",
                        "full",
                        "partial",
                        "unfilled",
                        "mismatched",
                        "unobservable",
                    )
                ),
                number(a["net_usd"], 4),
            )
        )
    yield table(
        [
            "Fee bp",
            "Routes",
            "Eligible",
            "Gross positive",
            "Net positive",
            "Committed",
            "Full",
            "Partial",
            "No fill",
            "Unequal",
            "Unknown",
            "Net USD",
        ],
        rows,
    )
    yield (
        "The [execution specification](../../../docs/v2-execution.md) details clock restrictions, "
        "inventory and delayed partial fills. During a window every matched-strategy fill "
        "permanently reduces available depth at that venue, side and price, even on a new "
        "connection. This can understate replenishment. Acquisition, infrastructure and "
        "license costs are unknown. A subscription price requires a separate analysis."
    )


def render(run, *, root=ROOT, expected=None):
    ok, seal, dev, dq, fq, report = _load(root, run, expected)
    simulated = (
        seal["development"].startswith("simulation_")
        or (root / "SYNTHETIC_ONLY").is_file()
    )
    pieces = [
        f"# GTE-ADE V2 · {run}",
        *(
            ["**Synthetic pipeline demonstration. No market results.**"]
            if simulated
            else []
        ),
        "This report summarizes one BTC/USD campaign. The five-second median log midquote "
        "change is the primary observable. A lower squared error, a better probability "
        "forecast and a profitable trade are separate findings. A dash denotes an unavailable value.",
        "## What reached the receiver",
        *_coverage(dq, fq, dev, ok),
        *_tests(report, dev),
        *_summary(report),
        *_power(dev, report["gating"]),
        *_forecasts(report),
        *_laws(report),
        *_cash(report["execution"]),
        "## Reproduction",
        "Run the [public checks](../../../docs/public-check.md) on this checkout. "
        "The generator reads only the linked aggregate bundle after checking it. "
        "The private [recording and forecast replay](../../../docs/v2-runbook.md) requires "
        "the original observations. A public arithmetic check cannot validate a receipt or a fill.",
        f"~~~sh\npython3 -m experiments.v2_report --run {run} --check\n~~~",
        "[Development](development.json) · [Seal](seal.json) · [Request](request.json) · "
        "[Close](recorded.json) · [Evaluation](report.json)",
        f"Canonical report SHA-256 \u0060{ok['report_sha256']}\u0060",
    ]
    return "\n\n".join(pieces) + "\n"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run", required=True)
    p.add_argument(
        "--check",
        action="store_true",
        help="Compare against the saved benchmark README",
    )
    p.add_argument("--expect-report-sha256")
    args = p.parse_args()
    try:
        text = render(args.run, expected=args.expect_report_sha256)
        if args.check:
            folder = Path("benchmarks/v2") / args.run
            if (
                public_check._file(ROOT, folder / "README.md").read_bytes()
                != text.encode()
            ):
                raise ValueError("Benchmark document differs from aggregate rendering")
            print("Matched published benchmark tables")
        else:
            # Always emit canonical UTF-8 and LF, including on Windows.
            import sys

            sys.stdout.buffer.write(text.encode("utf-8"))
    except (KeyError, ValueError, TypeError, OSError, ArithmeticError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
