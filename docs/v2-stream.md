# GTE-ADE V2 public BTC/USD recorder

Run from the project root with an unused local recording name.

```sh
uv run python -m gte_ade.v2.stream --name btc_usd_trial_01 --seconds 60
uv run pytest tests/test_v2_stream.py
```

This starts three public WebSocket clients and a public clock probe. There are no account credentials or order messages. Duration is an integer from 1 to 86,400 seconds, including setup. Allow a short delay for socket shutdown. The command prints counts and exits unsuccessfully if a venue yielded no verified book. A successful exit still requires checking the gap counts.

Use 1–80 ASCII letters, digits, underscores or hyphens for the name, starting with a letter or digit. The recorder creates `data/raw/v2/<name>.jsonl.gz` exclusively, with mode 0600. This directory is ignored by Git. Keep these data private. Each line of the decompressed file is a normalized JSON event. Check the gzip trailer and all three `end` records before treating a file as complete. An interrupted recording may be incomplete.

## Event contract

The instrument is spot BTC/USD on every socket. The three venue names are `coinbase`, `kraken`, and `bitstamp`. All events have `kind`, `venue`, `ordinal`, `mono_ns`, `utc_ns`, `exchange_ns`, and `seq`.

* Replay in file order. `ordinal` counts from one across all venues. The recorder samples `time.monotonic_ns()` then `time.time_ns()` on application receipt, before decoding the frame. It validates and writes synchronously on one event loop. Multiple trades in one frame share both times. Use `ordinal` to break monotonic ties. Never sort on exchange timestamps. A new file is a separate observation session.
* `mono_ns` measures local elapsed time. `utc_ns` is Unix wall time in nanoseconds. These readings include any network, queueing and application delays before receipt. The wall clock can be adjusted. Compare its changes to monotonic elapsed time before interpreting latency.
* `exchange_ns` is exchange-reported Unix time converted to integer nanoseconds when supplied. A missing initial Coinbase snapshot time stays null. Connection, gap and end markers carry null exchange times. `seq` is a native sequence where available. Its scope depends on the venue and message type.

| Kind | Additional fields and use |
| --- | --- |
| `connected` | `pair`, `session`. The socket has opened. Discard prior venue state and wait for a fresh book. |
| `book` | `bids`, `asks` each contain ten aggregated best-first levels. A pair contains a decimal USD/BTC price string and decimal BTC quantity string. `snapshot` identifies the source message type. Every output book is a full top ten. `crc32` is the verified Kraken checksum or null. |
| `trade` | `trade_id`, `price`, `qty` are strings. `side` is the aggressor direction, either `buy` or `sell`. Trade identifiers have venue-local scope. |
| `gap` | `reason`. Immediately invalidate both trade and book context for this venue. Stop carrying its old marks or inferring fills across the break. Resume only after reconnect and a fresh snapshot. A trade arriving first cannot authorize a fill. |
| `clock` | `source`, `rtt_ns`, and `resolution_ns` describe a clock probe. These observations can occur before a WebSocket connects. |
| `end` | One per venue. `reason` is `duration` or `interrupted`. `counts` summarizes records before the end marker and includes heartbeat counts. |

## Venue-specific integrity and timing

**Coinbase Exchange.** The [Exchange channels](https://docs.cdp.coinbase.com/exchange/websocket-feed/channels) are `level2_batch`, `matches` and `heartbeat`. The server may acknowledge `level2_50`. Retain the whole initial aggregated book and apply absolute replacement quantities, removing zero levels. A batch time refers to the latest update in the 50 ms batch. Earlier changes can be older. There is no per-batch checksum or contiguous level-two sequence. The match `sequence` covers product events beyond these subscriptions. It is stored as `seq` only for trades. Ignore the historical `last_match` except as an ID anchor, invert maker side, require consecutive trade IDs, and allow one further heartbeat for a referenced match to arrive. This cannot detect every missing depth update.

**Kraken.** The [v2 book](https://docs.kraken.com/exchange/api-reference/spot-websocket-v2/book) uses depth ten. Apply all updates in order, including repeated prices, then truncate each side. On every snapshot and update verify the [CRC32](https://docs.kraken.com/exchange/guides/websockets/book-checksum-v2) over asks then bids, retaining fractional trailing zeros. A mismatch discards the frame and the local book. The [trade feed](https://docs.kraken.com/exchange/api-reference/spot-websocket-v2/trade) requests updates only. Its side is the taker side. The per-book trade ID is `seq` on trades and is checked for continuity. Book `seq` is null. Use the supplied RFC3339 timestamp on each trade and book.

**Bitstamp.** The [WebSocket v2](https://www.bitstamp.net/websocket/v2/) channel `order_book_btcusd` sends replacement snapshots. The recorder keeps the best ten levels from each complete message. For `live_trades_btcusd` use the exact string fields, with transaction type 0 as buy and 1 as sell following the [public transactions schema](https://www.bitstamp.net/api/). Treat this as the reported trade direction. Timestamps use `microtimestamp`, checked against whole seconds. Trade IDs must increase but may skip. There is no book checksum, contiguous stream sequence or verified server-time endpoint here. `seq` is null. Changes between snapshots and some missing messages cannot be recovered.

## Clocks and failure handling

Coinbase [GET /time](https://api.exchange.coinbase.com/time) samples milliseconds approximately every 30 seconds. Responses with positive cache age are rejected. Failed probes count as `clock_failures`. Kraken [application ping](https://docs.kraken.com/exchange/api-reference/spot-websocket-v2/ping) samples `time_out` at microsecond resolution on connection and approximately every 30 seconds thereafter. Bitstamp has no clock probe. Its market events cannot supply an independent estimate of wall-clock offset.

If a fresh server timestamp was taken between local send and receive, local clocks were stable, and the server clock represents the source of interest, let $D$ equal exchange time minus local UTC receipt, $R$ equal round-trip time and $q$ equal timestamp resolution. The conservative server-minus-local offset interval in nanoseconds is

$$[D-q,\ D+R+q].$$

Do not assume symmetric routes or identical clocks between REST servers and matching engines. Age and synchronization checks belong at decision time. Seeing two quotes concurrently cannot establish that both could have been filled.

A detected error emits a gap and discards the entire socket state. A new connection waits 1 to 30 seconds with exponential backoff. Checks include missing subscriptions or initial snapshot after ten seconds, five seconds of missing book traffic, absent Coinbase or Kraken heartbeats after five seconds, missing Kraken pong, decreasing book times, invalid prices or sizes, crossed books, and trade ID violations. Bitstamp uses snapshot activity and transport keepalives. Five seconds of inactivity can also indicate a quiet market. These conservative checks can reject good intervals. WebSocket frames have an eight-frame queue high-water mark, an 8 MiB message limit, and a 120,000-level cap per side. No synthetic prices or timestamps are inserted.

## Local smoke check

A 60-second recording starting near 05:19 UTC on 30 December 2026 yielded 12,161 records. Reading the gzip file to completion confirmed monotonic order and all three end markers. Fifty events shared the preceding monotonic timestamp. All 8,573 Kraken books passed the checksum check again after decompression. No integrity gap was detected during this minute.

| Venue | Books | Trades | Median raw book age, ms | 95th percentile, ms |
| --- | ---: | ---: | ---: | ---: |
| Coinbase | 982 | 1,873 | 51.9 | 104.9 |
| Kraken | 8,573 | 109 | 90.6 | 229.9 |
| Bitstamp | 592 | 22 | 81.2 | 112.8 |

Raw age here is local UTC receipt minus the exchange time without clock correction. It includes timing error, exchange aggregation and network delay. These sample counts and ages will vary across sessions.
