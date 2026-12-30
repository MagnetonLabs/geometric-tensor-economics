"""Independent BTC/USD validation panel. Never interpolate prices or volume.

Run with `uv run python -m gte_ade.validation_data`. Use --verify for an
offline replay against the retained raw bytes and the normalized CSV.

Specifications
https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-candles
https://www.bitstamp.net/api/
https://docs.bitfinex.com/reference/rest-public-candles
"""

import argparse
import hashlib
import json
import math
import os
import tempfile
import time
from pathlib import Path

import httpx
import pandas as pd

DEFAULT = Path("data/raw/validation")
START = "2025-01-01"
END = "2026-12-01"
HOUR = 3600
PAGES = {"coinbase": 288, "bitstamp": 960, "bitfinex": 2400}
PAUSE = {"coinbase": 0.4, "bitstamp": 0.4, "bitfinex": 2.2}


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _hour(value):
    ts = pd.to_datetime(value, utc=True)
    if pd.isna(ts) or ts != ts.floor("h"):
        raise ValueError("Expected an exact UTC hour")
    return int(ts.timestamp())


def _url(venue, start, stop):
    """API ranges are inclusive. Keep the local interval [start, stop)."""
    count = (stop - start) // HOUR
    if venue == "coinbase":
        url = "https://api.exchange.coinbase.com/products/BTC-USD/candles"
        params = dict(granularity=HOUR, start=start, end=stop - 1)
    elif venue == "bitstamp":
        url = "https://www.bitstamp.net/api/v2/ohlc/btcusd/"
        params = dict(step=HOUR, limit=count, start=start, end=stop - 1)
    else:
        url = "https://api-pub.bitfinex.com/v2/candles/trade:1h:tBTCUSD/hist"
        params = dict(start=start * 1000, end=stop * 1000 - 1, limit=count, sort=1)
    return str(httpx.URL(url, params=params))


def _page(venue, payload, start, stop):
    if venue == "bitstamp":
        if payload["data"]["pair"] != "BTC/USD":
            raise ValueError("Bitstamp pair mismatch")
        payload = payload["data"]["ohlc"]
    rows = {}
    for row in payload:
        if venue == "bitstamp":
            stamp, close, volume = row["timestamp"], row["close"], row["volume"]
        elif venue == "coinbase":
            stamp, _, _, _, close, volume = row
        else:
            stamp, _, close, _, _, volume = row
        scale = 1000 if venue == "bitfinex" else 1
        if str(int(stamp)) != str(stamp) or int(stamp) % (scale * HOUR):
            raise ValueError(f"{venue} candle misaligned at {stamp}")
        t = int(stamp) // scale
        # Coinbase explicitly allows extra candles before the requested start.
        if t < start and venue == "coinbase":
            continue
        if not start <= t < stop:
            raise ValueError(f"{venue} candle outside request at {t}")
        c, v = float(close), float(volume)
        if not (0 < c < math.inf and 0 <= v < math.inf):
            raise ValueError(f"{venue} invalid close or volume at {t}")
        if rows.setdefault(t, (c, v)) != (c, v):
            raise ValueError(f"{venue} conflicting candle at {t}")
    if not rows:
        raise ValueError(f"{venue} empty page at {start}")
    return rows


def _download(client, url):
    for attempt in range(5):
        try:
            result = client.get(url)
            result.raise_for_status()
            result.json()
            return result.content
        except (httpx.TransportError, httpx.HTTPStatusError, ValueError) as err:
            if attempt == 4:
                raise
            delay = 2 ** (1 + attempt)
            if isinstance(err, httpx.HTTPStatusError):
                if err.response.status_code not in (408, 429, 500, 502, 503, 504):
                    raise
                if err.response.status_code == 429:
                    delay = 90
                retry = err.response.headers.get("retry-after", "")
                if retry.isdecimal():
                    delay = max(delay, int(retry))
            time.sleep(delay)


def _assemble(start, end, receive, *, verbose=True):
    left, right = _hour(start), _hour(end)
    if left >= right or right > time.time():
        raise ValueError("Need a nonempty range of completed hourly candles")
    index = pd.to_datetime(range(left, right, HOUR), unit="s", utc=True)
    frame = pd.DataFrame(index=index.rename("start"))
    for venue, width in PAGES.items():
        values = {}
        a = left
        while a < right:
            b = min(a + width * HOUR, right)
            url = _url(venue, a, b)
            name = f"{venue}-{a}-{b}.json"
            payload = receive(venue, name, url)
            page = _page(venue, json.loads(payload), a, b)
            # Adjacent requests deliberately overlap by exactly one hour.
            if a > left and values.get(a) != page.get(a):
                raise ValueError(f"{venue} inconsistent overlap at {a}")
            values.update(page)
            if b == right:
                break
            a = b - HOUR
        columns = [venue, venue + "_volume"]
        table = pd.DataFrame.from_dict(values, orient="index", columns=columns)
        table.index = pd.to_datetime(table.index, unit="s", utc=True)
        frame[columns] = table.reindex(index)
        if verbose:
            print(f"{venue}: {len(values)}/{len(index)} hourly candles", flush=True)
    return frame


def _summary(frame):
    return {
        name: {
            "present": int(frame[name].count()),
            "missing": frame.index[frame[name].isna()].astype(str).tolist(),
        }
        for name in PAGES
    }


def fetch(directory=DEFAULT, start=START, end=END):
    """Publish a private snapshot atomically and refuse to replace an existing one."""
    directory = Path(directory)
    if directory.exists():
        raise FileExistsError(f"Use --verify or a new directory: {directory}")
    directory.parent.mkdir(parents=True, exist_ok=True)
    requests = []
    with tempfile.TemporaryDirectory(dir=directory.parent) as tmp:
        root = Path(tmp)
        with httpx.Client(timeout=45) as client:

            def receive(venue, name, url):
                time.sleep(PAUSE[venue])
                raw = _download(client, url)
                (root / name).write_bytes(raw)
                requests.append(
                    dict(
                        file=name,
                        url=url,
                        sha256=_digest(raw),
                        retrieved=pd.Timestamp.now(tz="UTC").isoformat(),
                    )
                )
                return raw

            frame = _assemble(start, end, receive)
        csv = frame.to_csv().encode()
        manifest = dict(
            start=start,
            end=end,
            timezone="UTC",
            step_seconds=HOUR,
            interval="[start,end)",
            pair="BTC/USD",
            bars_sha256=_digest(csv),
            requests=requests,
            coverage=_summary(frame),
        )
        (root / "bars.csv").write_bytes(csv)
        (root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        os.rename(root, directory)
    return frame


def verify(directory=DEFAULT):
    """Rebuild offline from the original requests. Never follow paths from the manifest."""
    root = Path(directory)
    manifest = json.loads((root / "manifest.json").read_bytes())
    pending = list(manifest["requests"])

    def receive(venue, name, url):
        if not pending:
            raise ValueError("Missing request")
        item = pending.pop(0)
        raw = (root / name).read_bytes()
        if (name, url, _digest(raw)) != (item["file"], item["url"], item["sha256"]):
            raise ValueError(f"Request or digest mismatch for {name}")
        return raw

    frame = _assemble(manifest["start"], manifest["end"], receive)
    if pending or _summary(frame) != manifest["coverage"]:
        raise ValueError("Manifest coverage mismatch")
    csv = (root / "bars.csv").read_bytes()
    if _digest(csv) != manifest["bars_sha256"] or frame.to_csv().encode() != csv:
        raise ValueError("Panel digest or reconstruction mismatch")
    return frame


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=DEFAULT)
    parser.add_argument("--start", default=START)
    parser.add_argument("--end", default=END)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if args.verify:
        verify(args.directory)
    else:
        fetch(args.directory, args.start, args.end)
