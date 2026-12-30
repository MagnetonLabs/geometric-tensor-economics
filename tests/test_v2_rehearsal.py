import pytest

from experiments.v2_rehearsal import write_tape
from experiments.v2_study import digest, observe


def test_offline_deterministic_tape_breaks_and_restarts(tmp_path):
    p, q = tmp_path / "a.gz", tmp_path / "b.gz"
    for path in (p, q):
        write_tape(path, 700, 7510)
    assert digest(p) == digest(q)
    with pytest.raises(FileExistsError):
        write_tape(p, 20, 7510)
    x, report = observe(p, 700)
    assert report["scheduled_seconds"] == len(x) == 700
    assert x.clocks.status.iloc[677] == "integrity_gap"
    assert x.base.iloc[677:683].isna().all(axis=None)
    assert x.base.iloc[683].notna().all()
    assert x.clocks.status.iloc[431] != "ok"
    assert x.base.iloc[431:437].isna().all(axis=None)
    assert report["coverage"]["six_mark_seconds"] == 682
