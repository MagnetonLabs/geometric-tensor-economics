"""Every sensitivity comparison keeps the recorded foreground price path."""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from experiments import development_clock as dc
from experiments import v2_rehearsal


def forecasts(n, y):
    return pd.DataFrame(dict.fromkeys(dc.study.ALL, np.zeros(n)) | {"y": y})


def test_peer_interruption_cost_is_observable_and_does_not_fill_original():
    x = np.array([1.0, 2.0, 1.0, 6.0, 8.0, 8.0])
    matched = np.array([0.0, np.nan, np.nan, 2.0, np.nan, np.nan])
    frame = forecasts(len(x), matched)
    result = dc.selection(frame, x, 2)
    assert result["common"]["mse_bp2"]["zero"] == 2
    assert result["common"]["flat"] == 1
    assert result["interrupted_peers_only"]["mse_bp2"]["zero"] == (16 + 49) / 2
    assert result["coinbase_observable"]["mse_bp2"]["zero"] == (0 + 16 + 49 + 4) / 4
    assert result["interrupted_peers_only"]["up"] == 2
    assert result["past_end"] == 2
    assert result["interrupted_coinbase"] == 0
    np.testing.assert_equal(frame.y.to_numpy(), matched)


def test_coinbase_gap_blocks_crossing_even_with_endpoints_and_deadline():
    x = np.array([1.0, np.nan, 0.0, 3.0])
    frame = forecasts(len(x), np.nan)
    frame.loc[1, list(dc.study.ALL)] = np.nan
    result = dc.selection(frame, x, 2)
    assert result["eligible"] == 3 and result["past_end"] == 2
    assert result["interrupted_coinbase"] == 1
    assert result["coinbase_observable"]["mse_bp2"]["zero"] is None
    assert result["interrupted_peers_only"]["n"] == 0
    frame.loc[0, "y"] = -1.0
    with pytest.raises(ValueError, match="aligned Coinbase"):
        dc.selection(frame, x, 2)


def test_refuse_inconsistent_forecast_grid_and_missing_observation():
    x = np.array([1.0, 2.0, 3.0])
    frame = forecasts(len(x), [1.0, 2.0, np.nan])
    with pytest.raises(ValueError, match="aligned Coinbase"):
        dc.selection(frame, x, 1)
    frame.loc[0, "B"] = np.nan
    with pytest.raises(ValueError, match="mask"):
        dc.selection(frame, x, 1)
    with pytest.raises(ValueError, match="grid"):
        dc.selection(frame, x, 3)
    with pytest.raises(ValueError, match="Missing initial"):
        dc.selection(forecasts(3, np.nan), [0.0, np.nan, 1.0], 1)


def test_passage_counts_include_last_unresolved_and_split_ties_low():
    frame = pd.DataFrame(
        dict(
            linear=[0.0, 0.0, np.nan, 0.0, 0.0, 0.0],
            variation=[1.0, 2.0, 3.0, 4.0, 5.0, 3.0],
            passage=[0, 1, 3, 2, np.nan, 3],
        )
    )
    stats = dc.passage(frame, 3.0)
    assert stats == {"low": [1, 1, 0, 1, 0], "high": [0, 0, 1, 0, 1]}
    table = dc.assessment.passage_bins(frame, 3.0)
    assert np.allclose(table[0], np.array(stats["low"]) / 3)
    assert np.allclose(table[1], np.array(stats["high"]) / 2)
    frame.loc[0, "passage"] = 0.4
    with pytest.raises(ValueError, match="code"):
        dc.passage(frame, 3.0)


def test_alignment_checks_worst_origin_separation():
    now = 10 * dc.SECOND

    def book(v, offset):
        return dict(
            mono_ns=now,
            exchange_ns=now,
            venue=v,
            generation=1,
            clock_ok=True,
            min_origin_ns=now - offset,
            max_origin_ns=now,
            bids=[["100", "1"]],
            asks=[["101", "1"]],
        )

    books = {"coinbase": book("coinbase", dc.SECOND // 2), "kraken": book("kraken", 0)}
    frame = SimpleNamespace(mono_ns=now, utc_ns=now, books=books)
    assert dc._origin_pair(frame) == "aligned"
    books["coinbase"]["min_origin_ns"] -= 1
    assert dc._origin_pair(frame) == "too_far"
    books["kraken"]["clock_ok"] = False
    assert dc._origin_pair(frame) == "missing_or_unbounded"
    books.clear()
    assert dc._origin_pair(frame) == "missing_or_unbounded"


def test_artificial_record_has_a_separate_coinbase_clock(tmp_path):
    path = tmp_path / "artificial.jsonl.gz"
    v2_rehearsal.write_tape(path, 561, 12)
    times, x = [], []
    data = dc.panel.from_frames(dc._record(path, 550, x, times), limit=550)
    assert len(x) == len(times) == 550
    assert np.isnan(x[0])
    assert len([k for k in times if k == "aligned"]) > 500
    y = data.reference("coinbase")
    assert np.any(np.isnan(y) & np.isfinite(x))
    known = np.isfinite(y)
    np.testing.assert_array_equal(y[known], np.asarray(x)[known])
