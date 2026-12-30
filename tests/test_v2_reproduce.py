"""Only constructed prediction vectors are used in these reconstruction tests."""

import csv
import json
from itertools import product

import numpy as np
import pytest

from experiments.v2_reproduce import _holm, _test, reconstruct, reconstruct_information

WINNERS = {"1": "linear", "5": "zero", "30": "var"}
HEADER = (
    "second",
    "target",
    "horizon",
    "y",
    "linear",
    "geometry",
    "tensor",
    "gte",
    "boost",
    "boost_gte",
    "var",
    "lead_lag",
    "imbalance",
    "zero",
    "raw_spread",
    "volume",
    "kalman",
)


def _table(t=40):
    rows = []
    for target, h in product(("coinbase", "consensus"), (30, 5, 1)):
        for second in reversed(range(t)):
            row = dict.fromkeys(HEADER, 0)
            row.update(
                second=second,
                target=target,
                horizon=h,
                y=(2 if target == "consensus" else -2) if second + h < t else "",
                linear=-2,
                geometry=1,
                tensor=0.5,
                gte=2,
                boost=1,
                boost_gte=-1,
            )
            rows.append(row)
    return rows


def _write(tmp_path, rows, header=HEADER):
    path = tmp_path / "pred.csv"
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path


def test_matching_and_control_definitions(tmp_path):
    rows = _table()
    rows[-1]["var"] = ""
    rows[-2]["y"] = ""
    rows[-3]["gte"] = ""
    report = reconstruct(_write(tmp_path, rows), WINNERS)
    json.dumps(report, allow_nan=False)
    assert report["clock"]["consensus"]["1"] == {
        "scheduled": 40,
        "marked": 38,
        "predicted": 38,
        "partial": 2,
        "n": 36,
    }
    assert report["scores"]["coinbase"]["30"]["gte"] == {"n": 10, "mse_bp2": 16}
    assert report["scores"]["consensus"]["1"]["gte"] == {"n": 36, "mse_bp2": 0}
    assert report["scores"]["consensus"]["1"]["linear"] == {"n": 36, "mse_bp2": 16}
    assert len(report["contrasts"]) == 18
    expected = {
        "combined": 16,
        "tensor": 1,
        "geometry": 2.25,
        "trees": -8,
        "zero": 4,
        "winner": 16,
    }
    for contrast, mean in expected.items():
        actual = report["contrasts"][f"1_{contrast}"]
        assert actual["mean"] == mean
        assert actual["status"] == "constant"
        assert actual["p_raw"] is None
        assert not actual["improved"]
    assert report["contrasts"]["5_winner"]["control"] == "zero"
    assert report["contrasts"]["30_winner"]["control"] == "var"


def test_empty_outcomes(tmp_path):
    report = reconstruct(_write(tmp_path, _table(1)), WINNERS, block=60)
    json.dumps(report, allow_nan=False)
    assert report["scores"]["consensus"]["5"]["geometry"]["mse_bp2"] is None
    for result in report["contrasts"].values():
        assert result["n"] == 0
        assert result["status"] == "no_pairs"
        assert result["mean"] is None
        assert result["p_holm"] is None


@pytest.mark.parametrize(
    "mutate",
    [
        lambda rows: rows.pop(),
        lambda rows: rows.append(rows[0]),
        lambda rows: rows[-1].update(second=-1),
        lambda rows: rows[-1].update(second=999),
        lambda rows: rows[-1].update(horizon=10),
        lambda rows: rows[-1].update(target="unknown"),
        lambda rows: rows[-1].update(gte="NaN"),
        lambda rows: rows[-1].update(linear="inf"),
        lambda rows: rows[-1].update(zero=0.5),
        lambda rows: rows[0].update(y=0),
    ],
)
def test_invalid_panel(tmp_path, mutate):
    rows = _table()
    mutate(rows)
    with pytest.raises(ValueError):
        reconstruct(_write(tmp_path, rows), WINNERS)


def test_reject_incorrect_headers(tmp_path):
    for header in (HEADER[:-1], HEADER + ("linear",)):
        with pytest.raises(ValueError, match="columns"):
            reconstruct(_write(tmp_path, _table(), header), WINNERS)


@pytest.mark.parametrize(
    "winners",
    [
        {},
        {**WINNERS, "30": "gte"},
        {**WINNERS, "1": "boost_gte"},
        {1: "var", 5: "linear", 30: "zero"},
    ],
)
def test_no_implicit_winner(tmp_path, winners):
    with pytest.raises(ValueError, match="winner"):
        reconstruct(tmp_path / "unused.csv", winners)


def test_invalid_block(tmp_path):
    with pytest.raises(ValueError, match="block"):
        reconstruct(tmp_path / "unused.csv", WINNERS, block=10)


def test_overflow_does_not_look_like_missing_data(tmp_path):
    rows = _table()
    rows[-1]["linear"] = -1e300
    with pytest.raises(FloatingPointError):
        reconstruct(_write(tmp_path, rows), WINNERS)


def test_main_and_sensitivity_blocks_match_literal_resampling(tmp_path):
    t = 1243
    rows = _table(t)
    noise = np.random.default_rng(401).normal(size=t)
    for row in rows:
        i = row["second"]
        row["linear"] = 1 + noise[i] / 3
        row["gte"] = 1.0
        if 50 <= i < 100 or 895 <= i < 941:
            row["volume"] = ""
    path = _write(tmp_path, rows)
    d = (1 - noise / 3) ** 2 - 1
    d[50:100] = d[895:941] = d[-1] = np.nan
    for block in (60, 120):
        report = reconstruct(path, WINNERS, block=block)
        main = report["contrasts"]["1_combined"]
        assert main == report["contrasts"]["1_winner"]
        assert main["n"] == t - 50 - 46 - 1
        assert main["status"] == "ok"
        starts = np.random.default_rng(1729).integers(t, size=(4999, -(-t // block)))
        samples = []
        for chunk in np.array_split(starts, 50):
            selected = (chunk[:, :, None] + np.arange(block)) % t
            samples.extend(
                np.nanmean(d[selected.reshape(len(chunk), -1)[:, :t]], axis=1)
            )
        mean = np.nanmean(d)
        lower, upper = np.quantile(samples, [0.025, 0.975])
        p = (1 + np.count_nonzero(np.abs(samples - mean) >= abs(mean))) / 5000
        assert main["mean"] == pytest.approx(mean, abs=1e-13)
        assert main["lower"] == pytest.approx(lower, abs=1e-13)
        assert main["upper"] == pytest.approx(upper, abs=1e-13)
        assert main["p_raw"] == p
        assert main["p_holm"] >= p
    too_short = reconstruct(path, WINNERS, block=300)
    assert too_short["contrasts"]["1_combined"]["status"] == "insufficient_blocks"


def test_holm_retains_untestable_and_duplicate_pairs():
    results = {
        str(i): dict(p_raw=p, mean=(-1 if i == 0 else 1))
        for i, p in enumerate([0.002, 0.002, 0.003, 0.08] + [None] * 14)
    }
    _holm(results)
    assert results["0"]["p_holm"] == results["1"]["p_holm"] == pytest.approx(0.036)
    assert results["0"]["significant"] and not results["0"]["improved"]
    assert results["1"]["improved"]
    assert results["2"]["p_holm"] == pytest.approx(0.048)
    assert results["3"]["p_holm"] == 1


def test_numerically_singular_or_unobserved_draws():
    starts = np.array([[0] * 10, [1] * 10])
    periodic = np.tile([1.0, 2.0], 600)
    assert _test(periodic, 120, starts)["status"] == "unusable_resamples"
    sparse = np.full(1201, np.nan)
    # The second resample starts at 1. Its complete blocks end at 120
    # and its final one-row block is missing, so the denominator is zero.
    sparse[0] = 1
    sparse[121::120] = np.arange(9) + 1
    starts = np.array([[0] * 11, [1] * 11])
    result = _test(sparse, 120, starts)
    assert result["active_blocks"] == 10
    assert result["status"] == "unusable_resamples"
    assert result["p_raw"] is None
    assert result["upper"] is None


def test_integer_ties_and_partial_inference():
    # Repeating one block twenty times samples its average. The sample average
    # is 2. Both the shift to 0 and the shift to 4 are exact two-sided ties.
    x = np.repeat([0, 1, 2, 3, 4] * 4, 120).astype(float)
    starts = np.repeat((120 * np.arange(5))[:, None], 20, axis=1)
    result = _test(x, 120, starts)
    assert result["active_blocks"] == 16
    assert result["mean"] == 2
    assert result["p_raw"] == 3 / 6
    assert result["lower"] == pytest.approx(0.1)
    assert result["upper"] == pytest.approx(3.9)
    same_starts = np.zeros_like(starts)
    assert _test(x, 120, same_starts)["status"] == "unusable_resamples"


def test_nonzero_effects_have_symmetric_two_sided_tests():
    x = np.random.default_rng(401).uniform(1.0, 2.0, size=1200)
    starts = np.random.default_rng(1729).integers(len(x), size=(4999, 10))
    positive = _test(x, 120, starts)
    negative = _test(-x, 120, starts)
    assert positive["p_raw"] == negative["p_raw"] == 1 / 5000
    assert positive["lower"] == pytest.approx(-negative["upper"])
    assert positive["upper"] == pytest.approx(-negative["lower"])


EXTRA = (
    "A",
    "B",
    "C",
    "D",
    "prices_depth",
    "prices_depth_quotes",
    "without_depth",
    "without_quotes",
    "without_trades",
    "without_coinbase",
    "without_kraken",
    "without_bitstamp",
    "product",
)


def _extended(t=40):
    rows = _table(t)
    for row in rows:
        row.update(dict.fromkeys(EXTRA, 1))
        row.update(A=-3, B=-2, C=-1, D=1)
    return rows


def test_information_contrasts_and_secondary_scores(tmp_path):
    rows = _extended()
    # Keep the other horizons distinct so neither pooling nor using the
    # first available horizon can accidentally recover the expected values.
    for row in rows:
        if row["horizon"] != 5:
            row["B"] = 7
    path = _write(tmp_path, rows, HEADER + EXTRA)
    result = reconstruct_information(path, WINNERS)
    json.dumps(result, allow_nan=False)
    assert set(result["scores"]["consensus"]["5"]) == set(EXTRA)
    assert result["scores"]["consensus"]["5"]["B"] == {"n": 35, "mse_bp2": 16}
    assert result["scores"]["coinbase"]["5"]["B"] == {"n": 35, "mse_bp2": 0}
    assert result["scores"]["consensus"]["1"]["B"] == {"n": 39, "mse_bp2": 25}
    assert result["scores"]["coinbase"]["30"]["without_depth"] == {
        "n": 10,
        "mse_bp2": 9,
    }
    effects = {key: value["mean"] for key, value in result["contrasts"].items()}
    assert effects == {
        "data_simple": 16,
        "data_advanced": 15,
        "representation_prices": 9,
        "representation_rich": 8,
        "interaction": -1,
    }
    old = reconstruct(path, WINNERS)
    assert len(result["joint"]) == 23
    assert result["joint"] == old["contrasts"] | result["contrasts"]


def test_information_comparison_intersection_and_missing_fields(tmp_path):
    rows = _extended()
    for row in rows:
        if row["second"] == 1:
            row["product"] = ""
        if row["second"] == 3:
            row["var"] = ""
    result = reconstruct_information(
        _write(tmp_path, rows, HEADER + EXTRA), WINNERS, block=300
    )
    assert result["clock"]["consensus"]["5"]["partial"] == 2
    assert result["scores"]["consensus"]["5"]["A"]["n"] == 33
    assert (
        result["joint"]["5_tensor"]["n"]
        == result["contrasts"]["interaction"]["n"]
        == 33
    )
    with pytest.raises(ValueError, match="columns"):
        reconstruct_information(_write(tmp_path, rows, HEADER + EXTRA[:-1]), WINNERS)
    rows[0]["without_bitstamp"] = "NaN"
    with pytest.raises(ValueError, match="missing"):
        reconstruct_information(_write(tmp_path, rows, HEADER + EXTRA), WINNERS)


def test_information_corrects_five_and_23_separately(tmp_path):
    t = 1261
    scale = np.random.default_rng(2026).uniform(1.0, 1.1, size=t)
    rows = _extended(t)
    for row in rows:
        x = scale[row["second"]]
        row.update(A=2 + 5 * x, B=2 + 4 * x, C=2 + 3.5 * x, D=2 + x)
    path = _write(tmp_path, rows, HEADER + EXTRA)
    result = reconstruct_information(path, WINNERS, block=120)
    for name, info in result["contrasts"].items():
        joint = result["joint"][name]
        assert info["p_raw"] == joint["p_raw"] == 1 / 5000
        assert info["p_holm"] == 5 / 5000
        assert joint["p_holm"] == 23 / 5000
        assert info["improved"] and joint["improved"]
        assert info["lower"] == joint["lower"]
    step = result["contrasts"]["interaction"]
    assert step["mean"] == pytest.approx(
        (3.5**2 - 1 - (5**2 - 4**2)) * np.mean(scale[:-5] ** 2)
    )


def test_information_empty_outcomes_stay_untestable(tmp_path):
    result = reconstruct_information(
        _write(tmp_path, _extended(3), HEADER + EXTRA), WINNERS, block=60
    )
    json.dumps(result, allow_nan=False)
    for name, info in result["contrasts"].items():
        assert info["status"] == "no_pairs"
        assert info["p_holm"] is None
        assert result["joint"][name]["p_holm"] is None
