"""The manuscript consumes aggregates, never observations or generated market scores."""

import json

import pytest

from experiments import manuscript as m


@pytest.fixture
def reports(tmp_path, monkeypatch):
    """Exercise the presentation layer after the tested protocol checker."""
    comparison = dict(
        synthetic=True, first_report_sha256="a" * 64, second_report_sha256="b" * 64
    )
    folder = tmp_path / "benchmarks/v2"
    folder.mkdir(parents=True)
    (folder / "comparison.json").write_text(json.dumps(comparison))
    monkeypatch.setattr(m.v2_repeat, "compare", lambda root: comparison.copy())

    def bundle(i):
        n = 120 * i
        scored = {h: n for h in m.v2_report.H}
        score = {k: dict(mse_bp2=(z + 1) * 0.01 * i) for z, k in enumerate(m.NAMES)}
        levels = {h: score.copy() for h in scored}
        q = dict(
            records=10000 * i,
            scheduled_seconds=2 * n,
            coverage=dict(
                valid_seconds=n + 10, six_mark_seconds=n + 2, trade_seconds=n // 2
            ),
        )
        groups = dict(low=dict(n=n // 3), high=dict(n=2 * n // 3))
        interval = dict(mean=-i / 10, lower=-i / 5, upper=0.0)
        engine = {f"{h}_{k}" for k in m.v2_report.ENGINE for h in m.v2_report.H}
        block = dict(
            joint={
                k: dict(**interval, p_holm=0.061)
                for k in engine | m.v2_report.INFO.keys()
            },
            information={k: dict(p_holm=0.017) for k in m.v2_report.INFO},
            engine={k: dict(p_holm=0.025) for k in engine},
        )
        execution = dict(
            eligible=n,
            gross_crosses=n // 2,
            net_candidates=2,
            committed=1,
            full=0,
            partial=0,
            mismatched=1,
            complete=False,
            net_usd=None,
        )
        out = dict(
            tests={
                "120": block,
                "diagnostic_intervals": dict.fromkeys(m.GROUPS, interval),
                "information_gain_bp2": dict.fromkeys(m.GROUPS, interval["mean"]),
            },
            scores=dict(consensus=levels),
            regimes=dict(consensus={"5": groups}),
            execution=dict(arbitrage={k: execution.copy() for k in m.v2_report.FEES}),
        )
        return ({"scored": scored}, {}, {}, {}, q, out)

    items = [bundle(1), bundle(2)]

    def load(root, run, expected):
        assert root == tmp_path.resolve()
        assert expected == comparison[run + "_report_sha256"]
        return items[m.PERIODS.index(run)]

    monkeypatch.setattr(m.v2_report, "_load", load)
    return dict(root=tmp_path, synthetic=True), items, comparison


def test_order_and_scope(reports):
    args, _, _ = reports
    with pytest.raises(ValueError, match="synthetic"):
        m.render(root=args["root"])
    tex = m.render(**args)
    assert tex.count(r"\newcommand{\Gte") == tex.count("Artificial observations.") == 5
    assert tex.count("circle (2.3pt)") == tex.count("rectangle ++(4.1,4.1)") == 11
    assert tex.count("$0.0610$") == 22
    assert tex.count("$0.0250$") == 12
    assert tex.count("$0.0170$") == 10
    assert "Records including closure & 10,000 & 20,000" in tex
    assert "A. Prices & $0.0100$ & $0.0100$ & $0.0100$ & $0.0200$" in tex
    assert tex.count(r" & --- \\") == 8
    assert set(m.NAMES) == set(m.v2_report.METHODS)
    assert set(m.GROUPS) == set(m.v2_report.DIAGNOSTICS)


def test_identity_mismatch(reports):
    args, _, comparison = reports
    comparison["first_report_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="Comparison differs"):
        m.render(**args)


def test_no_extra_forecasts_or_missing_methods(reports):
    args, items, _ = reports
    del items[0][-1]["scores"]["consensus"]["5"]["B"]
    with pytest.raises(ValueError, match="unlabelled"):
        m.render(**args)


def test_source_gain_agrees_with_interval_record(reports):
    args, items, _ = reports
    items[0][-1]["tests"]["information_gain_bp2"]["liquidity"] = 10.0
    with pytest.raises(ValueError, match="mean differs"):
        m.render(**args)


@pytest.mark.parametrize("key", ["mean", "lower", "upper"])
def test_trade_rows_agree_in_both_periods(reports, key):
    args, items, _ = reports
    spec = items[1][-1]["tests"]
    entries = spec["diagnostic_intervals"]
    entries["trades_conditional"] = entries["trades_conditional"] | {key: 0.05}
    if key == "mean":
        spec["information_gain_bp2"]["trades_conditional"] = 0.05
    with pytest.raises(ValueError, match=key + " differs"):
        m.render(**args)


def test_unknown_cash_flow_and_unsafe_value(reports):
    args, items, _ = reports
    x = items[1][-1]["execution"]["arbitrage"]["5"]
    x["net_usd"] = 0
    with pytest.raises(ValueError, match="Unresolved"):
        m.render(**args)
    x.update(complete=True, net_usd=None)
    with pytest.raises(ValueError, match="missing cash"):
        m.render(**args)
    x.update(complete=True, net_usd=r"\input{unknown}")
    with pytest.raises(ValueError, match="number"):
        m.render(**args)


@pytest.mark.parametrize("family", ["information", "engine", "joint"])
def test_do_not_mislabel_correction_size(reports, family):
    args, items, _ = reports
    items[0][-1]["tests"]["120"][family].popitem()
    with pytest.raises(ValueError, match="family size"):
        m.render(**args)


def test_missing_interval_and_no_effect(reports):
    args, items, _ = reports
    for b in items:
        block = b[-1]["tests"]["120"]
        for x in block["joint"].values():
            x.update(mean=0, lower=None, upper=None, p_holm=None)
    text = m.render(**args)
    assert text.count("circle (2.3pt)") == 11 and "line width=0.9pt" not in text
    block["joint"]["5_tensor"]["lower"] = 0
    with pytest.raises(ValueError, match="interval"):
        m.render(**args)


@pytest.mark.parametrize(
    "values", [[], [None], [0], [0.1, -0.001, 1e-5], [3, 7], [-5, -2], [1e-8]]
)
def test_scale_brackets_all_points_and_zero(values):
    left, right, step = m._scale(values)
    assert left <= 0 <= right and step > 0 and 0 < right - left <= 4
    assert all(x is None or left * step <= x <= right * step for x in values)


def test_number_preserves_small_gains_and_missingness():
    assert m.number(None) == "---"
    assert m.number(1234.5) == "$1234.5000$"
    assert m.number(1287) == "$1287.0000$"
    assert m.number(-0.0, signed=True) == "$0.0000$"
    assert m.number(1e-7, signed=True) == r"$+1.0\cdot 10^{-7}$"
    assert m.number(-1e-10) == r"$-1.0\cdot 10^{-10}$"
    for bad in (False, float("inf"), float("nan")):
        with pytest.raises(ValueError):
            m.number(bad)


def test_rebuild_is_byte_exact(reports, monkeypatch):
    args, _, _ = reports
    monkeypatch.setattr(m, "render", lambda **kwargs: "fixed\n")
    monkeypatch.setattr(m, "ROOT", args["root"].resolve())
    monkeypatch.setattr("sys.argv", ["manuscript", "--check"])
    path = m.ROOT / m.TABLES
    path.parent.mkdir(parents=True)
    path.write_bytes(b"fixed\n")
    m.main()
    path.write_bytes(b"fixed\r\n")
    with pytest.raises(SystemExit) as failed:
        m.main()
    assert failed.value.code != 0
