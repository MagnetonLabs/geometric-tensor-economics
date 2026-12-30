"""Exact, local receipt-time matching of versioned external notices.

Observer names denote actual input paths. A match does not establish that any
market participant received a notice. This module is outside the forecast fit.
"""

import argparse
import hashlib
import json
import re
import time
import uuid
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass

import httpx

from gte_ade.data.events import utc

PAGES = {"status.coinbase.com": "kr0djjh0jyy9", "status.kraken.com": "lfz25gyhcpjf"}
ENDPOINTS = ("summary", "incidents")
PATHS = tuple("local/" + path for path in ENDPOINTS)


def _identifier(value):
    if (
        not isinstance(value, str)
        or not value
        or value.strip() != value
        or not value.isprintable()
    ):
        raise ValueError("Missing or invalid identifier")
    return value


def _ns(value):
    if type(value) is not int or value < 0:
        raise ValueError("Expected an integer timestamp in nanoseconds")
    return value


def _stamp(value):
    if not re.fullmatch(
        r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?(?:Z|[+-]\d\d:\d\d)",
        _identifier(value),
    ):
        raise ValueError("Expected an explicit, dated timestamp with zone")
    return _ns(utc(value).value)


@dataclass(frozen=True, order=True)
class Version:
    source: str
    publisher: str
    canonical_id: str
    revision: str

    def __post_init__(self):
        for item in (self.source, self.publisher, self.canonical_id, self.revision):
            _identifier(item)


@dataclass(frozen=True)
class Receipt:
    version: Version
    content_sha256: str
    observer: str
    clock_id: str
    mono_ns: int
    utc_ns: int
    source_ns: int

    def __post_init__(self):
        if not isinstance(self.version, Version):
            raise ValueError("Missing version identity")
        if not re.fullmatch("[a-f0-9]{64}", _identifier(self.content_sha256)):
            raise ValueError("Expected a lowercase SHA-256 digest")
        _identifier(self.clock_id)
        _identifier(self.observer)
        for stamp in (self.mono_ns, self.utc_ns, self.source_ns):
            _ns(stamp)

    @classmethod
    def from_json(cls, line: str):
        """Reconstruct one normalized observation from the private JSONL export."""
        data = json.loads(line)
        data["version"] = Version(**data["version"])
        return cls(**data)


@dataclass(frozen=True)
class Match:
    version: Version
    status: str
    first_ns: tuple[tuple[str, int], ...]
    missing: tuple[str, ...]
    repeats: int
    available_ns: int | None
    content_sha256: str | None


def match_as_of(
    receipts: Iterable[Receipt],
    *,
    observers: tuple[str, ...],
    clock_id: str,
    cutoff_ns: int,
) -> list[Match]:
    """Retain the first receipt per requested observer on one monotonic clock."""
    _identifier(clock_id)
    _ns(cutoff_ns)
    if not isinstance(observers, tuple) or len(observers) < 2:
        raise ValueError("Need a tuple of at least two observers")
    paths = {_identifier(path) for path in observers}
    if len(paths) != len(observers):
        raise ValueError("Repeated observer")
    groups = defaultdict(list)
    for r in receipts:
        if r.observer not in paths:
            continue
        if r.clock_id != clock_id:
            raise ValueError("Cannot compare monotonic clocks from different sessions")
        if r.mono_ns <= cutoff_ns:
            groups[r.version].append(r)

    result = []
    for version, rows in sorted(groups.items()):
        first = {}
        seen = set()
        for r in rows:
            first[r.observer] = min(first.get(r.observer, r.mono_ns), r.mono_ns)
            seen.add((r.observer, r.content_sha256, r.source_ns))
        missing = tuple(sorted(paths - first.keys()))
        if any(r.source_ns > r.utc_ns for r in rows):
            status = "clock_conflict"
        elif len({(r.content_sha256, r.source_ns) for r in rows}) != 1:
            status = "ambiguous"
        elif missing:
            status = "missing"
        else:
            status = "matched"
        result.append(
            Match(
                version,
                status,
                tuple(sorted(first.items())),
                missing,
                len(rows) - len(seen),
                max(first.values()) if status == "matched" else None,
                rows[0].content_sha256 if status == "matched" else None,
            )
        )
    return result


def _updates(payload, publisher):
    if payload["page"]["id"] != PAGES[publisher]:
        raise ValueError("Wrong status page")
    incidents = payload["incidents"]
    if not isinstance(incidents, list):
        raise ValueError("Missing incident array")
    for incident in incidents:
        if incident["page_id"] != PAGES[publisher]:
            raise ValueError("Wrong incident publisher")
        updates = incident["incident_updates"]
        if not isinstance(updates, list) or not updates:
            raise ValueError("Missing update records")
        for item in updates:
            if item["incident_id"] != incident["id"]:
                raise ValueError("Update references a different incident")
            version = Version("statuspage-v2", publisher, incident["id"], item["id"])
            status = _identifier(item["status"])
            body = item["body"]
            if not isinstance(body, str) or not body.strip():
                raise ValueError("Missing update body")
            canonical = json.dumps(
                [status, body], separators=(",", ":"), ensure_ascii=False
            )
            digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            source_ns = max(
                _stamp(item[k]) for k in ("created_at", "display_at", "updated_at")
            )
            yield version, digest, source_ns


def collect(client: httpx.Client, publisher: str, endpoint: str, *, clock_id: str):
    """Fetch once. Stamp availability after parsing and hashing the whole response."""
    _identifier(clock_id)
    if publisher not in PAGES or endpoint not in ENDPOINTS:
        raise ValueError("Unknown public status feed")
    response = client.get(
        f"https://{publisher}/api/v2/{endpoint}.json", follow_redirects=False
    )
    response.raise_for_status()
    updates = list(_updates(response.json(), publisher))
    wall = time.time_ns()
    now = time.monotonic_ns()
    return [
        Receipt(version, digest, "local/" + endpoint, clock_id, now, wall, source_ns)
        for version, digest, source_ns in updates
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--records",
        action="store_true",
        help="Emit private digest records as JSON lines",
    )
    args = parser.parse_args()
    clock_id = uuid.uuid4().hex
    with httpx.Client(timeout=15) as client:
        for publisher in PAGES:
            rows = [
                r
                for endpoint in ENDPOINTS
                for r in collect(client, publisher, endpoint, clock_id=clock_id)
            ]
            if args.records:
                for r in rows:
                    print(json.dumps(asdict(r), sort_keys=True))
                continue
            matches = match_as_of(
                rows, observers=PATHS, clock_id=clock_id, cutoff_ns=time.monotonic_ns()
            )
            print(
                json.dumps(
                    {
                        "publisher": publisher,
                        "observations": {
                            p: sum(r.observer == p for r in rows) for p in PATHS
                        },
                        "versions": dict(Counter(m.status for m in matches)),
                        "repeats": sum(m.repeats for m in matches),
                    },
                    sort_keys=True,
                )
            )


if __name__ == "__main__":
    main()
