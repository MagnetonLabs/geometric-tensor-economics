"""Run with uv run python experiments/pilot.py at the project root."""

import hashlib
import json
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from gte_ade.backtest import score, walk
from gte_ade.geometry import features
from gte_ade.history import VENUES

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "data/pilot"
OUT = ROOT / "benchmarks"
FIG = ROOT / "paper/figures"


def load_panel():
    path = PANEL / "bars.csv"
    metadata = json.loads((PANEL / "manifest.json").read_text())
    if hashlib.sha256(path.read_bytes()).hexdigest() != metadata["bars_sha256"]:
        raise ValueError("Panel digest differs from manifest")
    df = pd.read_csv(path, index_col=0, parse_dates=True)
    hours = pd.date_range(
        metadata["start"], metadata["end"], tz="UTC", freq="h", inclusive="left"
    )
    if not df.index.equals(hours):
        raise ValueError("Unexpected time range")
    return df


def paired(loss, block=24):
    """Resample calendar blocks with a common missing mask for both losses."""
    rng = np.random.default_rng(1729)
    v = loss.to_numpy()
    offsets = rng.integers(len(v), size=(2000, int(np.ceil(len(v) / block))))
    idx = (offsets[:, :, None] + np.arange(block)).reshape(2000, -1)[:, : len(v)] % len(
        v
    )
    draws = np.nanmean(v[idx], axis=1)
    return np.nanquantile(draws, [0.025, 0.975]).tolist()


def run():
    frame = load_panel()
    f = features(frame)
    pred, y = walk(frame, f)
    metrics, curves = score(pred, y)
    f = f.loc[pred.index]
    diff = 1e8 * ((pred.shared - y) ** 2 - (pred.pair - y) ** 2)
    sensitivity = pd.DataFrame(
        {b: score(pred, y, b)[0].net for b in [0, 5, 10, 25, 50]}
    ).T
    fold = pd.DataFrame({"loss_diff_bp2": diff, "n": diff.notna().astype(int)})
    fold = fold.groupby(np.arange(len(fold)) // 48).agg(
        {"loss_diff_bp2": "mean", "n": "sum"}
    )
    decay = {}
    for h in (1, 4, 12):
        future = frame.kraken.shift(-1 - h) / frame.kraken.shift(-1) - 1
        decay[str(h)] = {
            "n": int((f.shared.notna() & future.reindex(f.index).notna()).sum()),
            "correlation": f.shared.corr(future),
        }
    diagnostics = {
        "delta_bp2": diff.mean(),
        "intervals": {str(h): paired(diff, h) for h in (12, 24, 48)},
        "decay": decay,
        "coverage": frame[VENUES].count().to_dict(),
        "gap_signal_corr": f.gap.corr(f.shared),
        "cost_mean": f.cost.mean(),
        "svd_residual_mean": f.svd_residual.mean(),
        "raw_delta_bp2": 1e8 * (((f.shared - y) ** 2 - (f.pair - y) ** 2).mean()),
        "quote_shift_bp": 1e4 * (f.shared - f.pair).abs().mean(),
        "timing": {},
        "missing": {
            v: frame.index[frame[v].isna()].astype(str).tolist() for v in VENUES
        },
    }
    r = np.log(frame[VENUES]).diff()
    for v in VENUES[:2]:
        diagnostics["timing"][v] = [r.kraken.corr(r[v].shift(lag)) for lag in (-1, 0, 1)]
    OUT.mkdir(exist_ok=True)
    FIG.mkdir(exist_ok=True)
    for name, df in dict(
        metrics=metrics,
        curves=curves,
        predictions=pred.assign(realized=y),
        features=f,
        sensitivity=sensitivity,
        folds=fold,
    ).items():
        df.to_csv(OUT / (name + ".csv"))
    (OUT / "diagnostics.json").write_text(
        json.dumps(diagnostics, indent=2, allow_nan=False) + "\n"
    )
    print(metrics.to_string(), sensitivity.to_string(), fold, diagnostics, sep="\n")
    plots(f, curves, diff)
    report(metrics, diagnostics)


def plots(f, curves, diff):
    import matplotlib.dates as dates

    fig, axes = plt.subplots(
        3, 1, figsize=(7.2, 5.7), sharex=True, layout="constrained"
    )
    palette = ["#00645a", "#ce6031", "#375992", "#87336b"]
    axes[0].plot(f.index, f.cost, color=palette[0], lw=1)
    axes[0].set_ylabel("Copy cost")
    axes[1].plot(diff.index, diff.fillna(0).cumsum(), color=palette[1])
    axes[1].set_ylabel("Cumulative\nloss gap (bp²)")
    for col, color in zip(["shared", "pair", "pricing", "factor"], palette):
        axes[2].plot(
            curves.index,
            100 * curves[col],
            label=col,
            color=color,
            lw=1.15,
            linestyle="--" if col == "pair" else "-",
        )
    axes[2].legend(frameon=False, ncol=4, fontsize=8, loc="lower left")
    axes[2].set_ylabel("Net P&L (%)")
    for ax in axes:
        ax.grid(axis="y", alpha=0.22)
        ax.spines[["right", "top"]].set_visible(False)
        ax.fill_between(
            f.index,
            0,
            1,
            where=f.cost.isna(),
            transform=ax.get_xaxis_transform(),
            color="#555555",
            alpha=0.1,
        )
        ax.margins(x=0.01)
    axes[2].xaxis.set_major_formatter(dates.DateFormatter("%d %b"))
    fig.savefig(FIG / "pilot.pdf", metadata={"CreationDate": None})
    plt.close(fig)


def report(m, d):
    lo, hi = d["intervals"]["24"]
    rows = [
        "# BTC/USD pilot",
        "",
        f"Shared minus pair MSE was {d['delta_bp2']:.5f} squared basis points. The descriptive 24-hour block interval was [{lo:.5f}, {hi:.5f}]. Lower values favor shared pricing.",
        "",
        "Hourly spot closes, Dec 1–28 2026 UTC. Forecasts begin Dec 15. Returns and drawdowns are fractions of starting capital. Costs are 10 bp each way per unit traded. Empty sign and risk statistics are undefined.",
        "",
        "Model | MSE (bp²) | Hit | Net | Drawdown | Turnover | Sharpe | Sortino",
        "---|---:|---:|---:|---:|---:|---:|---:",
    ]
    for name, r in m.iterrows():
        rows.append(
            f"{name} | {1e8 * r.mse:.3f} | {r.hit:.3f} | {r.net:.4f} | {r.drawdown:.4f} | {r.turnover:.2f} | {r.sharpe:.2f} | {r.sortino:.2f}".replace(
                "nan", "—"
            )
        )
    rows += [
        "",
        "Annualized ratios rely on only fourteen calendar days. Exposure uses a hypothetical short facility and last-trade marks. This pilot cannot establish executable alpha. See [protocol](../experiments/protocol.md) and [diagnostics](diagnostics.json).",
    ]
    (OUT / "report.md").write_text("\n".join(rows) + "\n")


if __name__ == "__main__":
    run()
