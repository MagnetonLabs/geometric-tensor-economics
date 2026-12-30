# Matching announcements at receipt time

A price change does not identify a news story. This module asks a narrower question. **By a decision time, which specified observers had recorded the same version of an external notice?** It runs separately from the [V2 forecast comparison](../experiments/v2-protocol.md). No news feature enters the main test.

## A public feed check

The [Coinbase status API](https://status.coinbase.com/api) and [Kraken status API](https://status.kraken.com/api) each provide a summary with unresolved incidents and a separate recent incident list. Each incident can have multiple updates. The collector makes one request per endpoint and uses the local paths `local/summary` and `local/incidents` as observers. The two paths share a publisher and a host clock. They provide a check on identity and timing, with no independent evidence about dissemination to exchange participants.

~~~sh
uv run --locked python -m gte_ade.v2.news
uv run --locked python -m pytest -q tests/test_v2_news.py
~~~

On December 30, 2026 from 05:29:05 to 05:29:07 UTC, the four requests yielded these counts of update versions. Only aggregate results are retained here. The feeds change over time.

| Publisher | Summary observations | Incident list observations | Matched versions | Versions on one path only | Ambiguous or conflicting | Repeats |
|---|---:|---:|---:|---:|---:|---:|
| Coinbase status | 0 | 157 | 0 | 157 | 0 | 0 |
| Kraken status | 10 | 143 | 7 | 139 | 0 | 0 |

Each matched version accounts for two observations. Different endpoint coverage and sequential requests can explain missing records. Historical entries become available to this collector at the time it retrieves them. No inference about contemporaneous BTC/USD trading, underlying service health, relative feed speed or causality follows from these counts.

## Identity, time and conflicts

A `Version` contains a stable source namespace, publisher, canonical event ID and revision ID. For the public adapter these are `statuspage-v2`, the publisher host, the incident ID and the incident update ID. The parser verifies the page and parent incident IDs. It takes SHA-256 of the UTF-8 encoding of the compact JSON array `[status, body]` with literal Unicode. This checks the status and text of the update. Other metadata such as components and the parent title are outside the digest. Different publishers reporting a similar event produce separate records.

A `Receipt` adds the observer, content digest, clock session ID, local monotonic and UTC nanoseconds, and the latest of the source creation, display and update timestamps. The collector records local times after it parses and hashes the response. Every update in that batch has the same local availability time. The input must come from a trusted capture path. The code validates fields and consistency, but cannot establish that a supplied observer name is authentic or that a supplied digest covers the original text.

For a fixed set of at least two distinct observers, `match_as_of` applies an inclusive monotonic cutoff. The first receipt on each requested path defines its availability. The match time is the maximum of these first receipts. The function compares records only within one clock session. It rejects missing identifiers, invalid timestamps, unknown content digests and mixed clock IDs. A failed HTTP request or malformed payload raises an error. Discard partial runs if the collection command fails. Never replace a failed request with an empty response.

| Status | Rule in priority order |
|---|---|
| `clock_conflict` | A visible record carries a source time later than its recorded UTC receipt. |
| `ambiguous` | Visible copies of a single revision disagree on the digest or source time. |
| `missing` | At least one requested path has no visible copy of the revision. |
| `matched` | All requested paths agree and the last required copy has arrived. |

Unmatched groups have no availability time. Retransmissions of the same digest and source time on one path count as repeats. A later conflict cannot change an earlier as-of result. A new revision creates a separate group. Matching a historical update makes no claim that it is the latest update. Absence from all paths yields no row.

## Deterministic replay

For a new capture, pipe `uv run --locked python -m gte_ade.v2.news --records` to private storage. The JSON lines contain IDs, digests and times, without bodies. Keep one file per successful invocation. Replay one clock session at a time.

~~~python
from gte_ade.v2.news import PATHS, Receipt, match_as_of

with open("private-notices.jsonl", encoding="utf-8") as stream:
    rows = [Receipt.from_json(line) for line in stream]
if rows:
    matches = match_as_of(
        rows, observers=PATHS, clock_id=rows[0].clock_id,
        cutoff_ns=max(r.mono_ns for r in rows),
    )
~~~

For a point-in-time event study, record notices and market frames on the same host during the same monotonic clock session. Use `frame.mono_ns` as the cutoff and retain only `matched` rows. A match means that the specified paths had already observed the notice. A venue receipt would additionally require a venue record explicitly referencing the same version, digest and source time, with a genuine local receipt timestamp. The BTC/USD book and trade streams carry no such notice reference. No joins are inferred from prices, keywords or proximity in time. The existing GDELT event adapter supplies an event ID and URL, which do not identify an exact revision and content digest of a news article.
