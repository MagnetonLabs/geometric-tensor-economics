"""Bind the separately published PDF to a snapshot of its TeX and two reports.

This record checks file identity, not whether prose follows from the evidence.
An unsigned manifest and the inputs in the same checkout can change together.
Run the check before rebuilding the PDF, as the build can change PDF metadata.
"""

import argparse
import hashlib
import json
from pathlib import Path

from experiments import manuscript
from experiments import public_check as check

ROOT = Path(__file__).resolve().parents[1]
PAPER = Path("paper/v2")
RECORD = PAPER / "publication.json"


def publication(root=ROOT):
    root = Path(root).resolve()
    comparison = check._read(root, Path("benchmarks/v2"), "comparison")
    marker = root / "SYNTHETIC_ONLY"
    if (
        marker.exists()
        or marker.is_symlink()
        or comparison.get("synthetic") is not False
        or comparison.get("status") != "consistent"
    ):
        raise ValueError("Expected two completed market reports")
    # render recomputes the comparison (including simulation markers in the
    # seals), checks the saved hash, and rejects artificial inputs by default.
    tables = manuscript.render(root=root).encode("utf-8")
    pdf = check._file(root, PAPER / "main.pdf").read_bytes()
    if not pdf.startswith(b"%PDF-") or not pdf.rstrip().endswith(b"%%EOF"):
        raise ValueError("Invalid PDF envelope")
    if pdf == check._file(root, Path("paper/main.pdf")).read_bytes():
        raise ValueError("Expected a distinct paper")
    inputs = [
        Path("benchmarks/v2/comparison.json"),
        PAPER / "main.tex",
        PAPER / "references.bib",
        manuscript.TABLES,
        PAPER / "sections/results.tex",
    ]
    # The V2 LaTeX sources and assets live under paper/v2. The TeX
    # distribution, external inputs and build tools are outside this record.
    generated = {
        PAPER / ("main." + suffix)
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
            "pdf",
        )
    }
    for p in (root / PAPER).rglob("*"):
        if p.is_symlink():
            raise ValueError("Unexpected linked paper input")
        rel = p.relative_to(root)
        if (
            rel != RECORD
            and rel not in generated
            and p.name != ".DS_Store"
            and not p.is_dir()
        ):
            inputs.append(rel)
    digests = {}
    for path in sorted(set(inputs)):
        raw = check._file(root, path).read_bytes()
        if path == manuscript.TABLES and tables != raw:
            raise ValueError("Tables differ from verified market reports")
        digests[path.as_posix()] = hashlib.sha256(raw).hexdigest()
    return {"pdf_sha256": hashlib.sha256(pdf).hexdigest(), "sha256": digests}


def verify(root=ROOT):
    root = Path(root).resolve()
    record = check._read(root, PAPER, "publication")
    if record != publication(root):
        raise ValueError("Paper record differs from the release files")
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help=f"verify {RECORD}")
    args = parser.parse_args()
    try:
        print(
            json.dumps(
                verify() if args.check else publication(), indent=2, sort_keys=True
            )
        )
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
