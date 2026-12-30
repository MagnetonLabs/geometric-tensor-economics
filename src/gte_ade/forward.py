"""Prospective, paper-only BTC/USD observations. No broker or order endpoint."""

import argparse
import hashlib
import json
import math
import sqlite3
import sys
import time
from contextlib import closing, redirect_stdout
from pathlib import Path

import httpx
import pandas as pd

from . import backtest, discovery, evaluation, geometry, live_data, validation_data
from .discovery import MODELS, build_features, fit_live, predict_live
from .evaluation import FEE, MARGINS, paper_position

DATABASE = Path("data/raw/forward/events.sqlite3")
REPORT = Path("benchmarks/validation/report.json")
HOUR = pd.Timedelta(hours=1)
WINDOW = pd.Timedelta(seconds=30)
CAPITAL = 10_000.0
MAX_SPREAD_BP = 10
HORIZON = 6
STRATEGIES = ("gte", "baseline")
ARMS = ("frozen", "adaptive")


def _now():
    return pd.Timestamp.now(tz="UTC")


def _append(db, kind, stamp, *, at=None, **data):
    db.execute(
        "INSERT INTO events(kind,stamp,recorded_at,payload) VALUES(?,?,?,?)",
        (
            kind,
            stamp.isoformat(),
            (_now() if at is None else at).isoformat(),
            json.dumps(data, allow_nan=False),
        ),
    )


def _read(db, kind, stamp=None):
    sql = "SELECT payload FROM events WHERE kind=?"
    args = [kind]
    if stamp is not None:
        sql += " AND stamp=?"
        args.append(stamp.isoformat())
    row = db.execute(sql + " ORDER BY seq DESC LIMIT 1", args).fetchone()
    return json.loads(row[0]) if row else None


def _open(path, config):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=60)
    try:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS events(
           seq INTEGER PRIMARY KEY, kind TEXT NOT NULL, stamp TEXT NOT NULL,
           recorded_at TEXT NOT NULL, payload TEXT NOT NULL, UNIQUE(kind,stamp));
        CREATE TRIGGER IF NOT EXISTS keep_rows BEFORE DELETE ON events
          BEGIN SELECT RAISE(ABORT, 'append-only log'); END;
        CREATE TRIGGER IF NOT EXISTS keep_values BEFORE UPDATE ON events
          BEGIN SELECT RAISE(ABORT, 'append-only log'); END;
        """)
        with db:
            db.execute("BEGIN IMMEDIATE")
            prior = _read(db, "config")
            if prior is None:
                _append(db, "config", _now(), **config)
            elif prior != config:
                raise ValueError("Run configuration changed. Use a separate database")
        return db
    except Exception:
        db.close()
        raise


def _book_problem(book, boundary):
    """Check at use time, before the slower candle requests."""
    if not book:
        return "missing_book"
    if book["stale"] or not book["exchange_time"]:
        return "stale"
    request, receipt, exchange = (
        pd.Timestamp(book[k]) for k in ("requested_at", "received_at", "exchange_time")
    )
    now = _now()
    if min(request, exchange) < boundary:
        return "pre_boundary"
    if now > boundary + WINDOW or receipt > boundary + WINDOW:
        return "late"
    if (
        not request <= receipt <= now
        or receipt - request > live_data.MAX_AGE
        or now - exchange > live_data.MAX_AGE
        or exchange > receipt + live_data.CLOCK_SKEW
    ):
        return "stale"
    if not 0 < book["bid"] < book["ask"] < math.inf:
        return "invalid_book"
    if (book["ask"] / book["bid"] - 1) * 10_000 > MAX_SPREAD_BP:
        return "wide_spread"
    return None


def _account(state, target, book, problem, boundary):
    """One independent account. Sell the previous lot before any new buy."""
    if target not in (0, evaluation.SIZE):
        raise ValueError("Unexpected forward position")
    orders = []
    state = dict(state)
    fee = FEE / 10_000
    for side in ("sell", "buy"):
        buy = side == "buy"
        if state.get("blocked") and not buy:
            continue
        if not (target if buy else state.get("lot")):
            continue
        decision = (
            (boundary - 2 * HOUR).isoformat() if buy else state["lot"]["decision"]
        )
        action = dict(side=side, decision=decision)
        orders.append(action)
        if state.get("blocked"):
            action["status"] = "blocked"
            continue
        notional = CAPITAL * target if buy else state["lot"]["notional"]
        action["entry_usd"] = notional
        if buy and state["cash"] < notional * (1 + fee):
            action["status"] = "unfunded"
            continue
        reason = problem
        if reason is None:
            level = "ask" if buy else "bid"
            price = book[level]
            quantity = notional / price if buy else state["lot"]["btc"]
            action.update(
                price=price, btc=quantity, displayed_btc=book[level + "_size"]
            )
            if not quantity <= action["displayed_btc"] < math.inf:
                reason = "insufficient_size"
        if reason:
            action.update(status="unfilled" if buy else "unpriced", reason=reason)
            if not buy:
                state["blocked"] = True
            continue
        value = quantity * price
        action.update(status="paper_fill", fee_usd=value * fee)
        if buy:
            state["lot"] = dict(btc=quantity, notional=notional, decision=decision)
            state["cash"] -= value * (1 + fee)
        else:
            state["cash"] += value * (1 - fee)
            action["net_usd"] = value * (1 - fee) - notional * (1 + fee)
            state["closed"] += 1
            state["realized_usd"] += action["net_usd"]
            del state["lot"]
    return state, orders


def _paper(db, boundary, book, problem):
    # t denotes the hour's start, so close[t+1] is observed at t+2.
    if boundary.hour % HORIZON != 2:
        return
    prior = _read(db, "paper") or {}
    # A forecast must be on the record before the scheduled entry boundary.
    row = db.execute(
        "SELECT payload FROM events WHERE kind='forecast' AND stamp=? AND recorded_at<?",
        ((boundary - 2 * HOUR).isoformat(), boundary.isoformat()),
    ).fetchone()
    decision = json.loads(row[0]) if row else {}
    accounts, actions = {}, {}
    for arm in ARMS:
        for strategy in STRATEGIES:
            key = f"{arm}.{strategy}"
            state = prior.get("accounts", {}).get(
                key, dict(cash=CAPITAL, closed=0, realized_usd=0.0)
            )
            target = decision.get("targets", {}).get(key, 0)
            accounts[key], actions[key] = _account(
                state, target, book, problem, boundary
            )
    _append(db, "paper", boundary, accounts=accounts, actions=actions)


def _observe(db, boundary):
    """Persist the actual book and any due actions before requesting bars."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        previous = _read(db, "hour")
        if previous:
            last = pd.Timestamp(previous["boundary"])
            if last > boundary:
                raise ValueError("Clock precedes the last observed hour")
            if last == boundary:
                return previous
            if not _read(db, "forecast", last - HOUR):
                _append(db, "missed", last, reason="interrupted_before_forecast")
            while last + HOUR < boundary:
                last += HOUR
                _append(db, "missed", last, reason="missed_hour")
                _paper(db, last, None, "missed_hour")
        book = error = None
        try:
            book = live_data.top_of_book("coinbase")
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            error = type(exc).__name__
        problem = _book_problem(book, boundary)
        hour = dict(
            boundary=boundary.isoformat(), book=book, problem=problem, error=error
        )
        _append(db, "hour", boundary, **hour)
        _paper(db, boundary, book, problem)
        return hour


def _labeled(db):
    """Only previously logged feature vectors and observed returns enter a fit."""
    rows = db.execute("""
        SELECT f.stamp, json_extract(f.payload,'$.features'), json_extract(l.payload,'$.y')
        FROM events f JOIN events l ON f.stamp=l.stamp
        WHERE f.kind='forecast' AND l.kind='label'
          AND json_extract(l.payload,'$.y') IS NOT NULL ORDER BY f.stamp
    """)
    return pd.DataFrame.from_dict(
        {pd.Timestamp(t): dict(json.loads(x), y=y) for t, x, y in rows},
        orient="index",
    )


def _mature(db, frame, boundary):
    """Use the first completed-bars response containing both prices after exit."""
    pending = db.execute(
        """
        SELECT f.stamp FROM events f LEFT JOIN events l
          ON f.stamp=l.stamp AND l.kind='label'
        WHERE f.kind='forecast' AND f.stamp<=? AND l.stamp IS NULL
          AND json_extract(f.payload,'$.status')='ok'
        ORDER BY f.stamp
    """,
        ((boundary - 8 * HOUR).isoformat(),),
    ).fetchall()
    count = 0
    for (stamp,) in pending:
        t = pd.Timestamp(stamp)
        entry, exit_ = frame.coinbase.reindex([t + HOUR, t + 7 * HOUR])
        if pd.isna(entry) or pd.isna(exit_):
            if t + HOUR >= frame.index[0]:
                continue
            _append(
                db,
                "label",
                t,
                observed_at=boundary.isoformat(),
                y=None,
                reason="expired",
            )
        else:
            _append(
                db,
                "label",
                t,
                observed_at=boundary.isoformat(),
                entry=float(entry),
                exit=float(exit_),
                y=float(exit_ / entry - 1),
            )
            count += 1
    return count


class Study:
    """Frozen fit on the verified panel, adaptive fit on panel plus live outcomes."""

    def __init__(self, panel, report):
        digest = hashlib.sha256(panel.to_csv().encode()).hexdigest()
        if digest != report["panel_sha256"]:
            raise ValueError("Verified data and validation report differ")
        self.margins = {
            k: report["validation"]["models"][k]["margin_bp"] for k in STRATEGIES
        }
        if any(m is not None and m not in MARGINS for m in self.margins.values()):
            raise ValueError("Unexpected validation margin")
        self.features = build_features(panel)
        self.close = panel.coinbase
        self.frozen = fit_live(self.features, self.close, panel.index[-1] + HOUR)
        self.config = dict(
            version=1,
            code_sha256={
                Path(path).name: hashlib.sha256(Path(path).read_bytes()).hexdigest()
                for path in (
                    __file__,
                    backtest.__file__,
                    discovery.__file__,
                    geometry.__file__,
                    live_data.__file__,
                    validation_data.__file__,
                    evaluation.__file__,
                    Path("uv.lock"),
                )
            },
            panel_sha256=digest,
            margins_bp=self.margins,
            capital_usd=CAPITAL,
            fee_bp=FEE,
            horizon=HORIZON,
            window_s=WINDOW.total_seconds(),
            max_spread_bp=MAX_SPREAD_BP,
        )

    def _forecast(self, db, frame, t):
        row = build_features(frame).iloc[-1]
        if row.isna().any():
            return dict(status="input_gap")
        adaptive = fit_live(self.features, self.close, t, matured=_labeled(db))
        scores, fits, targets = {}, {}, {}
        for name, model in (("frozen", self.frozen), ("adaptive", adaptive)):
            values = predict_live(model, row)
            values["momentum"] = float(
                frame.coinbase.iloc[-1] / frame.coinbase.iloc[-7] - 1
            )
            scores[name] = {k: values[k] for k in MODELS}
            fits[name] = dict(
                n_train=model.n_train, last_exit=model.last_exit.isoformat()
            )
            if t.hour % HORIZON == 0:
                for k in STRATEGIES:
                    targets[f"{name}.{k}"] = paper_position(
                        values[k], fee_bp=FEE, margin_bp=self.margins[k]
                    )
        return dict(
            status="ok",
            features=row.to_dict(),
            scores=scores,
            fits=fits,
            targets=targets,
        )

    def capture(self, database=DATABASE):
        """Capture at most the most recent completed hour. Never backdate a prediction."""
        with closing(_open(database, self.config)) as db:
            boundary = _now().floor("h")
            t = boundary - HOUR
            if t < self.frozen.asof:
                raise ValueError(
                    "Historical panel must end before prospective decisions"
                )
            hour = _observe(db, boundary)
            with db:
                db.execute("BEGIN IMMEDIATE")
                previous = _read(db, "forecast", t)
                added = 0
                if previous is None:
                    frame = None
                    try:
                        frame = live_data.latest_bars(boundary)
                    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                        result = dict(
                            status="bars_unavailable", error=type(exc).__name__
                        )
                    if frame is not None:
                        if len(frame) != 96 or frame.index[-1] != t:
                            raise ValueError("Unexpected latest candle calendar")
                        result = self._forecast(db, frame, t)
                        bars = frame.rename(index=lambda i: i.isoformat())
                        _append(
                            db,
                            "candles",
                            boundary,
                            receipts=frame.attrs.get("receipts", {}),
                            bars=bars.astype(object)
                            .where(bars.notna(), None)
                            .to_dict("split"),
                        )
                    recorded = _now()
                    if recorded >= t + 2 * HOUR:
                        result = dict(status="late_forecast")
                    _append(db, "forecast", t, at=recorded, **result)
                    if frame is not None:
                        added = _mature(db, frame, boundary)
                else:
                    result = previous
            return dict(
                hour=hour,
                decision=t.isoformat(),
                repeated=previous is not None,
                forecast=result,
                labels_added=added,
                paper=_read(db, "paper", boundary),
            )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--steps", type=int, default=1, help="Immediate capture then hourly, 1–744"
    )
    parser.add_argument("--database", type=Path, default=DATABASE)
    args = parser.parse_args(argv)
    if not 1 <= args.steps <= 744:
        parser.error("--steps must be between 1 and 744")
    report = json.loads(REPORT.read_text())
    with redirect_stdout(sys.stderr):
        study = Study(validation_data.verify(), report)
    for i in range(args.steps):
        result = study.capture(args.database)
        print(json.dumps(result, allow_nan=False), flush=True)
        if i + 1 < args.steps:
            wake = (
                pd.Timestamp(result["hour"]["boundary"])
                + HOUR
                + pd.Timedelta(seconds=2)
            )
            while (remaining := (wake - _now()).total_seconds()) > 0:
                time.sleep(remaining)


if __name__ == "__main__":
    main()
