"""Typeset both periods of the V2 study from verified, public aggregates only.

Use --check to verify paper/v2/sections/tables.tex. By default the LaTeX is
written to stdout. Artificial campaigns require explicit opt-in and carry a
warning inside every exhibit. The renderer never opens a market recording.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

from experiments import public_check as check
from experiments import v2_repeat, v2_report

ROOT = Path(__file__).resolve().parents[1]
TABLES = Path("paper/v2/sections/tables.tex")
PERIODS = ("first", "second")
NAMES = {
    "A": "A. Prices",
    "B": "B. Encoded prices",
    "C": "C. Rich inputs",
    "D": "D. Encoded rich inputs",
    "prices_depth": "Prices and liquidity",
    "prices_depth_quotes": "Add quote activity",
    "without_depth": "C without liquidity",
    "without_quotes": "C without quoting",
    "without_trades": "C without trades",
    "without_coinbase": "C without Coinbase extras",
    "without_kraken": "C without Kraken extras",
    "without_bitstamp": "C without Bitstamp extras",
    "product": "C with pair products",
    "zero": "No change",
    "raw_spread": "Cross-venue reference",
    "volume": "Volume weighting",
    "kalman": "Kalman level",
    "imbalance": "Depth imbalance",
    "lead_lag": "Lead--lag regression",
    "var": "Five-lag projection",
    "linear": "Ordinary ridge",
    "geometry": "Ridge with $G$",
    "tensor": "Ridge with $T$",
    "gte": "Full ridge ($G$ and $T$)",
    "boost": "Ordinary trees",
    "boost_gte": "Augmented trees",
}
GROUPS = {
    "liquidity": "Add liquidity to A",
    "quote_flow_after_liquidity": "Then add quoting",
    "trades_after_both": "Then add trades",
    "depth_conditional": "Restore liquidity",
    "quotes_conditional": "Restore quoting",
    "trades_conditional": "Restore trades",
    "coinbase_conditional": "Restore Coinbase",
    "kraken_conditional": "Restore Kraken",
    "bitstamp_conditional": "Restore Bitstamp",
    "source_product_control": "Add pair products to C",
}
CONTRASTS = {
    "data_simple": r"$A-C$",
    "data_advanced": r"$B-D$",
    "representation_prices": r"$A-B$",
    "representation_rich": r"$C-D$",
    "interaction": r"$(C-D)-(A-B)$",
    "5_combined": "Ridge vs. full",
    "5_tensor": "Ridge with $G$ vs. full",
    "5_geometry": "Ridge with $T$ vs. full",
    "5_trees": "Tree augmentation",
    "5_zero": "No change vs. full",
    "5_winner": "Selected vs. full",
}
BLOCK = "120"


def number(x, places=4, *, signed=False):
    """Avoid showing a nonzero gain as a zero. All values are numeric or missing."""
    if x is None:
        return "---"
    check._num(x)
    sign = "+" if signed and x > 0 else ""
    if x and float(f"{x:.{places}f}") == 0:
        base, exponent = f"{x:.1e}".split("e")
        token = base + r"\cdot 10^{" + str(int(exponent)) + "}"
    else:
        token = f"{x or 0:.{places}f}"
    return "$" + sign + token + "$"


def count(x):
    return f"{check._int(x):,}"


def row(*entries):
    return " & ".join(entries) + r" \\"


def table(columns, rows):
    return "\n".join(
        [r"\begin{tabular}{@{}" + columns + r"@{}}", r"\toprule"]
        + rows
        + [r"\bottomrule", r"\end{tabular}"]
    )


def _coverage(bundles):
    rows = [row("Measurement", "Primary", "Later"), r"\midrule"]
    fields = {
        "Records including closure": lambda b: b[4]["records"],
        "Scheduled seconds": lambda b: b[4]["scheduled_seconds"],
        "Three usable books": lambda b: b[4]["coverage"]["valid_seconds"],
        "Six consecutive marks": lambda b: b[4]["coverage"]["six_mark_seconds"],
        "Trade at all venues": lambda b: b[4]["coverage"]["trade_seconds"],
        "Matched at one second": lambda b: b[0]["scored"]["1"],
        "Matched at five seconds": lambda b: b[0]["scored"]["5"],
        "Matched at thirty seconds": lambda b: b[0]["scored"]["30"],
        "Five seconds, low variation": lambda b: b[-1]["regimes"]["consensus"]["5"][
            "low"
        ]["n"],
        "Five seconds, high variation": lambda b: b[-1]["regimes"]["consensus"]["5"][
            "high"
        ]["n"],
    }
    for label, read in fields.items():
        rows.append(row(label, *(count(read(b)) for b in bundles)))
    return table("lrr", rows)


def _losses(results):
    rows = [
        row("", r"\multicolumn{3}{c}{Primary}", r"\multicolumn{3}{c}{Later}"),
        r"\cmidrule(lr){2-4}\cmidrule(lr){5-7}",
        row("Forecast", *["1 s", "5 s", "30 s"] * 2),
        r"\midrule",
    ]
    for out in results:
        for h in v2_report.H:
            if set(out["scores"]["consensus"][h]) != set(NAMES):
                raise ValueError("Missing or unlabelled forecast")
    for key, label in NAMES.items():
        if key in ("prices_depth", "without_depth", "zero", "linear"):
            rows.append(r"\addlinespace[3pt]")
        rows.append(
            row(
                label,
                *(
                    number(out["scores"]["consensus"][h][key]["mse_bp2"])
                    for out in results
                    for h in v2_report.H
                ),
            )
        )
    return table("lrrrrrr", rows)


def _interval(x):
    left, right = x["lower"], x["upper"]
    if left is None and right is None:
        return "---"
    if check._num(left) > check._num(right):
        raise ValueError("Reversed interval")
    return "[" + number(left, 4) + ", " + number(right, 4) + "]"


def _source_rows(results):
    rows = [
        row("", r"\multicolumn{2}{c}{Primary}", r"\multicolumn{2}{c}{Later}"),
        r"\cmidrule(lr){2-3}\cmidrule(lr){4-5}",
        row("Change", *["Gain", r"95\% interval"] * 2),
        r"\midrule",
    ]
    # Both rows compare the same input sets. A future change to the ladder
    # must also revisit the caption, even if both numbers look plausible.
    for out in results:
        group = out["tests"]
        after = group["diagnostic_intervals"]["trades_after_both"]
        restore = group["diagnostic_intervals"]["trades_conditional"]
        check._check(restore, **{k: after[k] for k in ("mean", "lower", "upper")})
    for key, label in GROUPS.items():
        if key in (
            "depth_conditional",
            "coinbase_conditional",
            "source_product_control",
        ):
            rows.append(r"\addlinespace[3pt]")
        cells = []
        for out in results:
            group = out["tests"]
            gain = group["information_gain_bp2"][key]
            estimate = group["diagnostic_intervals"][key]
            check._check(estimate, mean=gain)
            cells.extend((number(gain, signed=True), _interval(estimate)))
        rows.append(row(label, *cells))
    return table("lrrrr", rows)


def _orders(results):
    fields = (
        "eligible",
        "gross_crosses",
        "net_candidates",
        "committed",
        "full",
        "partial",
        "mismatched",
    )
    rows = [
        row(
            "Period",
            "Fee",
            "Eligible",
            "Gross",
            "Net",
            "Chosen",
            "Full",
            "Part",
            "Unequal",
            "USD",
        ),
        r"\midrule",
    ]
    for i, out in enumerate(results):
        if i:
            rows.append(r"\addlinespace[3pt]")
        for fee in v2_report.FEES:
            x = out["execution"]["arbitrage"][fee]
            if x["complete"] is not (x["net_usd"] is not None):
                raise ValueError("Unresolved or missing cash flow")
            rows.append(
                row(
                    ("Primary", "Later")[i],
                    fee,
                    *(count(x[k]) for k in fields),
                    number(x["net_usd"], 4, signed=True),
                )
            )
    return table("lrrrrrrrrr", rows)


def _scale(values):
    """Fit all intervals on one axis, including zero and at least two ticks."""
    s = [check._num(x) for x in values if x is not None]
    left, right = min([0, *s]), max([0, *s])
    if right == left:
        return -1, 1, 1.0
    span = right - left
    if not 1e-12 <= span < 1e9:
        raise ValueError("Effect range outside the typesetting limits")
    unit = 10.0 ** math.floor(math.log10(span / 3))
    step = next(t * unit for t in (1, 2, 2.5, 5, 10) if t * unit >= span / 3)
    return math.floor(left / step), math.ceil(right / step), step


def _tick(x):
    if x == 0:
        return "$0$"
    s = f"{x:.4g}"
    if "e" in s:
        m, e = s.split("e")
        s = m + r"\cdot 10^{" + str(int(e)) + "}"
    return "$" + s + "$"


def _effects(results):
    """Points for all five information and six model comparisons at five seconds."""
    rows = []
    coordinates = []
    for out in results:
        block = out["tests"][BLOCK]
        if tuple(len(block[k]) for k in ("information", "engine", "joint")) != (
            5,
            18,
            23,
        ):
            raise ValueError("Holm family size changed. Revisit labels and caption.")
    for index, (key, label) in enumerate(CONTRASTS.items()):
        for period, out in enumerate(results):
            block = out["tests"][BLOCK]
            effect = block["joint"][key]
            family = "engine" if key.startswith("5_") else "information"
            p = block[family][key]["p_holm"]
            lo, mean, hi = (effect[k] for k in ("lower", "mean", "upper"))
            if (lo is None) != (hi is None) or (
                lo is not None and (mean is None or lo > hi)
            ):
                raise ValueError("Incomplete pointwise interval")
            rows.append((index, label, period, lo, mean, hi, p, effect["p_holm"]))
            coordinates.extend((lo, mean, hi))
    start, stop, step = _scale(coordinates)
    width = 172
    origin = 125

    def pos(x):
        return f"{origin + width * (x / step - start) / (stop - start):.5f}"

    def node(x, y, value, anchor="center", style=""):
        return rf"\node[anchor={anchor}{style}] at ({x},{y}) {{{value}}};"

    lines = [
        r"\begin{tikzpicture}[x=1pt,y=1pt,every node/.style={font=\footnotesize,inner sep=0pt}]",
        node(0, 18, r"\textbf{Comparison}", "west"),
        node(211, 18, r"\textbf{Gain in squared basis points}"),
        node(354, 18, r"\textbf{Gain}", "east"),
        node(396, 18, r"$p_{\rm group}$", "east"),
        node(438, 18, r"$p_{23}$", "east"),
    ]
    bottom = -30 * (len(CONTRASTS) - 1) - 25
    for i in range(start, stop + 1):
        x = pos(i * step)
        style = "gteink!65" if i == 0 else "black!15"
        lines.append(rf"\draw[{style}] ({x},9) -- ({x},{bottom});")
        lines.append(node(x, bottom - 11, _tick(i * step)))
    for index, label, period, low, value, high, p, p_all in rows:
        y = -30 * index - 12 * period - (6 if index >= 5 else 0)
        if period == 0:
            lines.append(node(0, y - 6, label, "west"))
            if index in (0, 5):
                lines.append(rf"\draw[black!35] (0,{y + 9}) -- (438,{y + 9});")
        color = ("gteink", "gterust")[period]
        lines.append(node(110, y, ("I", "II")[period], style="," + color))
        lines.append(node(354, y, number(value, signed=True), "east"))
        lines.append(node(396, y, number(p), "east"))
        lines.append(node(438, y, number(p_all), "east"))
        if low is not None:
            lines.append(
                rf"\draw[{color},line width=0.9pt] ({pos(low)},{y}) -- ({pos(high)},{y});"
            )
            for end in (low, high):
                lines.append(
                    rf"\draw[{color}] ({pos(end)},{y - 2}) -- ({pos(end)},{y + 2});"
                )
        if value is not None:
            marker = (
                "circle (2.3pt)"
                if not period
                else "++(-2.05,-2.05) rectangle ++(4.1,4.1)"
            )
            lines.append(rf"\fill[{color}] ({pos(value)},{y}) {marker};")
    lines.append(r"\end{tikzpicture}")
    return "\n".join(lines)


def render(*, root=ROOT, synthetic=False):
    folder = Path("benchmarks/v2")
    root = Path(root).resolve()
    comparison = v2_repeat.compare(root=root)
    if comparison["synthetic"] != synthetic:
        raise ValueError("Use --synthetic only for labelled artificial campaigns")
    saved = check._read(root, folder, "comparison")
    if check._digest(comparison) != check._digest(saved):
        raise ValueError("Comparison differs from the two reports")
    bundles = [
        v2_report._load(root, k, comparison[k + "_report_sha256"]) for k in PERIODS
    ]
    reports = [bundle[-1] for bundle in bundles]
    lines = ["% Generated with experiments.manuscript. Do not edit by hand."]
    for k in PERIODS:
        lines.append("% " + k + " " + check._sha(comparison[k + "_report_sha256"]))
    for name, body in (
        ("Coverage", _coverage(bundles)),
        ("Losses", _losses(reports)),
        ("Effects", _effects(reports)),
        ("Groups", _source_rows(reports)),
        ("Orders", _orders(reports)),
    ):
        lines.append(r"\newcommand{\Gte" + name + "}{%")
        if synthetic:
            lines.append(
                r"\textbf{Artificial observations. Software check only.}\par\medskip"
            )
        lines.extend([body + "%", "}"])
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="check the saved TeX")
    parser.add_argument(
        "--synthetic", action="store_true", help="artificial examples only"
    )
    args = parser.parse_args()
    try:
        tex = render(synthetic=args.synthetic)
        if args.check:
            if check._file(ROOT, TABLES).read_bytes() != tex.encode("utf-8"):
                raise ValueError(f"Rebuild {TABLES} with this command without --check")
            print("Verified all five exhibits against both reports.")
        else:
            sys.stdout.buffer.write(tex.encode("utf-8"))
    except (OSError, KeyError, TypeError, ValueError, ArithmeticError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
