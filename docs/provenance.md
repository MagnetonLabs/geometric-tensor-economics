# Point-in-time provenance for normalized events

The [provenance module](../src/gte_ade/data/provenance.py) records what a particular observer could have used. It accepts the existing [read-only data adapters](feeds.md). It keeps provider, instrument, local observation path, identity, revision, optional upstream references, timestamps and two digests. The private archive excludes event values, raw response bodies, request URLs and request headers. Use brief public labels for observer and identity fields. Never pass credentials or signed URLs as labels.

## A local replay example

This uses the actual SEC adapter against a constructed HTTP response. It performs no network requests. Run it from the repository root after installing the locked environment.

~~~sh
uv run --locked python - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
import httpx

from gte_ade.data import sec_facts
from gte_ade.data.provenance import BodyCapture, Clock, load, resolve, save

fact = dict(end="2024-12-31", filed="2025-02-01", accn="fixture", form="10-K", val=120)
payload = {"facts": {"us-gaap": {"Assets": {"units": {"USD": [fact]}}}}}
transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
clock = Clock()
before = clock.now()
with httpx.Client(transport=transport) as client:
    capture = BodyCapture(client, clock)
    events = sec_facts(capture, 1, "Assets", "USD", user_agent="Fixture demo@example.org")
    rows = list(capture.records(events, observer="local/sec"))
after = clock.now()
with TemporaryDirectory() as tmp:
    path = Path(tmp) / "metadata.jsonl"
    save(path, rows)
    rows = load(path)

assert resolve(rows, before) == []
visible = resolve(rows, after)
assert len(visible) == 1 and visible[0].status == "unique"
release = visible[0].first.bind(events[0])
assert release.available_at.value >= rows[0].ready.utc_ns
print(visible[0].status, release.source, release.fields["value"])
PY
~~~

Use one Clock per continuous recording. Take the decision stamp when making a decision. For historical replay, save that stamp alongside the decision and reconstruct it as a Stamp using the original session and readings. A new clock represents a new session. Comparisons across monotonic sessions raise an error.

## Release and receipt boundaries

* The adapter supplies observation and modeled availability times. Date-only conventions and their limits remain as specified in [the feed guide](feeds.md).
* BodyCapture timestamps a buffered HTTP response before parsing. Its SHA-256 covers the bytes in HTTPX response.content, after any HTTP-level decoding. Rows from one body share that digest. The helper accepts exactly one response and trusts the caller to pass only the corresponding adapter rows. It rejects a second request before sending it. For paginated feeds instrument each page at the parse boundary, or use the normalized-only path below. Never attribute a whole history to the first response.
* A ready stamp measures arrival of the normalized row at the consumer. When only an SDK result or an already parsed stream is available, call clock.receive() without a body when the result arrives and pass that Body to record with ready=clock.now() after normalization. The body digest will remain unknown. When the original bytes are accessible, pass them immediately to clock.receive(body_bytes). Neither path recovers a historical receipt time from an economic date.
* With clock bounds, use the later of modeled availability, receipt UTC plus its bound and ready UTC plus its bound. The decision's UTC minus its own bound must reach that floor. Ready time on the same monotonic clock must also be no later than the decision. The code rejects a wall-clock regression between receipt and normalization. Start a new session after a clock discontinuity.
* Clock uncertainty defaults to unknown. Ordinary local replay uses unadjusted readings for unknown bounds. For a stricter check, supply measured upper bounds in integer nanoseconds for each reading, then call resolve with bounded_only=True. This requires a bounded cutoff and marks unbounded observations ineligible. Bounds apply to local readings. They cannot correct faulty provider timestamps or prove market-wide simultaneity.

The normalized digest covers the exact instrument label, observation time in UTC nanoseconds and JSON fields. The adapter path and transport delays do not affect this digest. A strict rejoin via bind also checks source and modeled availability. A changed value requires its own observation. The digest test protects against unnoticed changes after parsing. It cannot verify whether the provider was accurate.

## Identity and dependence

The source field names the adapter or distributor. An Identity names the most specific documented origin available for the record. A missing original publisher stays unknown. The automatic keys follow the information preserved in the [market](../src/gte_ade/data/markets.py) and [release](../src/gte_ade/data/releases.py) adapters.

| Adapter | Observation key | Version or restriction |
|---|---|---|
| SEC company facts | Issuer, concept, unit, duration when provided and period end | Accession. Two conflicting facts under the same key are withheld. |
| FRED | Series and economic date | Vintage date, including explicit missing-value releases. The original reporting institution may be unknown. |
| Coinbase matches | Product and trade ID | No revision supplied. |
| GDELT | GDELT event ID | Identifies an extraction. Two extractions can share a story. |
| Massive | Instrument, exchange and trade ID | Only a distributor key. Reused IDs with changed fields produce conflicts even if they might represent different trades. |
| Interactive Brokers and Databento | Unidentified by default | A bar label or an instrument sequence alone does not establish a unique originating print in this adapter. Keep the separately authorized source data for any stronger identification. |

For a verified duplicate on another distribution path, supply the **same** original Identity to both calls to record. Only do this where the provider documents a common identifier and the two normalized schemas match. For a genuinely derived event, give it its own key and pass a tuple of known upstream Identity values as parents. A shared parent can indicate related evidence even where two derived records differ. Parent references are declarations, without automatic issuer verification, graph traversal or assumptions of independence.

Resolve the visible rows first. A later conflict cannot change the result of replaying an earlier cutoff. A padded or non-printable provider identifier leaves that record unidentified. Other records remain available. The bounded clock policy tests conflicts and ambiguous revisions across all visible copies before checking bounds. It withholds a whole version if even one visible copy lacks a required bound.

| Status | Interpretation and use |
|---|---|
| unique | One visible record under this key. |
| repeat | One normalized value repeated under the same version key. Keep every path and use the earliest available copy at most once. |
| conflict | Distinct normalized values under one version key. Withhold all pending reconciliation. |
| ambiguous_revision | A versioned and unversioned key coexist. Withhold both. |
| unidentified | No stable key. Retain individually for quality accounting and withhold from the resolved sample. |
| unbounded | A requested local clock bound is absent. Withhold from the bounded sample. |

Only unique and repeat expose a representative via first. Visible revisions remain separate so that a study can select a specific vintage without rewriting the past. Do not average vintages, treat them as independent reports or automatically select the most recently downloaded revision. Cost in cost_usd_micros is an optional per-record acquisition cost in millionths of a US dollar. Null means unmeasured. Zero requires evidence. Allocate a shared invoice once across the relevant observations before summing, including redundant paths. This is separate from trading fees.

Save stages an owner-only file beside the destination and links it into place only after writing and closing it. This requires filesystem support for hard links. Existing destinations remain intact and an interrupted input iterator leaves the destination free for retry. Load verifies the row count and digest trailer before returning records. Invalid record structures raise ValueError. The checksum detects accidental edits and truncation. It does not authenticate the writer. Retain the actual normalized inputs separately under the provider's terms. The snapshot functions hold the metadata batch in memory. Use bounded batches and retain all overlapping identities for cross-batch resolution. This adapter layer is separate from the [BTC/USD WebSocket replay](v2-replay.md) and [versioned notice study](v2-news.md).

~~~sh
uv run --locked pytest -q tests/test_provenance.py tests/test_data_feeds.py
~~~
