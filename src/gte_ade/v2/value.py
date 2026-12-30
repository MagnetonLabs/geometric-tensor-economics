"""Matched information views. All use the existing V2 estimator and a shared clock."""

import hashlib
import pickle
from dataclasses import dataclass
from itertools import combinations

import numpy as np
import pandas as pd
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from .information import blocks, freeze_laws
from .predict import RETURNS, _extend, _fit_innovation, _ridge

WARMUP = 300
CELL_KEYS = ("A", "B", "C", "D")
SIMPLE = (
    "A",
    "prices_depth",
    "prices_depth_quotes",
    "C",
    "without_depth",
    "without_quotes",
    "without_trades",
    "without_coinbase",
    "without_kraken",
    "without_bitstamp",
    "product",
)
PRIMARY = (
    "data_simple",
    "data_advanced",
    "representation_prices",
    "representation_rich",
    "interaction",
)


def price_only(base):
    """Coarsen observations without letting a flow or depth field into P."""
    p = base[[*RETURNS, *[f"deviation{i}" for i in range(3)]]].copy()
    for j in range(3):
        p[f"symbol{j}"] = 1 + np.sign(p[f"r{j}_0"])
        d = p[f"deviation{j}"]
        p[f"context{j}"] = (p[f"symbol{j}"] + 3 * (d >= 0)).where(np.isfinite(d))
    return p


def views(base):
    """Disjoint groups partition the rich columns except for mixed pressure."""
    p = price_only(base).rename(
        columns={
            f"{k}{j}": f"price_{k}{j}" for j in range(3) for k in ("symbol", "context")
        }
    )
    liquidity, quotes, trades, mixed = [], [], [], []
    for i in range(3):
        liquidity.extend(
            f"{s}{i}"
            for s in (
                "spread",
                "best",
                "imb",
                "deep",
                "log_depth",
                "log_top",
                "context",
                "radius0_",
                "radius1_",
                "dispersion0_",
                "dispersion1_",
            )
        )
        quotes.extend(
            f"{s}{i}" for s in ("ofi", "updates", "age", "variation", "offset")
        )
        trades.extend(f"{s}{i}" for s in ("trades", "buy_qty", "sell_qty"))
        mixed.extend(f"{s}{i}" for s in ("pressure", "symbol"))
    micro = liquidity + quotes + trades + mixed
    if (
        set(base.columns) != set(micro + RETURNS + [f"deviation{i}" for i in range(3)])
        or not base.columns.is_unique
    ):
        raise ValueError("Unregistered microstructure field or missing column")

    def join(columns):
        return pd.concat([p, base[columns]], axis=1)

    rich = join(micro)
    product = rich.copy()
    for a, b in combinations(range(3), 2):
        product[f"product{a}_{b}"] = (base[f"symbol{a}"] - 1) * (base[f"symbol{b}"] - 1)
    return dict(
        A=p,
        prices_depth=join(liquidity),
        prices_depth_quotes=join(liquidity + quotes),
        C=rich,
        without_depth=join(quotes + trades),
        without_quotes=join(liquidity + trades),
        without_trades=join(liquidity + quotes),
        **{
            f"without_{v}": join([c for c in micro if not c.endswith(str(i))])
            for i, v in enumerate(("coinbase", "kraken", "bitstamp"))
        },
        product=product,
    )


@dataclass(frozen=True)
class Inputs:
    base: pd.DataFrame
    geometry: pd.DataFrame
    tensor: pd.DataFrame
    p_geometry: pd.DataFrame
    p_tensor: pd.DataFrame
    edges: dict
    signature: tuple

    def for_main(self):
        return self.base, self.geometry, self.tensor

    def grouped(self):
        # Strip all six W1 distances, whose full price-level masses are not
        # supplied to the simple cells. The other inputs are shared exactly.
        g = self.geometry.drop(columns=[s for s in self.geometry if s.startswith("w")])
        if len(g.columns) != 21:
            raise ValueError("Incorrect directed geometry width")
        return dict(
            B=(self.p_geometry, self.p_tensor),
            D=(
                pd.concat([self.p_geometry, g], axis=1),
                pd.concat([self.p_tensor, self.tensor], axis=1),
            ),
        )


@dataclass(frozen=True)
class Encoders:
    price: object
    micro: object

    def signature(self):
        return self.price.horizon, self.price.fingerprint(), self.micro.fingerprint()

    def apply(self, x, distance):
        """Zero-based final segment. No labels or cross-session book history."""
        _aligned(x, distance)
        g, t, edges = self.micro.apply(x, distance)
        pg, pt, _ = self.price.apply(price_only(x), pd.DataFrame(index=x.index))
        return Inputs(
            x,
            g,
            t,
            pg.add_prefix("price_"),
            pt.add_prefix("price_"),
            edges,
            self.signature(),
        )

    def metadata(self):
        return {
            k: {"sha256": obj.fingerprint(), "support": obj.occupancy()}
            for k, obj in (("price", self.price), ("micro", self.micro))
        }


def _aligned(base, distance):
    if not base.index.equals(pd.RangeIndex(len(base))) or not distance.index.equals(
        base.index
    ):
        raise ValueError("Expected a fresh RangeIndex")
    # The tape adapter is deliberately all-or-nothing across each feature row.
    both = pd.concat([base, distance], axis=1).to_numpy(float)
    if not (np.isfinite(both).all(1) | np.isnan(both).all(1)).all():
        raise ValueError("Mark every field unavailable on incomplete observations")


def training_inputs(base, distance, h, matured, *, warmup=WARMUP):
    if len(base) <= warmup + h or not base.index.equals(pd.RangeIndex(len(base))):
        raise ValueError("Need an intact training clock after warmup")
    _aligned(base, distance)
    p = price_only(base)
    g, t, edges = blocks(base, distance, matured, len(base), h)
    pg, pt, _ = blocks(p, pd.DataFrame(index=base.index), matured, len(base), h)
    code = Encoders(freeze_laws(p, matured, h), freeze_laws(base, matured, h))
    x = base.copy()
    for frame in (x, g, t, pg, pt):
        frame.iloc[:warmup, :] = np.nan
    return Inputs(
        x,
        g,
        t,
        pg.add_prefix("price_"),
        pt.add_prefix("price_"),
        edges,
        code.signature(),
    ), code


def _eligible(inputs):
    valid = np.isfinite(inputs.base.to_numpy(float)).all(axis=1)
    for frame in (inputs.geometry, inputs.tensor, inputs.p_geometry, inputs.p_tensor):
        if not frame.index.equals(inputs.base.index) or not np.array_equal(
            valid, np.isfinite(frame.to_numpy(float)).all(axis=1)
        ):
            raise ValueError("Mismatched input eligibility")
    return valid


@dataclass(frozen=True)
class Fits:
    simple: dict
    advanced: dict
    columns: dict
    n: int
    signature: tuple

    def fingerprint(self):
        return hashlib.sha256(pickle.dumps(self, protocol=5)).hexdigest()

    def forecast(self, inputs):
        if inputs.signature != self.signature:
            raise ValueError("Inconsistent encoder")
        groups = views(inputs.base)
        added = inputs.grouped()
        if _schema(groups, added) != self.columns:
            raise ValueError("Unmatched information groups")
        valid = _eligible(inputs)
        forecasts = {k: np.full(len(valid), np.nan) for k in (*SIMPLE, "B", "D")}
        if not valid.any():
            return forecasts
        with threadpool_limits(limits=1):
            for k, (scaler, regression) in self.simple.items():
                x = scaler.transform(groups[k].to_numpy(float)[valid])
                forecasts[k][valid] = regression.predict(x)
            for k, (prior, gm, tm, regression) in self.advanced.items():
                x = self.simple[prior][0].transform(
                    groups[prior].to_numpy(float)[valid]
                )
                for transform, z in zip((gm, tm), added[k], strict=True):
                    if transform is not None:
                        x = _extend(x, transform.transform(x, z.to_numpy(float)[valid]))
                forecasts[k][valid] = regression.predict(x)
        if any(not np.isfinite(p[valid]).all() for p in forecasts.values()):
            raise FloatingPointError("Unusable estimate")
        return forecasts


def _schema(groups, added):
    return {
        **{k: tuple(v.columns) for k, v in groups.items()},
        **{k: tuple(tuple(z.columns) for z in frames) for k, frames in added.items()},
    }


def fit_views(inputs, y, h):
    """Fit simple information stages before the augmented models on the same rows."""
    groups = views(inputs.base)
    added = inputs.grouped()
    if np.shape(y) != (len(inputs.base),) or not 0 < h < len(y):
        raise ValueError("Expect one target per second and a positive horizon")
    if h != inputs.signature[0]:
        raise ValueError("Inconsistent horizon")
    stop = len(y) - h
    valid = _eligible(inputs)[:stop] & np.isfinite(y[:stop])
    if not valid.any():
        raise ValueError("No matched training rows")
    obs = np.asarray(y[:stop])[valid]
    simple, advanced = {}, {}

    def arr(d):
        return d.to_numpy(float)[:stop][valid]

    with threadpool_limits(limits=1):
        for key in SIMPLE:
            raw = arr(groups[key])
            scaler = StandardScaler().fit(raw)
            simple[key] = (scaler, _ridge(scaler.transform(raw), obs))
        for key, prior in (("B", "A"), ("D", "C")):
            g, t = added[key]
            x = simple[prior][0].transform(arr(groups[prior]))
            innovations, gm = _fit_innovation(x, arr(g))
            full = _extend(x, innovations)
            extra, tm = _fit_innovation(full, arr(t))
            advanced[key] = (prior, gm, tm, _ridge(_extend(full, extra), obs))
    return Fits(simple, advanced, _schema(groups, added), len(obs), inputs.signature)


def contrasts(loss):
    a, b, c, d = (loss[k] for k in CELL_KEYS)
    return dict(
        zip(PRIMARY, (a - c, b - d, a - b, c - d, (c - d) - (a - b)), strict=True)
    )


def attribution(loss):
    diffs = contrasts(loss)
    data = (diffs["data_simple"] + diffs["data_advanced"]) * 0.5
    representation = (
        diffs["representation_rich"] + diffs["representation_prices"]
    ) * 0.5
    return dict(
        **diffs,
        average_data=data,
        average_representation=representation,
        total=loss["A"] - loss["D"],
    )


def gains(loss):
    pairings = {
        "liquidity": ("A", "prices_depth"),
        "quote_flow_after_liquidity": ("prices_depth", "prices_depth_quotes"),
        "trades_after_both": ("prices_depth_quotes", "C"),
        "source_product_control": ("C", "product"),
        **{
            k.removeprefix("without_") + "_conditional": (k, "C")
            for k in SIMPLE
            if k.startswith("without_")
        },
    }
    return {k: loss[a] - loss[b] for k, (a, b) in pairings.items()}
