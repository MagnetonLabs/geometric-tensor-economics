"""File binding for the separate working paper. All test PDFs are stubs."""

import json

import pytest

from experiments import paper_release as release


@pytest.fixture
def publication(tmp_path, monkeypatch):
    def render(*, root):
        assert root == tmp_path.resolve()
        return "checked"

    monkeypatch.setattr(release.manuscript, "render", render)
    for path in [
        "paper/main.pdf",
        "paper/v2/main.pdf",
        "paper/v2/references.bib",
        "paper/v2/main.tex",
        "paper/v2/sections/tables.tex",
        "paper/v2/sections/results.tex",
        "paper/v2/sections/value.tex",
        "benchmarks/v2/comparison.json",
    ]:
        file = tmp_path / path
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_bytes(
            b"%PDF-1.7\noriginal\n%%EOF\n" if path.endswith(".pdf") else b"checked"
        )
    (tmp_path / "paper/v2/main.pdf").write_bytes(b"%PDF-1.7\nrevision\n%%EOF\n")
    (tmp_path / "benchmarks/v2/comparison.json").write_text(
        json.dumps(dict(status="consistent", synthetic=False))
    )
    record = release.publication(tmp_path)
    (tmp_path / release.RECORD).write_text(json.dumps(record))
    return tmp_path


def test_verify(publication):
    result = release.verify(publication)
    assert len(result["pdf_sha256"]) == 64
    assert len(result["sha256"]) == 6
    assert "paper/v2/sections/tables.tex" in result["sha256"]


@pytest.mark.parametrize(
    "name",
    [
        "paper/v2/main.pdf",
        "paper/v2/main.tex",
        "paper/v2/references.bib",
        "paper/v2/sections/tables.tex",
        "paper/v2/sections/results.tex",
        "paper/v2/sections/value.tex",
        "benchmarks/v2/comparison.json",
        "paper/v2/sections/extra.tex",
        "paper/v2/preamble.tex",
        "paper/v2/.latexmkrc",
        "paper/v2/sections/listing.txt",
        "paper/v2/sections/subdir/plot.tikz",
        "paper/v2/figures/curve.pdf",
        "paper/v2/default.sty",
    ],
)
def test_detect_changes(publication, name):
    file = publication / name
    file.parent.mkdir(exist_ok=True, parents=True)
    if file.suffix == ".json":
        file.write_text(json.dumps(dict(status="consistent", synthetic=False, extra=1)))
    elif file.suffix == ".pdf":
        file.write_bytes(b"%PDF-1.7\nother\n%%EOF\n")
    else:
        file.write_bytes(b"changed")
    with pytest.raises(ValueError, match="differ"):
        release.verify(publication)


def test_pdf_envelope(publication):
    (publication / "paper/v2/main.pdf").write_bytes(b"%PDF-truncated")
    with pytest.raises(ValueError, match="envelope"):
        release.publication(publication)


def test_reject_silent_substitution(publication):
    handle = publication / "paper/v2/main.pdf"
    handle.write_bytes((publication / "paper/main.pdf").read_bytes())
    with pytest.raises(ValueError, match="distinct"):
        release.publication(publication)
    handle.unlink()
    handle.symlink_to(publication / "paper/main.pdf")
    with pytest.raises(ValueError, match="linked"):
        release.publication(publication)


def test_local_asset_link(publication):
    link = publication / "paper/v2/sections/other.png"
    link.symlink_to(publication / "paper/main.pdf")
    with pytest.raises(ValueError, match="Unexpected linked"):
        release.publication(publication)


def test_standard_build_outputs_ignored(publication):
    for suffix in (
        "aux",
        "log",
        "fls",
        "fdb_latexmk",
        "bbl",
        "blg",
        "out",
        "toc",
        "synctex.gz",
    ):
        (publication / "paper/v2" / ("main." + suffix)).write_text("built")
    release.verify(publication)


def test_bad_record(publication):
    path = publication / release.RECORD
    path.write_text('{"a":0,"a":1}')
    with pytest.raises(ValueError, match="duplicate"):
        release.verify(publication)
    path.unlink()
    with pytest.raises(ValueError, match="missing"):
        release.verify(publication)


@pytest.mark.parametrize("marker", ["file", "synthetic", "pending", "absent"])
def test_rehearsal_cannot_publish(publication, marker):
    item = dict(status="consistent", synthetic=False)
    if marker == "file":
        (publication / "SYNTHETIC_ONLY").touch()
    elif marker == "synthetic":
        item["synthetic"] = True
    elif marker == "absent":
        del item["synthetic"]
    else:
        item["status"] = "pending"
    (publication / "benchmarks/v2/comparison.json").write_text(json.dumps(item))
    with pytest.raises(ValueError, match="completed market reports"):
        release.publication(publication)


def test_do_not_issue_on_failure(publication, monkeypatch):
    def fail(*, root):
        raise ValueError("comparison failed")

    monkeypatch.setattr(release.manuscript, "render", fail)
    with pytest.raises(ValueError, match="comparison failed"):
        release.publication(publication)
