"""Arithmetic checks on the development median intervals for public display.

The primary data are the aggregate interval endpoints and their denominators.
These checks cannot validate individual predictions or prices. This reader
intentionally covers the case verified by the second receipt implementation,
where at least two venues survived at every in-range development endpoint.
"""

import math

from experiments import public_check as c

# Labels are checked independently of the writer. Positive means a reduction
# in squared error. Interaction = representation on rich data minus prices.
CONTRASTS = {
    "data_simple": [["A", "C"]],
    "data_advanced": [["B", "D"]],
    "representation_prices": [["A", "B"]],
    "representation_rich": [["C", "D"]],
    "interaction": [["C", "D"], ["B", "A"]],
    "liquidity": [["A", "prices_depth"]],
    "liquidity_vs_zero": [["zero", "prices_depth"]],
    "liquidity_vs_imbalance": [["imbalance", "prices_depth"]],
    "combined": [["linear", "gte"]],
    "tensor": [["geometry", "gte"]],
    "geometry": [["tensor", "gte"]],
    "trees": [["boost", "boost_gte"]],
    "full_vs_zero": [["zero", "gte"]],
    "full_vs_imbalance": [["imbalance", "gte"]],
}
VENUES = {"coinbase", "kraken", "bitstamp"}


def _bounds(row, n, point=False):
    if not n:
        c._check(row, n=0, status="empty", lower=None, upper=None)
        return (0.0, 0.0)
    c._check(row, n=n, status="bounded")
    lo = c._num(row["lower"])
    hi = c._num(row["upper"], lo)
    if point:
        c._require(hi <= math.nextafter(lo, math.inf), "Expected a point observation")
    return (lo, hi)


def _weighted(rows, names, target):
    n = rows[target]["n"]
    for end in ("lower", "upper"):
        total = math.fsum(rows[k][end] * rows[k]["n"] for k in names if rows[k]["n"])
        c._check(rows[target], **{end: total / n})


def _read_horizon(obs, base, reference):
    # Count integrity is relative to the development tables and independent
    # observability report. The decomposition of the gap is a reported fact.
    n = c._int(base["n"], 1)
    extra = c._int(obs["recovered"])
    partial = c._int(obs["partial"])
    complete = n + extra
    size = complete + partial
    c._check(
        obs,
        scheduled=base["scheduled"],
        predicted=base["predicted"],
        common=n,
        past_end=reference["beyond_end"],
        in_range=size,
    )
    c._check(
        reference, inputs=size + obs["past_end"], matched=n, interrupted=extra + partial
    )
    missing = obs["missing"]
    c._require(
        isinstance(missing, dict) and set(missing) <= VENUES,
        "Unbounded or unidentified venue",
    )
    c._require(
        sum(c._int(v, 1) for v in missing.values()) == partial, "Missing count differs"
    )
    for venue, count in missing.items():
        feasible = sum(
            c._int(num)
            for labels, num in reference["interrupted_by"].items()
            if venue in labels.split("+")
        )
        c._require(count <= feasible, "Missing endpoint without interruption")
    records = obs["gain_bp2"]
    c._keys(records, CONTRASTS)
    out = {}
    for key, pairs in CONTRASTS.items():
        with c._section(key):
            rows = records[key]
            x, _ = _bounds(rows["common"], n, True)
            mse = base["mse_bp2"]
            gain = math.fsum(mse[a] - mse[b] for a, b in pairs)
            c._check(rows["common"], lower=gain, upper=gain)
            _bounds(rows["recovered"], extra, True)
            _bounds(rows["partial"], partial)
            known, _ = _bounds(rows["observed_endpoints"], complete, True)
            lo, hi = _bounds(rows["all_in_range"], size)
            _weighted(rows, ("common", "recovered"), "observed_endpoints")
            _weighted(rows, ("observed_endpoints", "partial"), "all_in_range")
            widths = rows["width_by_missing_venue"]
            c._keys(widths, VENUES)
            for v, w in widths.items():
                c._num(w, 0)
                c._require(v in missing or w == 0, "Width without missing quote")
            c._check(dict(width=hi - lo), width=math.fsum(widths.values()))
            out[key] = dict(common=x, observed=known, lower=lo, upper=hi)
    return dict(n=size, common=n, observed=complete, partial=partial, comparisons=out)


def project(data, seal_hash, development, reference):
    c._check(
        data, schema=1, run="first", seal_sha256=seal_hash, loss_differences=CONTRASTS
    )
    c._keys(data["horizons"], c.HORIZONS)
    return {
        h: _read_horizon(
            data["horizons"][h],
            development["pooled"]["consensus"][h],
            reference["validation"]["horizons"][h],
        )
        for h in c.HORIZONS
    }
