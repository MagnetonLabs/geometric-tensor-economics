"""Provenance of normalized data.Event observations. Never persists event bodies."""

import hashlib
import json
import os
import re
import time
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pandas as pd

from .events import Event


def _text(s):
    if not isinstance(s, str) or not s.strip() or s != s.strip() or not s.isprintable():
        raise ValueError("Expected a nonempty identifier")
    return s


def _integer(n, *, signed=False):
    if type(n) is not int or (not signed and n < 0):
        raise ValueError("Expected integer clock readings or cost")


def _canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))


def _digest(data: bytes):
    if type(data) is not bytes:
        raise ValueError("Pass the original bytes, not a re-encoded object")
    return hashlib.sha256(data).hexdigest()


def _check_hash(x):
    if not re.fullmatch("[0-9a-f]{64}", _text(x)):
        raise ValueError("Invalid content digest")


def normalized_digest(event: Event) -> str:
    """Exact comparison after parsing. Transport path and release lag are metadata."""
    if not isinstance(event, Event) or not isinstance(event.fields, dict):
        raise ValueError("Expected a normalized Event")

    # Reject non-JSON values rather than silently collapsing e.g. numeric
    # field keys into the same string as an existing provider label.
    def check(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if type(key) is not str:
                    raise ValueError("A field name must be a string")
                check(item)
        elif isinstance(value, list):
            for item in value:
                check(item)
        elif value is not None and type(value) not in (bool, int, float, str):
            raise ValueError("Expected JSON fields")

    check(event.fields)
    return _digest(
        _canonical([event.asset, event.observed_at.value, event.fields]).encode()
    )


@dataclass(frozen=True)
class Stamp:
    session: str
    mono_ns: int
    utc_ns: int
    error_ns: int | None = None

    def __post_init__(self):
        _text(self.session)
        _integer(self.mono_ns)
        _integer(self.utc_ns)
        if self.error_ns is not None:
            _integer(self.error_ns)

    @property
    def latest_ns(self):
        return self.utc_ns + (self.error_ns or 0)


@dataclass(frozen=True)
class Body:
    received: Stamp
    sha256: str | None

    def __post_init__(self):
        if not isinstance(self.received, Stamp):
            raise ValueError("Missing receipt time")
        if self.sha256 is not None:
            _check_hash(self.sha256)


class Clock:
    """Instantiate once per continuous local observer run."""

    def __init__(self):
        self.session = uuid4().hex

    def now(self, *, error_ns=None) -> Stamp:
        return Stamp(self.session, time.monotonic_ns(), time.time_ns(), error_ns)

    def receive(self, body: bytes | None = None, *, error_ns=None) -> Body:
        # Sample before hashing. Pass None if only an adapter result is visible.
        stamp = self.now(error_ns=error_ns)
        return Body(stamp, None if body is None else _digest(body))


@dataclass(frozen=True)
class Identity:
    """Canonical publisher/dataset namespace, observation ID and optional revision."""

    origin: str
    native_id: str
    revision: str | None = None

    def __post_init__(self):
        _text(self.origin)
        _text(self.native_id)
        if self.revision is not None:
            _text(self.revision)


def _id(value):
    if type(value) is int and value >= 0:
        return str(value)
    try:
        return _text(value)
    except ValueError:
        # An unusable provider ID must not discard the rest of the batch.
        return None


def identify(event: Event) -> Identity | None:
    """Resolve only identities supported by the normalized adapter fields."""
    f = event.fields
    key = [event.asset, event.observed_at.value]
    if event.source == "sec" and (accession := _id(f.get("accession"))):
        return Identity("sec/companyfacts", _canonical(key), accession)
    if event.source == "fred" and (vintage := _id(f.get("vintage"))):
        return Identity("fred/observations", _canonical(key), vintage)
    if event.source == "coinbase" and (tid := _id(f.get("trade_id"))):
        return Identity("coinbase/matches", _canonical([event.asset, tid]))
    if event.source == "gdelt" and (gid := _id(f.get("id"))):
        # This ID refers to a GDELT extraction, not the underlying news story.
        return Identity("gdelt/events", gid)
    if event.source == "massive" and (tid := _id(f.get("id"))):
        if exchange := _id(f.get("exchange")):
            # A distributor-scoped key. Do not infer a native SIP event ID.
            return Identity("massive/trades", _canonical([event.asset, exchange, tid]))
    # An IB bar has no native key here. Sequence alone may span many records.
    return None


@dataclass(frozen=True)
class Record:
    source: str
    asset: str
    observer: str
    identity: Identity | None
    parents: tuple[Identity, ...]
    observed_ns: int
    modeled_ns: int
    body: Body
    ready: Stamp
    normalized_sha256: str
    cost_usd_micros: int | None = None

    def __post_init__(self):
        for value in (self.source, self.asset, self.observer):
            _text(value)
        if self.identity is not None and not isinstance(self.identity, Identity):
            raise ValueError("Invalid identity")
        if not isinstance(self.parents, tuple) or any(
            not isinstance(p, Identity) for p in self.parents
        ):
            raise ValueError("Invalid parent references")
        if len(set(self.parents)) != len(self.parents) or self.identity in self.parents:
            raise ValueError("Repeated or self-referential parent")
        _check_hash(self.normalized_sha256)
        if self.cost_usd_micros is not None:
            _integer(self.cost_usd_micros)
        _integer(self.observed_ns, signed=True)
        _integer(self.modeled_ns, signed=True)
        if self.observed_ns > self.modeled_ns:
            raise ValueError("Invalid modeled availability")
        if not isinstance(self.body, Body) or not isinstance(self.ready, Stamp):
            raise ValueError("Missing receipt or normalization time")
        stamp = self.body.received
        if stamp.session != self.ready.session or stamp.mono_ns > self.ready.mono_ns:
            raise ValueError("Processing must follow receipt in the same session")
        if self.ready.utc_ns < stamp.utc_ns:
            raise ValueError("Local clock moved backwards during normalization")

    @property
    def available_ns(self):
        return max(self.modeled_ns, self.ready.latest_ns, self.body.received.latest_ns)

    @property
    def bounded(self):
        return (
            self.ready.error_ns is not None and self.body.received.error_ns is not None
        )

    def bind(self, event: Event) -> Event:
        """Join a separately retained observation to this record, applying its floor."""
        if (
            self.source != event.source
            or self.asset != event.asset
            or self.observed_ns != event.observed_at.value
            or self.modeled_ns != event.available_at.value
            or self.normalized_sha256 != normalized_digest(event)
        ):
            raise ValueError("Observation differs from receipt")
        return Event(
            self.source,
            self.asset,
            event.observed_at,
            pd.Timestamp(self.available_ns, unit="ns", tz="UTC"),
            json.loads(_canonical(event.fields)),
        )


def record(
    event: Event,
    *,
    observer: str,
    body: Body,
    ready: Stamp,
    identity: Identity | None = None,
    parents: tuple[Identity, ...] = (),
    cost_usd_micros: int | None = None,
) -> Record:
    """Stamp a normalized observation. Override identity only with documented lineage."""
    return Record(
        event.source,
        event.asset,
        observer,
        identity if identity is not None else identify(event),
        parents,
        event.observed_at.value,
        event.available_at.value,
        body,
        ready,
        normalized_digest(event),
        cost_usd_micros,
    )


@dataclass(frozen=True)
class Resolution:
    status: str
    records: tuple[Record, ...]

    @property
    def first(self) -> Record | None:
        if self.status in ("unique", "repeat"):
            return self.records[0]
        return None


def resolve(
    rows: Iterable[Record], cutoff: Stamp, *, bounded_only: bool = False
) -> list[Resolution]:
    """Resolve visible versions at a local instant, never using future conflicts."""
    if not isinstance(cutoff, Stamp) or type(bounded_only) is not bool:
        raise ValueError("Invalid cutoff or policy")
    if bounded_only and cutoff.error_ns is None:
        raise ValueError("A clock bound is required for the decision")
    boundary = cutoff.utc_ns - (cutoff.error_ns or 0)
    groups = defaultdict(list)
    versions = defaultdict(set)
    decisions = []
    for r in rows:
        if not isinstance(r, Record) or r.ready.session != cutoff.session:
            raise ValueError("Use one local clock session")
        if r.ready.mono_ns > cutoff.mono_ns or r.available_ns > boundary:
            continue
        if r.identity is None:
            status = "unbounded" if bounded_only and not r.bounded else "unidentified"
            decisions.append(Resolution(status, (r,)))
        else:
            # Unknown clock error cannot erase an already visible conflict.
            groups[r.identity].append(r)
            versions[r.identity.origin, r.identity.native_id].add(r.identity.revision)

    def key(r):
        return (r.available_ns, r.ready.mono_ns, r.body.received.mono_ns)

    for identity, records in groups.items():
        records.sort(key=key)
        revisions = versions[identity.origin, identity.native_id]
        if None in revisions and len(revisions) > 1:
            status = "ambiguous_revision"
        elif len({r.normalized_sha256 for r in records}) > 1:
            status = "conflict"
        elif bounded_only and any(not r.bounded for r in records):
            status = "unbounded"
        elif len(records) > 1:
            status = "repeat"
        else:
            status = "unique"
        decisions.append(Resolution(status, tuple(records)))
    return sorted(decisions, key=lambda item: key(item.records[0]))


def save(path: Path | str, rows: Iterable[Record]) -> None:
    """Create a private JSONL archive with a count and digest trailer. Never replace."""
    target = Path(path).absolute()
    if os.path.lexists(target):
        raise FileExistsError(target)
    # Write and close before linking. A racing writer fails at link time.
    with TemporaryDirectory(dir=target.parent) as directory:
        staged = Path(directory) / "metadata.jsonl"
        _write(staged, rows)
        os.link(staged, target)


def _write(path: Path, rows: Iterable[Record]) -> None:
    digest = hashlib.sha256()
    n = 0
    with open(
        path, "xb", opener=lambda name, flags: os.open(name, flags, 0o600)
    ) as out:
        for r in rows:
            if not isinstance(r, Record):
                raise ValueError("Expected normalized metadata records")
            line = (_canonical(asdict(r)) + "\n").encode()
            digest.update(line)
            out.write(line)
            n += 1
        out.write(
            (
                _canonical(dict(version=1, count=n, sha256=digest.hexdigest())) + "\n"
            ).encode()
        )


def load(path: Path | str) -> list[Record]:
    """Reject malformed records, missing trailers and accidental edits before use."""
    result = []
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        line = stream.readline()
        for next_line in stream:
            try:
                r = json.loads(line)
                r["body"]["received"] = Stamp(**r["body"]["received"])
                r["body"] = Body(**r["body"])
                r["ready"] = Stamp(**r["ready"])
                if r["identity"] is not None:
                    r["identity"] = Identity(**r["identity"])
                r["parents"] = tuple(Identity(**p) for p in r["parents"])
                restored = Record(**r)
            except (TypeError, KeyError, AttributeError, RecursionError) as error:
                raise ValueError("Malformed provenance record") from error
            if line != (_canonical(asdict(restored)) + "\n").encode():
                raise ValueError("Noncanonical record")
            result.append(restored)
            digest.update(line)
            line = next_line
        footer = dict(version=1, count=len(result), sha256=digest.hexdigest())
        if line != (_canonical(footer) + "\n").encode():
            raise ValueError("Incomplete or changed provenance archive")
    return result


class BodyCapture:
    """Tap a single buffered response for an existing adapter such as sec_facts."""

    def __init__(self, client, clock: Clock):
        self._client = client
        self.clock = clock
        self.body = None

    def get(self, *args, **kwargs):
        if self.body is not None:
            raise ValueError("Use a separate capture for each response")
        response = self._client.get(*args, **kwargs)
        self.body = self.clock.receive(response.content)
        return response

    def records(self, events: Iterable[Event], *, observer: str) -> Iterator[Record]:
        """Records become available only as the normalized events reach this consumer."""
        for event in events:
            if self.body is None:
                raise ValueError("No response captured")
            yield record(
                event, observer=observer, body=self.body, ready=self.clock.now()
            )
