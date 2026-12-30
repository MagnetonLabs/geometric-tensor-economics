"""Read-only Streamlit explorer for public aggregates and the original pilot."""

import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT / "benchmarks"
COLORS = ["#11645b", "#ad572f", "#475a99", "#95688d", "#827325", "#293e42"]
FIELDS = ["mse", "hit", "net", "sharpe", "sortino", "drawdown", "turnover", "cost"]
SIGNALS = ["gap", "shared", "pair"]
DISTANCES = ["d01", "d02", "d12"]


def information_view():
    # The Streamlit launcher adds the script directory, not the source checkout.
    if str(PROJECT) not in sys.path:
        sys.path.insert(0, str(PROJECT))
    from dashboard.information import choose_and_render

    return choose_and_render(PROJECT)


def read_table(name, required=()):
    table = pd.read_csv(ROOT / f"{name}.csv", index_col=0)
    if name == "sensitivity":
        table.index = pd.to_numeric(table.index)
    elif name != "metrics":
        table.index = pd.to_datetime(table.index, utc=True)
    if (
        table.empty
        or table.index.has_duplicates
        or table.index.hasnans
        or set(required).difference(table.columns)
    ):
        raise ValueError(f"Check the rows and columns in {name}.csv")
    return table.apply(pd.to_numeric).replace(
        [float("inf"), -float("inf")], float("nan")
    )


def plot(frame, ylabel, *, fees=False, points=False):
    axis = "One-way fee (bp)" if fees else "Decision hour (UTC)"
    values = (
        frame.rename_axis("decision")
        .reset_index()
        .melt(id_vars="decision", var_name="series", value_name="value")
    )
    x = (
        alt.X("decision:Q", title=axis)
        if fees
        else alt.X("decision:T", title=axis, scale=alt.Scale(type="utc"))
    )
    chart = (
        alt.Chart(values)
        .mark_line(point=points, strokeWidth=2)
        .encode(
            x=x,
            y=alt.Y("value:Q", title=ylabel),
            color=alt.Color(
                "series:N",
                title=None,
                scale=alt.Scale(domain=list(frame.columns), range=COLORS),
                legend=alt.Legend(orient="bottom"),
            ),
            tooltip=[
                alt.Tooltip("decision:Q", title=axis)
                if fees
                else alt.Tooltip(
                    "utcyearmonthdatehours(decision):T",
                    title=axis,
                    format="%Y-%m-%d %H:%M",
                ),
                "series:N",
                alt.Tooltip("value:Q", title=ylabel, format=".5g"),
            ],
        )
    )
    st.altair_chart(chart.properties(height=290), width="stretch")


st.set_page_config(page_title="GTE · Information research", layout="wide")
st.html("""
<style>
.stApp, [data-testid="stHeader"] {background:#f6f6f1;color:#192d2c}
.stMainBlockContainer {max-width:1130px;padding-top:4rem}
h1, h2, h3 {letter-spacing:-.035em;color:#193c39}
[data-testid="stCaptionContainer"] {color:#526561;opacity:1}
[data-testid="stMetric"] {background:#edf0eb;border:1px solid #dde1db;
    border-radius:10px;padding:12px 16px}
.stApp a, .stApp [aria-selected="true"] {color:#11645b}
@media (max-width:600px) {
    .stApp h1 {font-size:1.9rem}
    .stApp h3 {font-size:1.3rem}
}
</style>
""")
with st.container(horizontal=True, vertical_alignment="center"):
    st.markdown("**YonedaAI**  ·  Geometric Tensor Economics", width="stretch")
    st.link_button("Run monitor ↗", "http://127.0.0.1:8766/")
    st.button("Reload")
if information_view():
    st.stop()

st.title("BTC/USD hourly pilot")
st.caption(
    "1–28 December 2026 UTC  ·  Coinbase and Bitstamp → Kraken  ·  Paper trading"
)

try:
    metrics = read_table("metrics", FIELDS)
    sensitivity = read_table("sensitivity", metrics.index).sort_index()
    detailed = all(
        (ROOT / f"{name}.csv").is_file()
        for name in ("curves", "predictions", "features")
    )
    if detailed:
        curves = read_table("curves", metrics.index).sort_index()
        predictions = read_table(
            "predictions", [*metrics.index, "realized"]
        ).sort_index()
        features = read_table(
            "features", SIGNALS + DISTANCES + ["cost", "valuation", "transport"]
        )
except FileNotFoundError as error:
    st.info(
        f"Waiting for benchmarks/{Path(error.filename).name}. Reload after the pilot finishes."
    )
    st.stop()
except (ValueError, OSError) as error:
    st.warning(f"Could not read the benchmark files. {error}")
    st.stop()

defaults = [
    name for name in metrics.index if "shared" in name.lower() or "pair" in name.lower()
]
models = st.multiselect(
    "Compare models",
    metrics.index.tolist(),
    default=defaults or metrics.index[:3].tolist(),
)
if not models:
    st.info("Select a model to display its results.")
    st.stop()

if detailed:
    performance, costs, geometry, inspection = st.tabs(
        ["Performance", "Trading costs", "Geometry & signals", "Inspect a decision"]
    )
else:
    st.info(
        "The public release includes aggregate results. Run the pilot with the original "
        "panel and reload to inspect individual decisions, signals and P&L curves."
    )
    performance, costs = st.tabs(["Performance", "Trading costs"])
with performance:
    if detailed:
        st.subheader("Cumulative net P&L")
        st.caption(
            "10 bp one way · Fixed starting capital · Each hour marks the decision bar."
        )
        plot(curves[models] * 100, "Starting capital (%)")
    else:
        st.subheader("Net return by model")
        st.caption("10 bp one way · Fixed starting capital · Simulated returns")
        st.bar_chart(
            metrics.loc[models, ["net"]].rename(columns={"net": "Net (%)"}) * 100
        )
    st.dataframe(
        metrics.loc[models, FIELDS].style.format(
            {
                "mse": "{:.5e}",
                "hit": "{:.2%}",
                "net": "{:.3%}",
                "sharpe": "{:.2f}",
                "sortino": "{:.2f}",
                "drawdown": "{:.3%}",
                "turnover": "{:.2f}×",
                "cost": "{:.3%}",
            },
            na_rep="—",
        )
    )
    st.caption(
        "MSE uses squared simple returns. Sign accuracy excludes ties. Daily Sharpe "
        "and Sortino use √365 annualization. Dashes indicate unavailable estimates."
    )
    if detailed and {"shared", "pair"}.issubset(models):
        losses = (
            predictions[["shared", "pair"]].sub(predictions.realized, axis=0).pow(2)
        )
        delta = (losses.shared - losses.pair).dropna() * 1e8
        if not delta.empty:
            st.metric("Shared minus pair MSE (bp²)", f"{delta.mean():+.5g}")
            st.caption(
                f"Across {len(delta)} paired decisions, negative values favor adding "
                "the shared signal to ridge with the independent signal and common controls."
            )

with costs:
    fee = st.select_slider(
        "One-way fee (bp)",
        options=sensitivity.index.tolist(),
        value=10 if 10 in sensitivity.index else sensitivity.index[0],
    )
    scenario = sensitivity.loc[fee, models].to_frame("Net P&L")
    if 10 in sensitivity.index:
        scenario["Change vs 10 bp (percentage points)"] = (
            scenario["Net P&L"] - sensitivity.loc[10, models]
        ) * 100
    st.dataframe(
        scenario.style.format(
            {"Net P&L": "{:.3%}", "Change vs 10 bp (percentage points)": "{:+.3f}"},
            na_rep="—",
        )
    )
    plot(sensitivity[models] * 100, "Net P&L (%)", fees=True, points=True)
    st.caption(
        "The fee applies to entry, changes in exposure and final exit. "
        "The simulator caps long and short exposure at half of starting capital."
    )

if detailed:
    with geometry:
        st.subheader("Venue distances")
        st.caption(
            "0 Coinbase · 1 Bitstamp · 2 Kraken. Distances use rank-two reconstructions "
            "of 48-hour return histograms across three horizons."
        )
        plot(features[DISTANCES], "Euclidean distance")
        st.subheader("Quote gap and signals")
        st.caption(
            "The gap is the mean external log price less the Kraken log price. "
            "The shared model uses (d02 + d12 − d01)/2 and the pair model uses (d02 + d12)/2."
        )
        plot(features[SIGNALS] * 10000, "Log units × 10,000")
        plot(features[["cost", "transport"]], "Feature value")
        plot(features[["valuation"]], "Shared valuation (USD)")
        st.caption(
            "Cost here describes geometry. Trading fees appear in Trading costs."
        )

    with inspection:
        calendar = predictions.reindex(
            pd.date_range(
                predictions.index.min(), predictions.index.max(), freq="h", name="UTC"
            )
        )
        complete = calendar[models + ["realized"]].notna().all(axis=1)
        st.caption(
            f"{complete.sum()} of {len(calendar)} hours have all selected forecasts and "
            "a realized return. Each timestamp marks the start of bar t. Forecasts use "
            "its close to predict the simple return from close t+1 to close t+2."
        )
        hour = st.selectbox(
            "Decision hour (UTC)",
            calendar.index.tolist(),
            format_func=lambda t: t.strftime("%Y-%m-%d %H:%M"),
        )
        if not complete.at[hour]:
            st.warning(
                "Some values are missing at this hour. The pilot sits out invalid decisions "
                "and requires 60 complete bars after a data gap."
            )
        row = calendar.loc[hour]
        detail = row[models].to_frame("Forecast")
        detail["Realized"] = row["realized"]
        detail["Error"] = detail["Forecast"] - detail["Realized"]
        st.dataframe((detail * 10000).style.format("{:+.3f}", na_rep="—"))
        st.caption(
            "Forecast, realized return and forecast minus realized return in basis points."
        )
        st.dataframe(features.reindex([hour]).style.format("{:.6g}", na_rep="—"))
        with st.expander("Hours with missing forecasts or outcomes"):
            st.dataframe(calendar.loc[~complete, models + ["realized"]])

st.divider()
st.markdown(
    "**Limitations**  ·  This exploratory panel covers three currently listed venues "
    "over a short period. A Coinbase bar is missing for unknown reasons. The simulation assumes "
    "a shared external quote, hypothetical shorting and zero cash yield. Financing and "
    "execution constraints are omitted. Annualized ratios can be unstable in short samples."
)
