"""Offline integrity and arithmetic checks for public V2 aggregate files only."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import tomllib
from contextlib import contextmanager
from pathlib import Path
from statistics import NormalDist

ROOT = Path(__file__).resolve().parents[1]
DEPENDENCY_MANIFEST = "uv.lock"
PACKAGES = {
    "numpy",
    "scipy",
    "scikit-learn",
    "pandas",
    "threadpoolctl",
    "websockets",
    "httpx",
}
# Never open an arbitrary pathname supplied in a report.
SEALED = {
    "pyproject.toml",
    "src/gte_ade/__init__.py",
    DEPENDENCY_MANIFEST,
    "experiments/v2_study.py",
    "experiments/v2_reproduce.py",
    "experiments/v2-protocol.md",
    "experiments/v2-amendment.md",
    "experiments/information-protocol.md",
    "docs/v2-execution.md",
    "docs/v2-math.md",
    "docs/v2-predict.md",
    "docs/v2-statistics.md",
    *(
        f"src/gte_ade/v2/{s}.py"
        for s in (
            "__init__",
            "assessment",
            "execution",
            "information",
            "panel",
            "predict",
            "quality",
            "replay",
            "statistics",
            "stream",
            "study",
            "value",
        )
    ),
}
VENUES = {"coinbase", "bitstamp", "kraken"}
TARGETS = {"consensus", "coinbase"}
HORIZONS = ("1", "5", "30")
ORDINARY = {
    "zero",
    "raw_spread",
    "volume",
    "kalman",
    "imbalance",
    "lead_lag",
    "var",
    "linear",
    "boost",
}
OMIT = {"depth", "quotes", "trades", *VENUES}
MODELS = {
    *ORDINARY,
    "geometry",
    "tensor",
    "gte",
    "boost_gte",
    "A",
    "B",
    "C",
    "D",
    "prices_depth",
    "prices_depth_quotes",
    "product",
    *(f"without_{x}" for x in OMIT),
}
FEES = ("0", "5", "10", "25")
NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,65}")


def _require(ok, why):
    if not ok:
        raise ValueError(why)


@contextmanager
def _section(name):
    try:
        yield
    except (
        ValueError,
        AttributeError,
        KeyError,
        TypeError,
        IndexError,
        RecursionError,
        ArithmeticError,
        OSError,
    ) as exc:
        raise ValueError(f"{name} / {exc}") from exc


def _keys(row, names):
    _require(isinstance(row, dict), "expected an object")
    difference = set(row) ^ set(names)
    _require(not difference, f"unexpected or missing keys {sorted(difference)}")


def _int(x, low=0, high=math.inf):
    _require(type(x) is int and low <= x <= high, f"invalid count or clock {x!r}")
    return x


def _num(x, low=-math.inf, high=math.inf):
    _require(
        type(x) in (int, float) and math.isfinite(x) and low <= x <= high,
        f"invalid number {x!r}",
    )
    return x


def _check(row, **expected):
    for key, y in expected.items():
        x = row[key]
        if isinstance(y, dict):
            _keys(x, y)
            _check(x, **y)
            continue
        if type(y) is float:
            ok = math.isclose(_num(x), y, abs_tol=1e-9, rel_tol=1e-10)
        else:
            ok = type(x) is type(y) and x == y
        _require(ok, f"{key} differs, expected {y!r}, got {x!r}")


def _digest(obj):
    encoded = json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def _sha(value):
    _require(
        isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value),
        "invalid SHA-256",
    )
    return value


def _file(root, relative):
    path = root / relative
    _require(path.resolve() == path and path.is_file(), f"missing or linked {relative}")
    return path


def _unique(pairs):
    obj = dict(pairs)
    _require(len(pairs) == len(obj), "duplicate JSON key")
    return obj


def _read(root, folder, name):
    path = _file(root, folder / (name + ".json"))
    obj = json.loads(
        path.read_text(encoding="utf-8"),
        object_pairs_hook=_unique,
        parse_float=lambda x: _num(float(x)),
        parse_constant=_num,
    )
    _require(isinstance(obj, dict), "expected a JSON object")
    return obj


def _coverage(row, n):
    valid = _int(row["valid_seconds"], 1, n - 1)
    # A run of r valid marks contributes max(0,r-5) forecasts. The initial
    # invalid slot bounds the number of runs by the invalid mark count.
    six = _int(row["six_mark_seconds"], max(1, valid - 5 * (n - valid)), valid - 5)
    causes = row["causes"]
    allowed = {
        "partial_initial_interval",
        "integrity_gap",
        "missing_or_stale",
        "exchange_stamp",
    }
    _require(
        isinstance(causes, dict) and causes.keys() <= allowed, "invalid coverage causes"
    )
    _check(causes, partial_initial_interval=1)
    _check(
        row,
        scheduled_seconds=n,
        full_seconds=n - 1,
        reset_seconds=causes.get("integrity_gap", 0),
    )
    _require(
        valid + sum(_int(c, 1) for c in causes.values()) == n, "unaccounted seconds"
    )
    return valid, six


def _quality(source, panel, n):
    _check(
        source,
        schema=1,
        pair="BTC/USD",
        replay_integrity="passed",
        limit=n,
        scheduled_seconds=n,
    )
    _sha(source["sha256"])
    first = _int(source["first_receipt_utc_ns"], 1)
    last = _int(source["last_receipt_utc_ns"], first + 1)
    start = _int(panel["start_utc_ns"], first, last)
    _int(panel["end_utc_ns"], start + 1, last)
    _num(source["elapsed_seconds"], n - 1)
    valid, six = _coverage(source["coverage"], n)
    _check(
        panel,
        scheduled=n,
        observations=six,
        status={**source["coverage"]["causes"], "ok": valid},
    )
    _keys(source["venues"], VENUES)
    records = 0
    for name, v in source["venues"].items():
        with _section(name):
            a, b = _coverage(v["coverage"], n)
            _require(a >= valid and b >= six, "joint coverage exceeds venue coverage")
            books = _int(v["book"]["events"], 1)
            trades = _int(v["trade"]["events"], 1)
            _check(
                v["trade"], repeated_identity=0, identity_conflict=0, first_seen=trades
            )
            records += books + trades + 1 + _int(v["clock"]["probes"])
            records += _int(v["transport"]["recorder_gaps"]) + _int(
                v["transport"]["connections"], 1
            )
    _check(source, records=records)
    return six


def _runtime(seal, manifest):
    # Match the reported versions against the sealed dependency resolution,
    # without loading any third-party code or requiring the same local runtime.
    _require(
        re.fullmatch(r"3\.(12|13)\.[0-9]+", seal["python"]), "unexpected Python version"
    )
    packages = seal["packages"]
    _keys(packages, PACKAGES)
    entries = manifest["package"]
    _require(isinstance(entries, list), "expected a package list")
    allowed = {
        (item["name"], item["version"]) for item in entries if item["name"] in PACKAGES
    }
    for name, value in packages.items():
        _require(
            isinstance(value, str) and value and (name, value) in allowed,
            f"{name} version absent from sealed dependency manifest",
        )


def _chain(root, run, seal, dev, source, request, receipt, final, report):
    _check(seal, schema=1, run=run)
    _keys(seal["code"], SEALED)
    for name in sorted(SEALED):
        with _file(root, name).open("rb") as handle:
            _check(
                seal["code"],
                **{name: hashlib.file_digest(handle, "sha256").hexdigest()},
            )
            if name == DEPENDENCY_MANIFEST:
                handle.seek(0)
                _runtime(seal, tomllib.load(handle))
    if seal["development_recorder_sha256"] is not None:
        _sha(seal["development_recorder_sha256"])
    _require(
        NAME.fullmatch(seal["development"])
        and NAME.fullmatch(seal["final"])
        and seal["development"] != seal["final"]
        and source["sha256"] != final["sha256"],
        "recording identities must differ",
    )
    _check(
        seal,
        development_tape_sha256=source["sha256"],
        quality_sha256=_digest(source),
        development_result_sha256=_digest(dev),
        fitted_sha256=_digest(dev["fitted"]),
        calibration_sha256=_sha(dev["calibration_sha256"]),
        winners=dev["winners"],
        seconds=_int(dev["planning"]["seconds"], 7200, 43200),
    )
    _check(request, seal_sha256=_digest(seal))
    _check(
        receipt,
        seal_sha256=_digest(seal),
        request_sha256=_digest(request),
        final_tape_sha256=final["sha256"],
    )
    _check(
        report,
        schema=1,
        seal_sha256=_digest(seal),
        receipt_sha256=_digest(receipt),
        quality_sha256=_digest(final),
    )
    exports = report["export_sha256"]
    _keys(
        exports,
        {
            "predictions.csv",
            *(f"uncertainty-{target}-{h}.csv" for target in TARGETS for h in HORIZONS),
        },
    )
    for value in exports.values():
        _sha(value)
    _check(report, forecast_sha256=exports["predictions.csv"])
    _require(
        source["last_receipt_utc_ns"]
        < _int(seal["prepared_utc_ns"])
        < _int(request["requested_utc_ns"])
        <= final["first_receipt_utc_ns"]
        < final["last_receipt_utc_ns"]
        <= _int(receipt["closed_utc_ns"]),
        "chronology violation",
    )


def _fit(row, cutoff, horizon):
    _keys(row["models"], TARGETS)
    _keys(row["laws"], {"price", "micro"})
    n = _int(row["models"]["consensus"]["estimated_on"], 1, cutoff - 300 - int(horizon))
    for model in row["models"].values():
        _check(model, estimated_on=n)
        _sha(model["main_sha256"])
        _sha(model["views_sha256"])
    totals = set()
    for law in row["laws"].values():
        _sha(law["sha256"])
        _keys(law["support"], {"0", "1", "2"})
        for item in law["support"].values():
            k = _int(item["observations"], n, n + 300)
            totals.add(k)
            _check(item, contexts=54)
            _require(
                len(item["outcome_counts"]) == 3
                and sum(_int(x) for x in item["outcome_counts"]) == k,
                "inconsistent outcome count",
            )
    _require(len(totals) == 1, "different training support across views")
    return n


def _mse_table(row, length):
    _check(row, scheduled=length)
    _keys(row["mse_bp2"], MODELS)
    n = _int(row["n"], 0, _int(row["predicted"], 0, length))
    for x in row["mse_bp2"].values():
        if n:
            _num(x, 0)
        else:
            _require(x is None, "MSE without outcomes")
    return n


def _pooled(rows, key):
    n = sum(r["n"] for r in rows)
    return (
        math.fsum(r["n"] * r["mse_bp2"][key] for r in rows if r["n"]) / n if n else None
    )


def _development(dev):
    _keys(dev["winners"], HORIZONS)
    _keys(dev["fitted"], HORIZONS)
    _keys(dev["pooled"], TARGETS)
    folds = dev["folds"]
    _require(isinstance(folds, list) and len(folds) == 4, "expected four folds")
    for i, fold in enumerate(folds):
        _check(fold, start=1800 + i * 900, end_exclusive=2700 + i * 900)
        _keys(fold["horizons"], HORIZONS)
    for h in HORIZONS:
        with _section(f"development h={h}"):
            for i, fold in enumerate(folds):
                row = fold["horizons"][h]
                _keys(row["scores"], TARGETS)
                _fit(row["fit"], fold["start"], h)
                for t in TARGETS:
                    _mse_table(row["scores"][t], 900)
                _check(
                    row["scores"]["consensus"],
                    **{k: row["scores"]["coinbase"][k] for k in ("n", "predicted")},
                )
            full_n = _fit(dev["fitted"][h], 5400, h)
            for target in TARGETS:
                _keys(dev["pooled"][target], HORIZONS)
                pooled = dev["pooled"][target][h]
                parts = [f["horizons"][h]["scores"][target] for f in folds]
                count = _mse_table(pooled, 3600)
                _require(
                    0 < count <= min(full_n, 3600 - int(h)),
                    "impossible matched development count",
                )
                _check(
                    pooled,
                    n=sum(p["n"] for p in parts),
                    predicted=sum(p["predicted"] for p in parts),
                )
                _check(pooled["mse_bp2"], **{k: _pooled(parts, k) for k in MODELS})
            mse = dev["pooled"]["consensus"][h]["mse_bp2"]
            _check(dev["winners"], **{h: min(ORDINARY, key=lambda k: (mse[k], k))})


def _effects(mse):
    a, b, c, d = (mse[k] for k in "ABCD")
    if a is None:
        return dict.fromkeys(
            (
                "data_simple",
                "data_advanced",
                "representation_prices",
                "representation_rich",
                "interaction",
            )
        )
    return dict(
        data_simple=a - c,
        data_advanced=b - d,
        representation_prices=a - b,
        representation_rich=c - d,
        interaction=(c - d) - (a - b),
    )


def _pilot(row, t, n, mean, block, other):
    _check(
        row,
        scheduled=t,
        n=n,
        coverage=n / t,
        mean=mean,
        block=block,
        full_blocks=t // block,
    )
    active = _int(row["active_blocks"], 0, min(t // block, n))
    status = row["status"]
    if not n:
        _check(row, status="no_pairs")
    elif status == "constant":
        if active == 0 and t % block == 0:
            _check(row, mean=0.0)
    elif active < 10:
        _check(row, status="insufficient_blocks")
    else:
        _require(status in {"ok", other}, "unsupported inference status")
    return active


def _planning(dev):
    summary = dev["pooled"]["consensus"]["5"]
    mse = summary["mse_bp2"]
    plan = dev["planning"]
    effects = _effects(mse)
    _keys(plan["information"], effects)
    for key, delta in {"primary": mse["linear"] - mse["gte"], **effects}.items():
        with _section(f"planning {key}"):
            primary = key == "primary"
            family = 18 if primary else 5
            base = "linear" if primary else "C" if key == "representation_rich" else "A"
            row = plan["primary"] if primary else plan["information"][key]
            effect = 0.01 * mse[base]
            if not effect:
                _check(row, status="unavailable_reference", required_seconds=None)
                continue
            active = _pilot(row, 3600, summary["n"], delta, 120, "singular_variance")
            _check(row, effect=effect, alpha=0.05, power=0.8, family=family)
            if row["status"] != "ok":
                _check(
                    row,
                    required_seconds=None,
                    iid_variance=None,
                    long_run_variance=None,
                    planning_variance=None,
                    effective_n=None,
                    minimum_detectable_effect=None,
                )
                continue
            iid = _num(row["iid_variance"], 0)
            hac = _num(row["long_run_variance"], 0)
            _require(min(iid, hac) > 0, "zero variance")
            v = max(iid, hac)
            q = NormalDist().inv_cdf(0.8) - NormalDist().inv_cdf(0.025 / family)
            needed = 120 * max(
                math.ceil(300 / active),
                math.ceil(math.ceil(v * (q / effect) ** 2) / 120),
            )
            _check(
                row,
                required_seconds=needed,
                planning_variance=float(v),
                effective_n=summary["n"] * iid / v,
                minimum_detectable_effect=q * math.sqrt(v / 3600),
            )
    need = plan["primary"]["required_seconds"]
    seconds = (
        43200
        if need is None
        else min(43200, max(7200, 1800 * (math.ceil(need / 1800) + 1)))
    )
    _check(plan, seconds=seconds)


def _score(row, n, seconds):
    _check(row, n=n, scheduled=seconds, coverage=n / seconds, interval_n=n, brier_n=n)
    reverse = row["reversal"]
    if _int(reverse["n"], 0, n):
        for key in ("observed", "predicted", "brier"):
            _num(reverse[key], 0, 1)
    else:
        _check(reverse, observed=None, predicted=None, brier=None)
    hits = _int(row["hit_n"], 0, n)
    _check(row, ties=n - hits)
    if hits:
        _num(row["hit"], 0, 1)
    else:
        _check(row, hit=None)
    if not n:
        _check(
            row,
            mse_bp2=None,
            rmse_bp=None,
            bias_bp=None,
            mae_bp=None,
            interval_width_bp=None,
            interval_coverage=None,
            brier=None,
            ece=None,
        )
    else:
        rmse = math.sqrt(_num(row["mse_bp2"], 0))
        _check(row, rmse_bp=rmse)
        _num(row["mae_bp"], max(0, abs(_num(row["bias_bp"])) - 1e-9), rmse + 1e-9)
        _num(row["brier"], 0, 1)
        _num(row["interval_width_bp"], 0)
        _num(row["interval_coverage"], 0, 1)
    bins = row["calibration"]
    _require(len(bins) == 10, "expected ten calibration bins")
    weight = 0.0
    total = 0
    for i, b in enumerate(bins):
        _check(b, low=i / 10, high=(i + 1) / 10)
        k = _int(b["n"], 0, n)
        total += k
        if k:
            pred = _num(b["predicted"], b["low"] - 1e-12, b["high"] + 1e-12)
            weight += k * abs(pred - _num(b["realized"], 0, 1))
        else:
            _check(b, predicted=None, realized=None)
    _require(total == n, "calibration count differs")
    _check(row, ece=weight / n if n else None)


def _timing(table, observations):
    _check(table, labels=["1s", "2-5s", "6-30s", "no_hit", "unresolved"])
    total = 0
    for key in ("low", "high"):
        group = table[key]
        f, p = group["observed"], group["predicted"]
        _require(len(f) == len(p) == 5, "expected five movement classes")
        n = sum(_int(k) for k in f)
        _check(group, n=n)
        total += n
        _require(
            math.isclose(math.fsum(_num(v, 0, 1) for v in p), 1.0),
            "invalid movement distribution",
        )
        # One-hot actuals give a Brier score available from class totals.
        brier = (
            1 + sum(v * v - 2 * v * k / n for v, k in zip(p, f, strict=True))
            if n
            else None
        )
        _check(group, brier=brier)
    _require(total == observations, "movement coverage differs")


def _scores(report, t, observations):
    _keys(report["scores"], TARGETS)
    _keys(report["regimes"], TARGETS)
    counts, consensus = {}, {}
    for target in sorted(TARGETS):
        _timing(report["time_to_movement"][target], observations)
        scores = report["scores"][target]
        _keys(scores, HORIZONS)
        _keys(report["regimes"][target], HORIZONS)
        previous = observations
        previous_h = 0
        gaps = t - report["quality"]["status"]["ok"]
        for h in HORIZONS:
            with _section(f"{target} h={h}"):
                table = scores[h]
                _keys(table, MODELS)
                # Each surviving contiguous run loses at most another
                # (h-previous_h) scored seconds, and at least one if nonempty.
                step = int(h) - previous_h
                n = _int(
                    table["linear"]["n"],
                    max(0, previous - step * gaps),
                    max(0, previous - step),
                )
                previous = n
                previous_h = int(h)
                _require(n == counts.setdefault(h, n), "inconsistent target coverage")
                _check(table["zero"], hit_n=0)
                regimes = report["regimes"][target][h]
                _keys(regimes, {"low", "high"})
                for group in regimes.values():
                    _keys(group["mse_bp2"], MODELS)
                    _int(group["n"], 0, n)
                    for m in group["mse_bp2"].values():
                        if group["n"]:
                            _num(m, 0)
                        else:
                            _require(m is None, "empty regime with MSE")
                _require(
                    sum(r["n"] for r in regimes.values()) == n, "regime counts differ"
                )
                for key, row in table.items():
                    with _section(key):
                        _score(row, n, t)
                        _check(row, mse_bp2=_pooled(regimes.values(), key))
                if target == "consensus":
                    consensus[h] = {k: r["mse_bp2"] for k, r in table.items()}
    return counts, consensus


def _family(rows, expected, t, block):
    _keys(rows, expected)
    ranked = []
    for key, (n, delta) in expected.items():
        with _section(key):
            row = rows[key]
            _pilot(row, t, n, delta, block, "unusable_resamples")
            _check(row, family=len(rows), family_alpha=0.05, draws=4999, seed=1729)
            if row["status"] != "ok":
                _check(
                    row,
                    p_raw=None,
                    p_holm=None,
                    lower=None,
                    upper=None,
                    significant=False,
                    improved=False,
                )
                continue
            _num(row["upper"], _num(row["lower"]))
            p = _num(row["p_raw"], 1 / 5000, 1)
            _require(p == round(5000 * p) / 5000, "raw p-value off the bootstrap grid")
            ranked.append((p, key))
    maximum = 0.0
    for i, (raw, key) in enumerate(sorted(ranked)):
        adj = min(1.0, max(maximum, (len(rows) - i) * raw))
        maximum = adj
        row = rows[key]
        _require(_num(row["p_holm"]) == adj, f"{key} Holm adjustment differs")
        _check(row, significant=adj <= 0.05, improved=adj <= 0.05 and row["mean"] > 0)


def _pair(mse, left, right):
    return None if mse[left] is None else mse[left] - mse[right]


def _tests(tests, counts, scores, winners, t):
    _keys(
        tests,
        {
            "60",
            "120",
            "300",
            "factorial_bp2",
            "information_gain_bp2",
            "diagnostic_intervals",
        },
    )
    engine = {}
    for h in HORIZONS:
        for key, control in dict(
            combined="linear",
            tensor="geometry",
            geometry="tensor",
            trees="boost",
            zero="zero",
            winner=winners[h],
        ).items():
            alt = "boost_gte" if key == "trees" else "gte"
            engine[h + "_" + key] = (counts[h], _pair(scores[h], control, alt))
    m, n = scores["5"], counts["5"]
    effects = _effects(m)
    info = {key: (n, delta) for key, delta in effects.items()}
    for b in (60, 120, 300):
        with _section(f"block {b}"):
            group = tests[str(b)]
            _keys(group, {"engine", "information", "joint"})
            for name, pairs in (
                ("engine", engine),
                ("information", info),
                ("joint", engine | info),
            ):
                with _section(name):
                    _family(group[name], pairs, t, b)
            for name, row in group["joint"].items():
                original = group["engine" if name in engine else "information"][name]
                fields = ("p_raw", "lower", "upper", "mean", "status", "active_blocks")
                _check(row, **{field: original[field] for field in fields})
    parts = tests["factorial_bp2"]
    data = (effects["data_simple"] + effects["data_advanced"]) / 2 if n else None
    rep = (
        (effects["representation_prices"] + effects["representation_rich"]) / 2
        if n
        else None
    )
    _check(
        parts,
        **effects,
        average_data=data,
        average_representation=rep,
        total=_pair(m, "A", "D"),
    )
    if n:
        _check(
            parts,
            total=parts["average_data"] + parts["average_representation"],
            interaction=parts["data_advanced"] - parts["data_simple"],
        )
    gain = {
        "liquidity": _pair(m, "A", "prices_depth"),
        "quote_flow_after_liquidity": _pair(m, "prices_depth", "prices_depth_quotes"),
        "trades_after_both": _pair(m, "prices_depth_quotes", "C"),
        "source_product_control": _pair(m, "C", "product"),
        **{k + "_conditional": _pair(m, "without_" + k, "C") for k in OMIT},
    }
    _keys(tests["information_gain_bp2"], gain)
    _check(tests["information_gain_bp2"], **gain)
    _family(tests["diagnostic_intervals"], {k: (n, v) for k, v in gain.items()}, t, 120)


def _gates(report, plan, t):
    core = report["tests"]["120"]
    base = report["scores"]["consensus"]["5"]["linear"]["mse_bp2"]
    ratio = core["engine"]["5_combined"]["mean"] / base if base else None
    keys = ("5_combined", "5_zero", "5_winner")
    main = (
        ratio is not None
        and ratio >= 0.01
        and all(core["engine"][k]["improved"] for k in keys)
    )
    combined = main and all(
        core["joint"][k]["improved"] for k in (*keys, "representation_rich")
    )

    def gap(row):
        need = row["required_seconds"]
        return max(need - t, 0) if need is not None else None

    expected = dict(
        primary_relative_gain=ratio,
        original_gate=main,
        jointly_supported_representation=combined,
        tensor_increment=combined and core["joint"]["5_tensor"]["improved"],
        across_learner_families=combined and core["joint"]["5_trees"]["improved"],
        primary_shortfall_seconds=gap(plan["primary"]),
        information_shortfall_seconds={
            k: gap(row) for k, row in plan["information"].items()
        },
    )
    _keys(report["gating"], expected)
    _check(report["gating"], **expected)


def _execution(record, t):
    direction = record["direction"]
    _keys(direction, MODELS)
    for key, r in direction.items():
        with _section(key):
            slots = len(range(0, t, 10))
            for k in (
                "attempts",
                "buys",
                "sales",
                "flat",
                "unavailable",
                "unfilled",
                "filled",
                "unresolved",
            ):
                _int(r[k], 0, slots)
            _check(r, slots=slots, attempts=r["buys"] + r["sales"])
            _require(
                r["filled"] + r["unfilled"] + r["unresolved"]
                == r["attempts"]
                == slots - r["flat"] - r["unavailable"],
                "inconsistent trade counts",
            )
            usd = r["usd"]
            _keys(r["by_fee_bp"], FEES)
            if r["unresolved"]:
                _check(
                    usd,
                    **{
                        k: None for k in (*FEES, "gross", "fees", "turnover", "adverse")
                    },
                )
            else:
                volume = _num(usd["turnover"], 0)
                _num(usd["gross"])
                _check(usd, fees=volume * 0.001, adverse=volume * 0.0001)
                if not r["filled"]:
                    _check(usd, gross=0.0, turnover=0.0)
                for fee in FEES:
                    if fee != "25" or usd[fee] is not None or not r["filled"]:
                        _check(
                            usd,
                            **{
                                fee: float(
                                    usd["gross"] - volume * (int(fee) + 1) / 10000
                                )
                            },
                        )
            for fee, row in r["by_fee_bp"].items():
                _check(row, scheduled=slots, n=slots - _int(row["missing"], 0, slots))
                if usd[fee] is None:
                    _require(row["missing"] > 0, "missing cash with complete path")
                    _check(row, status="unresolved", net=None, mean=None, drawdown=None)
                    if fee != "25":
                        _check(row, missing=r["unresolved"])
                else:
                    net = usd[fee] / 5000
                    _check(
                        row,
                        status="ok",
                        missing=0,
                        net=net,
                        mean=net / slots,
                        turnover=usd["turnover"] / 5000,
                    )
    _check(direction["zero"], attempts=0)
    cash = {k: r["usd"]["10"] for k, r in direction.items()}
    comparisons = {
        "simple_information": ("C", "A"),
        "advanced_information": ("D", "B"),
        "representation_rich": ("D", "C"),
        **{f"without_{k}": ("C", f"without_{k}") for k in OMIT},
    }
    _check(
        record["cash_difference_before_acquisition_usd"],
        **{
            k: cash[a] - cash[b] if None not in (cash[a], cash[b]) else None
            for k, (a, b) in comparisons.items()
        },
    )
    _keys(record["arbitrage"], FEES)
    for fee, row in record["arbitrage"].items():
        _num(row["turnover_usd"], 0)
        _num(row["closed_pnl_usd"])
        for k in (
            "routes",
            "eligible",
            "pending_checks",
            "blocked_checks",
            "committed",
            "priced",
            "unobservable",
            "unfilled",
            "mismatched",
            "partial",
            "full",
        ):
            _int(row[k], 0, 6 * t)
        _require(
            isinstance(row["rejections"], dict),
            "arbitrage rejections must be an object",
        )
        for count in row["rejections"].values():
            _int(count)
        _require(type(row["pending"]) is bool, "pending must be Boolean")
        _check(
            row,
            decisions=t,
            routes=6 * (t - row["pending_checks"] - row["blocked_checks"]),
            eligible=row["routes"] - sum(row["rejections"].values()),
            committed=row["priced"] + row["unobservable"] + int(row["pending"]),
            priced=sum(row[k] for k in ("full", "partial", "unfilled", "mismatched")),
            fees_usd=row["turnover_usd"] * int(fee) / 10000,
            adverse_usd=row["turnover_usd"] / 10000,
        )
        complete = (
            not row["pending"] and not row["mismatched"] and not row["unobservable"]
        )
        _check(
            row, complete=complete, net_usd=row["closed_pnl_usd"] if complete else None
        )


def check(run, *, root=ROOT, expected_report_sha256=None):
    """Check the public files. A matching digest does not authenticate authorship."""
    _require(isinstance(run, str) and NAME.fullmatch(run), "invalid run identifier")
    root = Path(root).resolve()
    folder = Path("benchmarks/v2") / run
    with _section("public files"):
        seal, dev, source, request, receipt, final, report = (
            _read(root, folder, k)
            for k in (
                "seal",
                "development",
                "development-quality",
                "request",
                "recorded",
                "final-quality",
                "report",
            )
        )
        report_hash = _digest(report)
        if expected_report_sha256 is not None:
            _require(
                report_hash == _sha(expected_report_sha256), "report digest mismatch"
            )
        _chain(root, run, seal, dev, source, request, receipt, final, report)
        t = seal["seconds"]
    with _section("development"):
        _quality(source, dev["quality"], 5400)
        _development(dev)
        _planning(dev)
    with _section("evaluation"):
        eligible = _quality(final, report["quality"], t)
        counts, mse = _scores(report, t, eligible)
        _tests(report["tests"], counts, mse, dev["winners"], t)
        _gates(report, dev["planning"], t)
        required = dict(
            scope="Held-out pooled n and MSE, engine, information and joint contrasts",
            not_reconstructed_from_predictions=[
                "calibration",
                "reversal",
                "passage",
                "regimes",
                "execution",
                "gating",
                "factorial_bp2",
                "information_gain_bp2",
                "diagnostic_intervals",
                "law_diagnostics",
                "feature_inputs",
                "fitted_models",
            ],
            scores=156,
            comparisons_including_joint_and_sensitivity=138,
            status="matched",
            exact_p_values=True,
        )
        verification = report["verification"]
        _keys(
            verification, set(required) | {"max_abs_discrepancy", "abs_tol", "rel_tol"}
        )
        if any(counts.values()):
            _num(verification["max_abs_discrepancy"], 0)
        else:
            _check(verification, max_abs_discrepancy=None)
        _check(verification, **required)
        for field, expected in (("abs_tol", 1e-9), ("rel_tol", 1e-10)):
            _require(report["verification"][field] == expected, f"{field} differs")
    with _section("paper execution"):
        _execution(report["execution"], t)
    return dict(
        status="consistent",
        run=run,
        report_sha256=report_hash,
        seal_sha256=_digest(seal),
        scheduled=t,
        eligible=eligible,
        scored=counts,
        models=len(MODELS),
        scores=len(MODELS) * len(TARGETS) * len(HORIZONS),
        gating=report["gating"],
        scope="Public source digests and aggregate consistency only. No private data, prediction, bootstrap or fill replay.",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument(
        "--expect-report-sha256",
        help="Canonical report digest from an independent reference",
    )
    args = parser.parse_args()
    try:
        result = check(args.run, expected_report_sha256=args.expect_report_sha256)
    except ValueError as exc:
        parser.exit(1, f"Public check failed: {exc}\n")
    print(json.dumps(result, sort_keys=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
