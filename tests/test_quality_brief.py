"""The public diagnostic can be checked without a recorder or model libraries."""

import json
import shutil

import pytest

from experiments import quality_brief as q

FILES = {
    q.PATHS: ["report", "deadlines"],
    q.DEV: [
        "seal",
        "development",
        "development-measurement",
        "development-clock",
        "development-bounds",
    ],
}


@pytest.fixture
def root(tmp_path):
    # Only the listed aggregate documents. Never copy recording folders.
    for directory, stems in FILES.items():
        (tmp_path / directory).mkdir(parents=True)
        for stem in stems:
            path = directory / (stem + ".json")
            shutil.copyfile(q.check.ROOT / path, tmp_path / path)
    return tmp_path


def test_website_binds_the_same_seal_and_omits_absent_data(root, monkeypatch):
    from website.scripts import information as site

    monkeypatch.setattr(site, "ROOT", root)
    assert site.read_quality({}, False) is None
    first = q.check._read(root, q.DEV, "seal")
    assert site.read_quality({"first": first}, True) is None
    assert site.read_quality({"first": first}, False) == q.brief(root)
    with pytest.raises(ValueError, match="seal changed"):
        site.read_quality({"first": first | {"seconds": -1}}, False)
    f = root / q.PATHS / "deadlines.json"
    f.write_text("{}")
    with pytest.raises(ValueError):
        site.read_quality({"first": first}, False)
    f.unlink()
    assert site.read_quality({"first": first}, False) is None


def test_consistent_physical_partitions(root):
    result = q.brief(root)
    for row in result["selection"].values():
        original, extra, pooled = (row[k] for k in q.CLOCK_NAMES)
        assert original["n"] + extra["n"] == pooled["n"]
        for key in ("mean_abs_bp", "depth_gain_bp2"):
            if pooled["n"] == 0:
                assert pooled[key] is None
                continue
            expected = (
                sum(r[key] * r["n"] for r in (original, extra) if r["n"]) / pooled["n"]
            )
            assert pooled[key] == pytest.approx(expected)
    data = result["delivery"]
    assert data["different_s"] <= data["comparable_s"]
    assert set(data["cohorts"]) == {"matched", "seen", "earlier"}


@pytest.mark.parametrize(
    ("path", "field"),
    [
        ("development-bounds", "horizons.5.partial"),
        ("development-bounds", "horizons.5.missing.kraken"),
        (
            "development-bounds",
            "horizons.30.gain_bp2.data_simple.observed_endpoints.upper",
        ),
        ("development-bounds", "horizons.1.gain_bp2.geometry.common.lower"),
        ("development-bounds", "horizons.1.gain_bp2.tensor.recovered.n"),
        ("development-bounds", "horizons.5.gain_bp2.interaction.all_in_range.upper"),
        (
            "development-bounds",
            "horizons.5.gain_bp2.liquidity.width_by_missing_venue.coinbase",
        ),
        (
            "development-bounds",
            "horizons.5.gain_bp2.liquidity.width_by_missing_venue.kraken",
        ),
        ("development-clock", "coinbase.5.interrupted_peers_only.n"),
        ("development-clock", "coinbase.1.interrupted_peers_only.down"),
        ("development-clock", "coinbase.30.coinbase_observable.mse_bp2.A"),
        ("development-clock", "coinbase.30.interrupted_peers_only.mean_abs_bp"),
        ("development-clock", "coinbase.1.common.mse_bp2.A"),
        ("development-measurement", "validation.horizons.5.inputs"),
        ("development", "pooled.coinbase.5.n"),
        ("seal", "seconds"),
        ("deadlines", "elapsed_ns.different_price"),
        ("deadlines", "by_first_seen_ms.1000.censored"),
        ("deadlines", "from_first_receipt_ms.0.websocket_only"),
        ("deadlines", "before_last_page_ms.1000.eligible"),
        ("deadlines", "time_weighted_gap_bp_of_rest.observable_ns"),
        ("report", "overlap.both"),
    ],
)
def test_altered_aggregates_rejected(root, path, field):
    directory = q.PATHS if path in FILES[q.PATHS] else q.DEV
    file = root / directory / (path + ".json")
    data = json.loads(file.read_text())
    part = data
    *parents, k = field.split(".")
    for name in parents:
        part = part[name]
    part[k] += 1
    file.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        q.brief(root)


def test_median_pair_definitions_and_partial_rows(root):
    from experiments import median_bounds as b

    pairs = q.median_summary.CONTRASTS
    assert pairs == json.loads(json.dumps(b.PAIRS))
    report = q.brief(root)
    for item in report["endpoints"].values():
        assert item["n"] == item["observed"] + item["partial"]
        assert len(item["comparisons"]) == len(pairs)
    path = root / q.DEV / "development-bounds.json"
    data = json.loads(path.read_text())
    data["loss_differences"]["interaction"][1].reverse()
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="interaction"):
        q.brief(root)


def test_wrong_archive_and_a_link_are_not_valid(root):
    path = root / q.PATHS / "deadlines.json"
    data = json.loads(path.read_text())
    data["archive_sha256"] = "e" * 64
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="archive"):
        q.brief(root)
    other = path.with_suffix(".original")
    path.rename(other)
    path.symlink_to(other)
    with pytest.raises(ValueError, match="linked"):
        q.brief(root)


def test_deliberately_exclude_other_designs(root):
    (root / "SYNTHETIC_ONLY").touch()
    with pytest.raises(ValueError, match="Synthetic"):
        q.brief(root)


def test_missing_is_never_treated_as_perfect_prediction():
    def blank(n):
        return dict(
            n=n,
            down=0,
            flat=n,
            up=0,
            mean_abs_bp=0.0 if n else None,
            mse_bp2=dict.fromkeys(q.check.MODELS, 0.0 if n else None),
        )

    item = dict(
        scheduled=12,
        eligible=10,
        past_end=2,
        interrupted_coinbase=0,
        common=blank(8),
        interrupted_peers_only=blank(0),
        coinbase_observable=blank(8),
    )
    base = dict(scheduled=12, predicted=10, **blank(8))
    ref = dict(
        inputs=10,
        matched=8,
        beyond_end=2,
        coinbase_path_intact_but_excluded=0,
        interrupted=0,
    )
    assert (
        q._partition(item, base, ref)["interrupted_peers_only"]["depth_gain_bp2"]
        is None
    )
    item["interrupted_peers_only"]["mse_bp2"]["A"] = 0.0
    with pytest.raises(ValueError, match="Empty group"):
        q._partition(item, base, ref)
