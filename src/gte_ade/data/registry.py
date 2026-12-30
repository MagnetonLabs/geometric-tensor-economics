"""Read-only inventory of information paths, including uncollected candidates.

This module never opens data recordings, calls an adapter, or contacts a
provider. A passing check validates the inventory, not feed correctness.
"""

import argparse
import ast
import json
import re
from collections import Counter
from datetime import datetime
from math import isfinite
from pathlib import Path
from urllib.parse import urlsplit

_ROOT = Path(__file__).resolve().parents[3]
DEFAULT = _ROOT / "config/information-sources.json"
STATUS = ("archived", "observed", "tested", "proposed")
FIELDS = set(
    "id venue kind instrument origin lineage status adapter channel access "
    "availability identity coverage checks limitations cost_usd cost_basis "
    "restrictions reference evidence".split()
)
_SLUG = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*")


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return obj


def _validate(row):
    if not isinstance(row, dict) or set(row) != FIELDS:
        raise ValueError("Unexpected or missing source fields")
    proposed = row["status"] == "proposed"
    for field in FIELDS - {"cost_usd", "adapter", "evidence"}:
        value = row[field]
        if (
            not isinstance(value, str)
            or not value.isprintable()
            or not value
            or value.strip() != value
        ):
            raise ValueError(f"Missing or invalid {field}")
    for key in ("id", "venue", "kind", "lineage"):
        if not _SLUG.fullmatch(row[key]):
            raise ValueError(f"Invalid {key}")
    if row["status"] not in STATUS or row["origin"] not in (
        "primary",
        "distributor",
        "derived",
    ):
        raise ValueError("Invalid evidence status or origin")
    if row["access"] not in (
        "public",
        "identified",
        "key",
        "entitlement",
        "paper_gateway",
        "unverified",
    ):
        raise ValueError("Invalid access class")
    rate = row["cost_usd"]
    if rate is None:
        if row["cost_basis"] != "unknown":
            raise ValueError("Missing cost must be unknown")
    elif (
        type(rate) not in (int, float)
        or not 0 <= rate
        or (type(rate) is float and not isfinite(rate))
        or row["cost_basis"] == "unknown"
    ):
        raise ValueError("Invalid acquisition cost or missing cost basis")
    link = urlsplit(row["reference"])
    if (
        link.scheme != "https"
        or not link.hostname
        or link.netloc.lower() != link.hostname
        or link.query
        or link.fragment
        or "\\" in row["reference"]
        or " " in row["reference"]
    ):
        raise ValueError(
            "Expected a public HTTPS reference without credentials or parameters"
        )
    if proposed:
        if (
            row["adapter"] is not None
            or row["evidence"] is not None
            or row["access"] != "unverified"
        ):
            raise ValueError("A proposed source cannot claim implementation or access")
    else:
        if (
            row["access"] == "unverified"
            or not isinstance(row["adapter"], str)
            or not re.fullmatch(
                r"(?:[a-z_][a-z0-9_]*/)*[a-z_][a-z0-9_]*\.py:[A-Za-z_][A-Za-z0-9_]*",
                row["adapter"],
            )
        ):
            raise ValueError("Missing or invalid adapter")
        if not isinstance(row["evidence"], str) or not re.fullmatch(
            r"(?:(?:tests|docs|benchmarks)/[a-zA-Z0-9_/-]+\.(?:py|md|json)|data/pilot/manifest\.json)",
            row["evidence"],
        ):
            raise ValueError("Missing or invalid evidence path")


def load_registry(path=DEFAULT):
    """Load UTF-8 JSON and return the validated feed records by unique ID."""
    data = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=_unique)
    return validate_registry(data)


def validate_registry(data):
    """Validate an already parsed registry, preserving one snapshot for display."""
    if (
        not isinstance(data, dict)
        or set(data) != {"version", "as_of_utc", "sources"}
        or type(data["version"]) is not int
        or data["version"] != 1
    ):
        raise ValueError("Unsupported registry schema")
    stamp = data["as_of_utc"]
    if not isinstance(stamp, str) or not re.fullmatch(
        r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", stamp
    ):
        raise ValueError("Expected UTC registry audit timestamp")
    datetime.fromisoformat(stamp)
    if not isinstance(data["sources"], list) or not data["sources"]:
        raise ValueError("Expected nonempty source list")
    result = {}
    for row in data["sources"]:
        _validate(row)
        if row["id"] in result:
            raise ValueError(f"Duplicate feed ID {row['id']}")
        result[row["id"]] = row
    return result


def discover(
    records, *, venue=None, kind=None, status=None, lineage=None, instrument=None
):
    """Exact match on every supplied field. Results include proposed paths by default."""
    filters = dict(
        venue=venue, kind=kind, status=status, lineage=lineage, instrument=instrument
    )
    return {
        key: row
        for key, row in records.items()
        if all(value is None or row[name] == value for name, value in filters.items())
    }


def check_evidence(records, root=_ROOT):
    """Validate local references statically from a source checkout, with no adapter calls."""
    root = Path(root).resolve()
    definitions = {}
    for row in records.values():
        # Callers may supply records directly. Reject unsafe names before
        # resolving any filesystem entry or reading an adapter's source.
        _validate(row)
        if row["status"] == "proposed":
            continue
        source, entry = row["adapter"].split(":")
        base = (
            root
            if source.startswith(("experiments/", "src/gte_ade/"))
            else root / "src/gte_ade"
        )
        py = base / source
        for path in (py, root / row["evidence"]):
            if path.resolve() != path or not path.is_file():
                raise ValueError(f"Missing or indirect local file for {row['id']}")
        if py not in definitions:
            definitions[py] = {
                node.name
                for node in ast.parse(py.read_text(encoding="utf-8")).body
                if isinstance(
                    node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
                )
            }
        if entry not in definitions[py]:
            raise ValueError(f"Unknown adapter entry {row['adapter']}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=DEFAULT)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Also verify local evidence and adapter paths in this checkout.",
    )
    parser.add_argument("--json", action="store_true")
    for key in ("venue", "kind", "status", "lineage", "instrument"):
        parser.add_argument("--" + key, choices=STATUS if key == "status" else None)
    args = parser.parse_args(argv)
    try:
        records = load_registry(args.registry)
        if args.check:
            check_evidence(records)
    except (ValueError, OSError, SyntaxError) as exc:
        parser.error(str(exc))
    result = discover(
        records,
        venue=args.venue,
        kind=args.kind,
        status=args.status,
        lineage=args.lineage,
        instrument=args.instrument,
    )
    if args.json:
        print(json.dumps(result, indent=2, allow_nan=False))
    else:
        counts = Counter(row["status"] for row in result.values())
        print(len(result), "paths.", "  ".join(f"{counts[s]} {s}" for s in STATUS))
        for row in result.values():
            print(row["id"], row["status"], row["instrument"], row["lineage"], sep="\t")


if __name__ == "__main__":
    main()
