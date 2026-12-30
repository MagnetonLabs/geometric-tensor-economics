"""Check the development median sensitivity using a second receipt calendar.

Uses the same fitted forecasts. Does not use the primary interval calculation.
Evaluates squared losses directly for every feasible endpoint extreme in the
observed development recording. Fails closed when two end marks are absent.
"""

import argparse
import json
import math
from fractions import Fraction
from statistics import median
from unittest.mock import patch

from experiments import receipt_check, v2_study
from gte_ade.v2 import panel, study


def _need(ok, reason):
    if not ok:
        raise ValueError(reason)


def recount(tape, expected):
    rows = {venue: [] for venue in panel.VENUES}

    class Observe(receipt_check._Venue):
        def settle(self, tick, utc):
            super().settle(tick, utc)
            marks = rows[self.name]
            value = None
            if marks and self.seconds[-1][0] == 0:
                book = self.previous_book
                mid = sum(float(book[side][0][0]) for side in ("asks", "bids")) / 2
                value = 10000 * math.log(mid)
            marks.append(value)

    with patch.object(receipt_check, "_Venue", Observe):
        out = receipt_check.recount(tape, limit=study.DEVELOPMENT)
    receipt_check._compare(out, expected)
    return list(zip(*rows.values(), strict=True))


def loss_extremes(initial, end, forecasts, pairs):
    """Use literal loss differences with either survivor as the third mark."""
    _need(len(initial) == len(end) == 3 and None not in initial, "Initial quotes")
    initial_price = median(initial)
    surviving = tuple(x for x in end if x is not None)
    _need(len(surviving) >= 2, "Fewer than two surviving quotes")
    scenarios = [end] if len(surviving) == 3 else [(*surviving, x) for x in surviving]
    scores = {}
    for scenario in scenarios:
        y = Fraction(float(median(scenario) - initial_price))
        loss = {k: (y - v) ** 2 for k, v in forecasts.items()}
        for name, terms in pairs.items():
            gain = sum(loss[left] - loss[right] for left, right in terms)
            scores.setdefault(name, []).append(gain)
    return {k: (min(v), max(v)) for k, v in scores.items()}


def verify_interval(samples, reported):
    _need(reported["n"] == len(samples), "Group count")
    if not samples:
        _need(
            reported == dict(status="empty", n=0, lower=None, upper=None),
            "Empty interval",
        )
        return
    _need(reported["status"] == "bounded", "Unbounded interval")
    lo, hi = [sum(row) / len(samples) for row in zip(*samples, strict=True)]
    a, b = reported["lower"], reported["upper"]
    _need(a <= lo < math.nextafter(a, math.inf), "Lower not rounded outwards")
    _need(b >= hi > math.nextafter(b, -math.inf), "Upper not rounded outwards")


def verify_horizon(marks, frame, pairs, horizon, saved):
    visible = [None not in row for row in marks]
    keys = {x for terms in pairs.values() for pair in terms for x in pair}
    _need(
        len(frame) == len(marks) - study.INITIAL and saved["scheduled"] == len(frame),
        "Grid",
    )
    collected = {k: {g: [] for g in ("common", "recovered", "partial")} for k in pairs}
    amounts = {k: dict.fromkeys(panel.VENUES, Fraction()) for k in pairs}
    missing = dict.fromkeys(panel.VENUES, 0)
    predictions = extra = 0
    for t, row in enumerate(frame.itertuples(index=False), study.INITIAL):
        _need(
            t == row.second and row.horizon == horizon and row.target == "consensus",
            "Alignment",
        )
        expected = all(visible[t - 5 : t + 1])
        _need(
            all(math.isfinite(getattr(row, k)) == expected for k in keys),
            "Forecast clock",
        )
        if not expected:
            continue
        predictions += 1
        if t + horizon >= len(marks):
            extra += 1
            continue
        if all(visible[t : t + horizon + 1]):
            label = "common"
        elif visible[t + horizon]:
            label = "recovered"
        else:
            label = "partial"
        pred = {k: Fraction(float(getattr(row, k))) for k in keys}
        ends = marks[t + horizon]
        results = loss_extremes(marks[t], ends, pred, pairs)
        if label == "partial":
            venue = panel.VENUES[ends.index(None)]
            missing[venue] += 1
        for name, x in results.items():
            collected[name][label].append(x)
            if label == "partial":
                amounts[name][venue] += x[1] - x[0]
    _need(
        saved["predicted"] == predictions
        and saved["past_end"] == extra
        and saved["in_range"] == predictions - extra > 0,
        "Counts",
    )
    _need(
        {k: v for k, v in missing.items() if v} == saved["missing"],
        "Missing identities",
    )
    _need(set(collected) == saved["gain_bp2"].keys(), "Contrast set")
    for name, buckets in collected.items():
        table = saved["gain_bp2"][name]
        for k, v in buckets.items():
            _need(saved[k] == len(v), "Endpoint counts")
            verify_interval(v, table[k])
        x = buckets["common"] + buckets["recovered"]
        verify_interval(x, table["observed_endpoints"])
        verify_interval(x + buckets["partial"], table["all_in_range"])
        _need(
            {v: float(z / (predictions - extra)) for v, z in amounts[name].items()}
            == table["width_by_missing_venue"],
            "Width attribution",
        )
    return len(pairs) * 5


def run(name):
    base, seal = v2_study._verify(name)
    data = json.loads((base / "development-bounds.json").read_text())
    _need(
        data["run"] == name and data["seal_sha256"] == v2_study.digest_json(seal),
        "Different seal",
    )
    tape = v2_study.tape(seal["development"])
    marks = recount(tape, json.loads((base / "development-quality.json").read_text()))
    _need(len(marks) == study.DEVELOPMENT, "Truncated observations")
    forecasts, _, result = v2_study._fit(panel.replay(tape, limit=study.DEVELOPMENT))
    _need(
        v2_study.digest_json(result) == seal["development_result_sha256"]
        and v2_study.digest(tape) == seal["development_tape_sha256"],
        "Changed inputs",
    )
    pairs = data["loss_differences"]
    _need(pairs and all(pairs.values()), "Missing paired comparisons")
    return sum(
        verify_horizon(
            marks, forecasts["consensus", h], pairs, h, data["horizons"][str(h)]
        )
        for h in panel.HORIZONS
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--run", required=True)
    print(
        "Verified",
        run(cli.parse_args().run),
        "development intervals by direct squared losses.",
    )
