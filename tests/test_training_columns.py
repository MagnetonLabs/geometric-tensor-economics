"""Column accounting on controlled designs and an artificial development tape."""

import json

import numpy as np
import pytest
from threadpoolctl import threadpool_limits

from experiments import training_columns as m
from experiments import v2_rehearsal


def projection(prior, extra):
    _, transform = m.predict._fit_innovation(prior, extra)
    return m.block(prior, extra, transform)


def test_constant_columns_have_undefined_fraction():
    info, x = projection(np.arange(10.0)[:, None], np.ones((10, 2)))
    assert info["nonconstant"] == info["kept"] == 0
    assert info["retained_share"] is info["residual_share"] is None
    assert x.shape == (10, 1)


def test_duplicate_and_previous_columns():
    x = np.array([-1.0, -1.0, 1.0, 1.0])
    other = np.array([-1.0, 1.0, -1.0, 1.0])
    # The old design accounts for 1/3 of the standardized nonconstant energy.
    # The duplicate survives projection but is removed from the fitted model.
    prior = x[:, None]
    extra = np.column_stack((x, other, other * 2 + 3, np.zeros(4)))
    stats, result = projection(prior, extra)
    assert stats["nonconstant"] == 3
    assert stats["kept"] == 1
    assert stats["residual_share"] == pytest.approx(2 / 3)
    assert stats["retained_share"] == pytest.approx(1 / 3)
    assert result.shape == (4, 2)
    with pytest.raises(ValueError, match="Selection differs"):
        m.block(prior, extra, None)


def test_coefficient_changes_are_detected():
    prior = np.arange(10.0)[:, None]
    extra = np.square(prior)
    _, transform = m.predict._fit_innovation(prior, extra)
    transform.coef[0, 0] += 1
    with pytest.raises(ValueError, match="Different fitted residuals"):
        m.block(prior, extra, transform)


@pytest.mark.parametrize(
    "extra", [np.ones((2, 1)), np.array([[1.0], [2.0], [np.nan]]), np.ones((3, 0))]
)
def test_no_bad_grid(extra):
    with pytest.raises(ValueError, match="finite"):
        m.block(np.ones((3, 1)), extra, None)


def test_metadata_and_strict_count_at_first_row(tmp_path):
    recording = tmp_path / "artificial.jsonl.gz"
    v2_rehearsal.write_tape(recording, 650, 14)
    data = m.panel.replay(recording, limit=600)
    end, h = 550, 5
    with threadpool_limits(limits=1):
        expected = m.study.train(data, end, h).metadata()
        out = m.describe(data, end, h, expected)
        assert out["observations"] == expected["models"]["consensus"]["estimated_on"]
        assert out["mature_before_first_row"] == sum(
            np.isfinite(data.base.iloc[i]).all()
            and np.isfinite(data.outcome("consensus", h)[i])
            for i in range(295)
        )
        assert (out["B"]["base"], out["D"]["base"], out["full"]["base"]) == (24, 87, 81)
        assert out["D"]["geometry"]["columns"] == 42
        assert out["D"]["interaction"]["columns"] == 12
        with pytest.raises(ValueError, match="Training state"):
            m.describe(data, end, h, {})


def test_run_rejects_changed_development_input(tmp_path, monkeypatch):
    path = tmp_path / "development.jsonl.gz"
    v2_rehearsal.write_tape(path, 605, 31)
    n = 600
    dev = {"folds": [], "fitted": {"5": {}}}
    seal = {
        "development": "development",
        "development_result_sha256": m.protocol.digest_json(dev),
        "development_tape_sha256": m.protocol.digest(path),
    }
    target = tmp_path / "development.json"
    target.write_text(json.dumps(dev))
    monkeypatch.setattr(m.protocol, "_verify", lambda name: (tmp_path, seal))
    monkeypatch.setattr(m.protocol, "tape", lambda name: path)
    monkeypatch.setattr(m.study, "DEVELOPMENT", n)
    monkeypatch.setattr(m.panel, "HORIZONS", (5,))
    monkeypatch.setattr(m, "describe", lambda data, end, h, metadata: [end, h])
    assert m.run("fixture")["horizons"]["5"] == [[n, 5]]
    changed = tmp_path / "changed.jsonl.gz"
    v2_rehearsal.write_tape(changed, 605, 32)
    changed.replace(path)
    with pytest.raises(ValueError, match="Changed development"):
        m.run("fixture")
    target.write_text("{}")
    with pytest.raises(ValueError, match="matching development"):
        m.run("fixture")


def test_verify_requires_exact_release_bytes(tmp_path, monkeypatch):
    monkeypatch.setattr(m, "run", lambda name: {"run": name})
    monkeypatch.setattr(m.protocol, "REPORT", tmp_path)
    monkeypatch.setattr("sys.argv", ["training_columns", "--run", "fixture", "--check"])
    folder = tmp_path / "fixture"
    folder.mkdir()
    path = folder / "development-columns.json"
    path.write_text(json.dumps({"run": "fixture"}, indent=2) + "\n")
    m.main()
    path.write_text("{}")
    with pytest.raises(SystemExit) as failed:
        m.main()
    assert failed.value.code != 0
