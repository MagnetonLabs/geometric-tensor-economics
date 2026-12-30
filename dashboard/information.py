"""Explore public evidence locally. This module never opens exchange recordings."""

import hashlib
import json
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from experiments import public_check, v2_repeat, v2_report
from gte_ade.data.registry import validate_registry

CELLS = {
    "A": ("Price history", "Ridge"),
    "B": ("Price history", "Ridge + geometry + tensor"),
    "C": ("Prices, books, trades and timing", "Ridge"),
    "D": ("Prices, books, trades and timing", "Ridge + geometry + tensor"),
}
EFFECTS = {
    "data_simple": "Richer inputs · A − C",
    "data_advanced": "Richer inputs · B − D",
    "representation_prices": "Representation · A − B",
    "representation_rich": "Representation · C − D",
    "interaction": "Interaction · (C − D) − (A − B)",
}
WINDOWS = {
    "first": "First · primary evaluation",
    "second": "Second · descriptive stress test",
}
GATES = {
    "original_gate": "V2 against linear, no change and development winner",
    "jointly_supported_representation": "Joint test including C versus D",
    "tensor_increment": "Tensor beyond geometry, conditional on joint support",
    "across_learner_families": "Also improves boosted trees",
}
EVIDENCE_ERRORS = (
    KeyError,
    ValueError,
    TypeError,
    OSError,
    ArithmeticError,
    RecursionError,
    AttributeError,
    IndexError,
)
SOURCE_EFFECTS = {
    "liquidity": "Add depth to prices",
    "quote_flow_after_liquidity": "Then add quote flow",
    "trades_after_both": "Then add trades and joint fields",
    "depth_conditional": "Restore depth",
    "quotes_conditional": "Restore quotes",
    "trades_conditional": "Restore trades",
    **{
        k + "_conditional": "Restore " + k.title() + " non-price fields"
        for k in ("coinbase", "kraken", "bitstamp")
    },
    "source_product_control": "Add the simple product to C",
}
REPO = "https://github.com/MagnetonLabs/geometric-tensor-economics/blob/main/"
VIEW = [
    "Information value",
    "Source registry",
    "Same-trade timing",
    "Quote screens",
    "Hourly pilot",
]


def _digest(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def _read(project, filename):
    """Read only fixed aggregate files under this checkout."""
    path = project / filename
    if (
        not path.is_relative_to(project)
        or path.resolve() != path
        or (path.exists() and not path.is_file())
    ):
        raise ValueError("Unsafe aggregate")

    def unique(items):
        if len(dict(items)) != len(items):
            raise ValueError("Duplicate field")
        return dict(items)

    result = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    if not isinstance(result, dict):
        raise ValueError("Expected an object")
    _digest(result)  # reject nonfinite values, including exponent overflows
    return result


def _metrics(*pairs):
    for col, (label, value) in zip(st.columns(len(pairs)), pairs, strict=True):
        col.metric(
            label,
            "—" if value is None else f"{value:,}" if isinstance(value, int) else value,
        )


def _table(rows, formats=None):
    frame = pd.DataFrame.from_records(rows)
    st.dataframe(
        frame.style.format(formats or {}, na_rep="—"),
        hide_index=True,
        width="stretch",
    )


def _registry(project):
    st.title("Source registry")
    data = _read(project, "config/information-sources.json")
    sources = list(validate_registry(data).values())
    st.caption(
        f"Inventory at {data['as_of_utc']}. A collection path can repeat or transform the same event. Different lineages can still overlap."
    )
    categories = ("archived", "observed", "tested", "proposed")
    _metrics(*[(s.title(), sum(r["status"] == s for r in sources)) for s in categories])
    st.caption(
        "Archived inputs have supporting digests. Observed means a response arrived. Tested means a fixture exercised the adapter. Proposed paths await collection."
    )
    left, right = st.columns(2)
    status = left.selectbox("Evidence", ["All", *categories])
    origin = right.selectbox("Origin", ["All", "primary", "distributor", "derived"])
    query = st.text_input("Search provider, path, instrument or channel")
    filtered = [
        r
        for r in sources
        if status in ("All", r["status"])
        and origin in ("All", r["origin"])
        and all(
            word
            in " ".join(
                r[k] for k in ("id", "venue", "lineage", "instrument", "channel")
            ).lower()
            for word in query.lower().split()
        )
    ]
    if not filtered:
        st.info("No matching paths. Clear the search or broaden the filters.")
        return
    picked = st.selectbox("Collection path", [r["id"] for r in filtered])
    source = next(r for r in filtered if r["id"] == picked)
    peers = [r for r in sources if r["lineage"] == source["lineage"]]
    st.subheader("All paths in this lineage")
    st.caption(
        "Also includes paths outside the filters. The identity rule determines what can be matched."
    )
    _table(
        [
            {
                "Path": r["id"],
                "Evidence": r["status"],
                "Origin": r["origin"],
                "Channel": r["channel"],
            }
            for r in peers
        ]
    )
    st.subheader(picked)
    for k in (
        "availability",
        "coverage",
        "identity",
        "checks",
        "limitations",
        "restrictions",
    ):
        st.markdown(f"**{k.title()}**  ·  {source[k]}")
    cost = source["cost_usd"]
    st.markdown(
        "**Acquisition cost**  ·  "
        + ("Unknown" if cost is None else f"USD {cost} · {source['cost_basis']}")
    )
    st.link_button("Provider reference", source["reference"])
    if source["evidence"]:
        st.link_button("Project evidence", REPO + source["evidence"])


def _overlap(project):
    st.title("Same trade, two delivery paths")
    data = _read(project, "benchmarks/overlap/report.json")
    overlap, fields, times = (
        data["overlap"],
        data["fields"],
        data["rest_minus_ws_first_receipt_ms"],
    )
    plan = data["plan"]
    st.caption(
        f"Coinbase Exchange · {plan['pair']} · {plan['seconds']} seconds from {data['start_utc']}. REST requested every {plan['period']} seconds. A separate check outside V2."
    )
    _metrics(
        ("Interior IDs", overlap["union"]),
        ("On both paths", overlap["both"]),
        ("WebSocket only", overlap["websocket_only"]),
        ("REST only", overlap["rest_only"]),
    )
    st.subheader("When was each trade first visible here?")
    stats = []
    for name, label in (("websocket", "WebSocket"), ("rest", "REST")):
        r = data[name]
        ages = r["first_apparent_age_ms"]
        stats.append(
            {
                "Path": label,
                "Interior IDs": r["interior_ids"],
                "First arrivals timed": ages["n"],
                "0–1 s old": r["first_fresh"],
                "Median age (ms)": ages["median"],
                "95th percentile (ms)": ages["p95"],
            }
        )
    chart_data = pd.DataFrame(stats).dropna(subset=["Median age (ms)"])
    if not chart_data.empty:
        chart = (
            alt.Chart(chart_data)
            .mark_bar(color="#11645b", size=20)
            .encode(
                y=alt.Y("Path:N", title=None, sort=["WebSocket", "REST"]),
                x=alt.X(
                    "Median age (ms):Q",
                    title="Median age at receipt (ms)",
                    axis=alt.Axis(tickCount=5),
                ),
                tooltip=["Path:N", alt.Tooltip("Median age (ms):Q", format=",.2f")],
            )
        )
        st.altair_chart(chart.properties(height=156), width="stretch")
    _table(stats, {"Median age (ms)": "{:,.2f}", "95th percentile (ms)": "{:,.2f}"})
    st.caption(
        f"Apparent age includes clock offset and polling. Interior IDs exclude boundary periods using both feeds’ trade IDs at {plan['trim']} and {plan['seconds'] - plan['trim']} seconds."
    )
    st.subheader("Agreement and delay")
    _metrics(
        ("Compared IDs", overlap["compared"]),
        ("Price, size and side match", fields["same_price_size_side"]),
        ("Also exact timestamp", fields["exact_match"]),
    )
    lag = times["median"]
    if lag is None:
        st.info("No comparable first-receipt timestamps.")
    else:
        st.markdown(
            f"Median REST minus WebSocket receipt was **{lag:+,.2f} ms** across {times['n']:,} paired IDs. A positive delay means the socket arrived first."
        )
    st.caption(
        "The paired delay uses matching price, size and maker side with source times less than 1 ms apart. A faster delivery gives no evidence of independent news or a profitable trade."
    )
    with st.expander("Whole recording, including boundary IDs"):
        _table(
            [
                {
                    "Path": k,
                    "Deliveries": data[k]["all_deliveries"],
                    "Distinct IDs": data[k]["all_distinct_ids"],
                    "Repeated": data[k]["all_repeats_of_first"],
                    "Conflicting": data[k]["all_conflicting_deliveries"],
                }
                for k in ("websocket", "rest")
            ]
        )
        st.caption(
            "REST pages can include trades before the session. An ID missing from both feeds cannot be confirmed from this comparison."
        )
    st.link_button("Receipt protocol", REPO + "docs/receipt-overlap.md")


def _books(project):
    st.title("Did the spread survive costs?")
    data = _read(project, "benchmarks/books/report.json")
    st.caption(
        f"{data['scheduled']:,} ten-second slots from {data['first_slot']} · {data['quantity_btc']} BTC · Coinbase, Bitstamp and Bitfinex. This is a separate quote study."
    )
    routes = data["routes"]
    summary = routes["all"]
    _metrics(
        ("Eligible quotes", summary["status"].get("eligible", 0)),
        ("Gross positive", summary["gross"]["positive"]),
        ("Net positive", summary["net"]["positive"]),
    )
    st.caption(
        "Each route is an alternative. Both legs use displayed depth. The net screen charges 10 bp per side plus a 1 bp per-leg adverse allowance and 2 bp on the buy for rebalancing. No fills were observed."
    )
    key = st.radio("Spread to recheck", ["gross", "net"], horizontal=True)
    _table(
        [
            {
                "Buy → sell": name.replace("->", " → ").title(),
                "Eligible": row["status"].get("eligible", 0),
                "Positive": row[key]["positive"],
                "Rechecked": row[key]["checked"],
                "Still positive": row[key]["retained"],
                "Best net (USD)": row["net_usd"]["max"],
                "Best break-even fee (bp)": row["break_even_fee_bp"]["max"],
            }
            for name, row in routes.items()
            if name != "all"
        ],
        {"Best net (USD)": "{:+.4f}", "Best break-even fee (bp)": "{:.3f}"},
    )
    st.caption(
        "Rechecks require the same route and two newer observations. Break-even is the equal fee per side after reserves. Both right-hand columns always include reserves."
    )
    st.subheader("Where did the gap close?")
    fc = data["forecast"]
    st.caption(
        f"{fc['valid_triples']} slots qualified on all three venues. {fc['scored_transitions']} of {data['scheduled'] - 1} adjacent transitions were scored. Pooled outcomes share market moves."
    )
    _table(
        [
            {"Target": k.title(), "Observations": fc[k]["n"], **fc[k]["mse_bp2"]}
            for k in ("coinbase", "bitstamp", "bitfinex", "pooled")
        ],
        dict.fromkeys(["zero", "half", "pair", "gte"], "{:.3f}"),
    )
    st.caption(
        "Mean squared error in log bp². Zero predicts no change. Half applies half the outside gap. Pair and GTE apply independent and shared adjustments."
    )
    venue = st.selectbox("Target venue", ["coinbase", "bitstamp", "bitfinex"])
    move = data["exploratory"]["one_step"][venue]
    hit = data["exploratory"]["half_close"][venue]
    _table(
        [
            {"Contribution to closure": label, "Mean (bp)": move[k]["mean"]}
            for k, label in (
                ("target_contribution_bp", "Target movement"),
                ("outside_reversal_bp", "Outside movement"),
                ("signed_closure_bp", "Net closure"),
            )
        ],
        {"Mean (bp)": "{:+.4f}"},
    )
    st.caption(
        f"{move['narrowed']} of {move['n_nonzero']} nonzero gaps narrowed on the next observation. We observed {hit['hits']} half-closures in {hit['starts']} starts within 60 seconds. Interrupted or incomplete paths limit timing estimates."
    )
    st.link_button("Quote study", REPO + "benchmarks/books/README.md")


def _venue_rows(source):
    """Check displayed ages and clock fractions before exposing any scores."""
    if set(source["venues"]) != {"coinbase", "kraken", "bitstamp"}:
        raise ValueError("Unexpected venues")
    data = []
    for name, r in source["venues"].items():
        ages = r["coverage"]["receipt_age_at_use_ms"]
        age = ages["p95"]
        books = r["book"]["events"]
        clock = r["scores"]["quote_age_bounded"]
        share = clock["fraction"]
        if (
            type(ages["n"]) is not int
            or ages["n"] != r["coverage"]["valid_seconds"]
            or ages["n"] < 1
            or type(age) not in (float, int)
            or not 0 <= age <= 1000
            or type(clock["n"]) is not int
            or type(clock["denominator"]) is not int
            or clock["denominator"] != books
            or books <= 0
            or not 0 <= clock["n"] <= books
            or type(share) not in (float, int)
            or share != clock["n"] / books
        ):
            raise ValueError("Inconsistent receipt ages or clock bounds")
        data.append(
            {
                "Venue": name.title(),
                "Books": r["book"]["events"],
                "Trades": r["trade"]["events"],
                "Replay gaps": r["transport"]["recorder_gaps"],
                "Valid s": r["coverage"]["valid_seconds"],
                "Six-mark s": r["coverage"]["six_mark_seconds"],
                "95th age (ms)": age,
                "Clock bounded": share,
                "Trade ID repeats": r["trade"]["repeated_identity"],
                "Conflicting IDs": r["trade"]["identity_conflict"],
            }
        )
    return data


def _coverage(source, rows):
    cov = source["coverage"]
    _metrics(
        ("Scheduled seconds", source["scheduled_seconds"]),
        ("Jointly valid", cov["valid_seconds"]),
        ("Six consecutive marks", cov["six_mark_seconds"]),
    )
    _table(rows, {"95th age (ms)": "{:.2f}", "Clock bounded": "{:.1%}"})
    st.caption(
        "Age is measured since receipt at valid marks. Clock bounded is the share of book messages with a plausible source-time interval. Counts cover the entire recording. Each eligible forecast also needs a complete future path for scoring."
    )
    if cov["causes"]:
        st.caption(
            "Excluded seconds by first reason · "
            + " · ".join(
                f"{k.replace('_', ' ')} {v:,}" for k, v in cov["causes"].items()
            )
        )


def _effects(report):
    tests = report["tests"]
    st.subheader("Which ingredient helped?")
    st.caption(
        "Five-second consensus only. Positive values mean a reduction in mean squared error. A positive interaction means the representation helped more, or hurt less, on richer inputs."
    )
    block = st.radio(
        "Block length in seconds", ["60", "120", "300"], index=1, horizontal=True
    )
    if block != "120":
        st.caption(
            "Sensitivity analysis. The prespecified decision uses 120-second blocks."
        )
    joint = tests[block]["joint"]
    rows = [
        {
            "Contrast": label,
            "Gain": joint[key]["mean"],
            "Low": joint[key]["lower"],
            "High": joint[key]["upper"],
            "Holm p (5)": tests[block]["information"][key]["p_holm"],
            "Holm p (23)": joint[key]["p_holm"],
            "Test": joint[key]["status"].replace("_", " "),
        }
        for key, label in EFFECTS.items()
    ]
    chart_data = pd.DataFrame(rows).dropna(subset=["Gain"])
    if not chart_data.empty:
        y = alt.Y(
            "Contrast:N",
            sort=list(EFFECTS.values()),
            axis=alt.Axis(title=None, labelLimit=170),
        )
        base = alt.Chart(chart_data).encode(
            y=y, tooltip=["Contrast:N", "Gain:Q", "Low:Q", "High:Q"]
        )
        ci = base.mark_rule(color="#557772", size=2).encode(
            x=alt.X("Low:Q", title="MSE reduction (bp²)", scale=alt.Scale(zero=True)),
            x2="High:Q",
        )
        dots = base.mark_point(color="#11645b", filled=True, size=75).encode(x="Gain:Q")
        zero = (
            alt.Chart(pd.DataFrame({"zero": [0]}))
            .mark_rule(color="#ad572f", strokeDash=[4, 4])
            .encode(x=alt.X("zero:Q", title="MSE reduction (bp²)"))
        )
        st.altair_chart((zero + ci + dots).properties(height=265), width="stretch")
    _table(
        rows,
        dict.fromkeys(["Gain", "Low", "High", "Holm p (5)", "Holm p (23)"], "{:.5g}"),
    )
    st.caption(
        "Pointwise 95% block intervals in log bp². Interpret the joint family of 23 tests for attribution. Missing intervals or p-values indicate an untestable comparison. Development estimates can understate the time required in another session."
    )
    with st.expander("Original V2 contrasts at all horizons"):
        _table(
            [
                {
                    "Horizon (s)": int(h),
                    "Contrast": label,
                    "Gain (bp²)": row["mean"],
                    "Low": row["lower"],
                    "High": row["upper"],
                    "Holm p (18)": row["p_holm"],
                    "Holm p (23)": joint[key]["p_holm"],
                }
                for h in v2_report.H
                for name, label in v2_report.ENGINE.items()
                for key in [f"{h}_{name}"]
                for row in [tests[block]["engine"][key]]
            ],
            dict.fromkeys(
                ["Gain (bp²)", "Low", "High", "Holm p (18)", "Holm p (23)"], "{:.5g}"
            ),
        )
    gate = report["gating"]
    with st.expander("Decision criteria and planning shortfalls"):
        _table([{"Criterion": label, "Met": gate[k]} for k, label in GATES.items()])
        _table(
            [
                {
                    "Comparison": "Original V2",
                    "Seconds short": gate["primary_shortfall_seconds"],
                },
                *[
                    {
                        "Comparison": label,
                        "Seconds short": gate["information_shortfall_seconds"][k],
                    }
                    for k, label in EFFECTS.items()
                ],
            ]
        )
        st.caption(
            "The original V2 uses additional order book shape information. A–D exclude these extra distances. The planned duration targets one forecast test. A zero shortfall cannot guarantee adequate power or positive returns."
        )
    st.subheader("What does a source add?")
    details = tests["diagnostic_intervals"]
    _table(
        [
            {
                "Comparison": label,
                "Gain (bp²)": details[key]["mean"],
                "Low": details[key]["lower"],
                "High": details[key]["upper"],
                "Pairs": details[key]["n"],
            }
            for key, label in SOURCE_EFFECTS.items()
        ],
        dict.fromkeys(["Gain (bp²)", "Low", "High"], "{:.5g}"),
    )
    st.caption(
        "The first three increments depend on order. Restoring a group compares C with C lacking that group and dependent fields. A venue’s price history stays in both fits. The product is a separate control. Intervals use 120-second blocks and are descriptive."
    )


def _models(report):
    st.subheader("Forecast comparison")
    left, right = st.columns(2)
    target = left.selectbox("Forecast target", ["consensus", "coinbase"])
    h = right.selectbox("Horizon in seconds", ["1", "5", "30"], index=1)
    scores = report["scores"][target][h]
    rows = [
        {
            "Model": k,
            "Scored": row["n"],
            "MSE (bp²)": row["mse_bp2"],
            "MAE (bp)": row["mae_bp"],
            "Sign accuracy": row["hit"],
            "Non-ties": row["hit_n"],
            "Up Brier": row["brier"],
            "Reversal Brier": row["reversal"]["brier"],
            "90% interval coverage": row["interval_coverage"],
        }
        for k, row in scores.items()
    ]
    _table(
        rows,
        dict.fromkeys(["MSE (bp²)", "MAE (bp)", "Up Brier", "Reversal Brier"], "{:.6g}")
        | dict.fromkeys(["Sign accuracy", "90% interval coverage"], "{:.2%}"),
    )
    st.caption(
        "All models share the same eligible seconds at a given target and horizon. Signs exclude ties. Brier scores measure probability error. Lower error is better. The primary target is the five-second consensus change, a market proxy for value."
    )


def _paper(report):
    st.subheader("Simulated execution")
    st.caption(
        "Coinbase directional decisions use 0.01 BTC and a five-second horizon. The fixed trigger is 22 bp plus the spread. Both entry and exit include a 250 ms delay. The fee slider reprices the same signals."
    )
    fee = st.select_slider(
        "One-way fee in bp", options=["0", "5", "10", "25"], value="10"
    )
    fills = report["execution"]
    directions = fills["direction"]
    _table(
        [
            {
                "Forecast": k,
                "Attempts": r["attempts"],
                "Filled": r["filled"],
                "Unfilled": r["unfilled"],
                "Unresolved": r["unresolved"],
                "Net (USD)": None if r["unresolved"] else r["usd"][fee],
            }
            for k in [*CELLS, "linear", "gte", "boost", "boost_gte", "zero"]
            for r in [directions[k]]
        ],
        {"Net (USD)": "{:+.5g}"},
    )
    st.caption(
        "No attempts give no evidence about profitable fills. Unresolved exits or infeasible repricing withhold net P&L. Feed fees and infrastructure costs are unknown."
    )
    arb = fills["arbitrage"][fee]
    st.markdown("**Matched-size arbitrage**")
    st.caption(
        "Route selection reruns for each fee. Bitstamp lacks the clock bound required for execution. No orders reach an exchange."
    )
    _metrics(
        ("Eligible routes", arb["eligible"]),
        ("Committed", arb["committed"]),
        ("Full pairs", arb["full"]),
        (
            "Net (USD)",
            f"{arb['net_usd']:+.5g}"
            if arb["complete"] and arb["net_usd"] is not None
            else None,
        ),
    )
    if not arb["complete"]:
        st.warning("A route is unresolved. The net result is unavailable.")
    elif not arb["committed"]:
        st.info("No route was selected under this fee assumption.")


def _window(project, run):
    """The primary entry point alone offers the committed second window."""
    if run != "first":
        if run == "second":
            st.warning(
                "The second window is descriptive only. It cannot replace the primary."
            )
        return run, None
    base = project / "benchmarks/v2"
    if not (base / "second/seal.json").exists():
        if (base / "first/seal.json").exists():
            st.caption(
                "First window only. No later seal is available to assess repetition."
            )
        return run, None
    try:
        design = v2_repeat.design(root=project)
        if design["status"] != "matching design" or (
            design["first"],
            design["second"],
        ) != tuple(WINDOWS):
            raise ValueError("Unverified commitment")
    except EVIDENCE_ERRORS:
        st.warning(
            "The two seals and methods could not be matched. Only the primary window is available. Repetition is unassessed."
        )
        return run, None
    selection = st.selectbox("Evaluation window", list(WINDOWS.values()))
    selected = next(k for k, label in WINDOWS.items() if label == selection)
    st.caption(
        "Both seals specify the same fitted rules. Only the first window determines the primary result. The second is a descriptive stress test and cannot replace or upgrade the first."
    )
    st.link_button("Later-window protocol", REPO + "experiments/v2-repeat.md")
    return selected, design


def _comparison(project, run, report, design):
    """Bind both sides to the displayed snapshot. Never substitute a later result."""
    other = "second" if run == "first" else "first"
    path = Path("benchmarks/v2") / other / "report.json"
    other_present = (project / path).exists()
    if report is None or not other_present:
        missing = (
            "both windows"
            if report is None and not other_present
            else f"the {run if report is None else other} window"
        )
        st.info(f"Repetition is unassessed. Awaiting final evidence for {missing}.")
        return
    try:
        reports = {run: report, other: _read(project, path)}
        hashes = {k: _digest(x) for k, x in reports.items()}
        result = v2_repeat.compare(
            root=project,
            expected_first=hashes["first"],
            expected_second=hashes["second"],
        )
        if (
            result["status"] != "consistent"
            or any(result[k + "_report_sha256"] != hashes[k] for k in WINDOWS)
            or any(
                result[k] != design[k]
                for k in (
                    "first",
                    "second",
                    "shared_fit_sha256",
                    "note_sha256",
                    "scheduled_each",
                )
            )
        ):
            raise ValueError("Evidence changed")
    except EVIDENCE_ERRORS:
        st.warning(
            "The two reports could not be verified together. Repetition is unassessed. The selected window is shown separately."
        )
        return
    st.subheader("Did the effects repeat?")
    if result["delayed"]:
        st.warning(
            "Delayed handoff. The second window provides delayed descriptive evidence only."
        )
    st.caption(
        "Five-second consensus · 120-second blocks. Positive gains reduce error. The interaction compares the gains on richer and price-only inputs. Matching signs repeat if both Holm-23 p-values are at most 0.05. Opposite supported signs are reversed. Otherwise the result is unresolved. No pooled test or independent replication."
    )
    _table(
        [
            {
                "Contrast": label,
                "First gain (bp²)": pair["first"]["mean_bp2"],
                "Second gain (bp²)": pair["second"]["mean_bp2"],
                "First Holm p (23)": pair["first"]["p_holm_23"],
                "Second Holm p (23)": pair["second"]["p_holm_23"],
                "Repetition": pair["repeated"],
            }
            for key, label in EFFECTS.items()
            for pair in [result["five_second_median"][key]]
        ],
        dict.fromkeys(
            [
                "First gain (bp²)",
                "Second gain (bp²)",
                "First Holm p (23)",
                "Second Holm p (23)",
            ],
            "{:.5g}",
        ),
    )
    _table(
        [
            {
                "Criterion": label,
                "First (primary)": reports["first"]["gating"][key],
                "Second (stress)": reports["second"]["gating"][key],
                "Both": result["criteria_met_in_both"][key],
            }
            for key, label in GATES.items()
        ]
    )
    with st.expander("Timing, volatility and Monte Carlo uncertainty"):
        _metrics(
            ("Closure to request", f"{result['closure_to_request_ns'] / 1e9:.3f} s"),
            ("Receipt gap", f"{result['last_to_first_receipt_ns'] / 1e9:.3f} s"),
            ("UTC date changed", "Yes" if result["crossed_utc_date"] else "No"),
        )
        _table(
            [
                {
                    "Window": WINDOWS[k],
                    "Volatility": level,
                    "Scored seconds": row["n"],
                    "Share": row["share"],
                }
                for k in WINDOWS
                for level, row in result["volatility_five_seconds"][k].items()
            ],
            {"Share": "{:.2%}"},
        )
        st.caption(
            "Volatility uses the fixed development cutoff. The flags below identify raw p-values within two Monte Carlo standard errors of their Holm-23 step boundary. Flags do not change decisions."
        )
        for k, flags in result["monte_carlo_flags"].items():
            st.text(WINDOWS[k] + " · " + (", ".join(flags) or "No flags"))


def _value(project, run):
    st.title("What is a better observation worth?")
    st.caption(
        "BTC/USD · Coinbase, Kraken and Bitstamp · Within each window the models share decision times and future outcomes. Rich inputs include available depth, order flow, trade direction and timing."
    )
    run, design = _window(project, run)
    folder = Path("benchmarks/v2") / run
    if (
        project / folder
    ).resolve() != project / folder or not public_check.NAME.fullmatch(run):
        raise ValueError("Invalid campaign")
    report = seal = None
    if (project / folder / "report.json").exists():
        try:
            report = _read(project, folder / "report.json")
            # Bind this in-memory snapshot to the exact aggregate file the checker read.
            verified = public_check.check(
                run, root=project, expected_report_sha256=_digest(report)
            )
            quality = _read(project, folder / "final-quality.json")
            seal = _read(project, folder / "seal.json")
        except FileNotFoundError as exc:
            raise ValueError("Final evidence is incomplete") from exc
        if (
            verified["status"] != "consistent"
            or _digest(seal) != verified["seal_sha256"]
        ):
            raise ValueError("Final evidence failed verification")
        if _digest(quality) != report["quality_sha256"]:
            raise ValueError("Quality evidence changed during verification")
        rows = _venue_rows(quality)
        st.caption(
            "Held-out recording · Public digests and aggregate arithmetic checked. This check cannot replay the private observations. A dash marks an unavailable result."
        )
    elif (project / folder / "seal.json").exists():
        seal = _read(project, folder / "seal.json")
        quality = _read(project, folder / "development-quality.json")
        if seal["run"] != run or _digest(quality) != seal["quality_sha256"]:
            raise ValueError("Development evidence mismatch")
        seconds = seal["seconds"]
        if type(seconds) is not int or not 7200 <= seconds <= 43200 or seconds % 1800:
            raise ValueError("Invalid sealed duration")
        rows = _venue_rows(quality)
        st.info(
            f"Awaiting the final report. The sealed duration is {seal['seconds']:,} seconds. Only development coverage is shown."
        )
    else:
        quality = None
        st.info(
            "Awaiting the final report. The planned comparisons below contain no performance estimates."
        )
    if (project / "SYNTHETIC_ONLY").is_file() or (
        seal is not None and seal["development"].startswith("simulation_")
    ):
        st.warning("Synthetic demonstration. These values are artificial.")
    st.subheader("Four matched forecasts" + (" · " + WINDOWS[run] if design else ""))
    cells = [
        {"Cell": k, "Available observations": x, "Estimator": y}
        for k, (x, y) in CELLS.items()
    ]
    if report is not None:
        for row in cells:
            score = report["scores"]["consensus"]["5"][row["Cell"]]
            row.update({"Scored seconds": score["n"], "MSE (bp²)": score["mse_bp2"]})
    _table(cells, {"MSE (bp²)": "{:.6g}"} if report is not None else None)
    st.caption(
        "The price-only cells use the same recording with detail removed. The advanced cells add existing directed geometry and tensor features to ridge. The comparison measures predictive value in one session."
    )
    if design:
        _comparison(project, run, report, design)
    if report is not None:
        with st.expander("Coverage and source quality", expanded=True):
            _coverage(quality, rows)
        views = st.tabs(["Attribution", "Forecasts", "Paper execution"])
        for tab, view in zip(views, (_effects, _models, _paper), strict=True):
            with tab:
                view(report)
    elif quality:
        st.subheader("Development coverage")
        _coverage(quality, rows)
    st.link_button(
        "Information experiment protocol", REPO + "experiments/information-protocol.md"
    )


def choose_and_render(project, run="first"):
    choice = st.radio("Research view", VIEW, horizontal=True)
    if choice == "Hourly pilot":
        return False
    try:
        if choice == "Information value":
            _value(project, run)
        else:
            {
                "Source registry": _registry,
                "Same-trade timing": _overlap,
                "Quote screens": _books,
            }[choice](project)
    except FileNotFoundError:
        st.info(
            "The required aggregate is unavailable. Reload after the study completes."
        )
    except EVIDENCE_ERRORS:
        st.error(
            "This view could not validate the evidence. Check the aggregate files and use the matching version of the source code and protocols."
        )
    return True
