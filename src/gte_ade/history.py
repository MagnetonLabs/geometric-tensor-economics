"""Public BTC/USD spot bars. Exchange timestamps denote interval starts."""

import hashlib
import json
import time
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

VENUES = ["coinbase", "bitstamp", "kraken"]
START = "2026-12-01"
END = "2026-12-29"


def fetch(directory=Path("data/raw"), start=START, end=END):
    directory.mkdir(exist_ok=True, parents=True)
    bounds = pd.to_datetime([start, end], utc=True, format="mixed")
    if bounds.hasnans or not bounds.floor("h").equals(bounds):
        raise ValueError("Expected exact UTC hour boundaries")
    hours = pd.date_range(*bounds, freq="h", inclusive="left")
    if not len(hours) or hours[-1] + pd.Timedelta(hours=1) > pd.Timestamp.now(tz="UTC"):
        raise ValueError("Need a nonempty window of completed bars")
    series = {}
    requests = []

    def get(name, url, **params):
        path = directory / f"{name}.json"
        for retry in range(4):
            try:
                r = httpx.get(url, params=params, timeout=30)
                r.raise_for_status()
                payload = r.json()
                break
            except (httpx.HTTPError, ValueError):
                if retry == 3:
                    raise
                time.sleep(2**retry)
        path.write_bytes(r.content)
        requests.append(
            dict(
                file=path.name,
                url=str(r.url),
                sha256=hashlib.sha256(r.content).hexdigest(),
                retrieved=pd.Timestamp.now(tz="UTC").isoformat(),
            )
        )
        return payload

    def add(venue, values):
        frame = pd.DataFrame(values, columns=["time", "close", "volume"])
        stamps = pd.to_numeric(frame.pop("time"), errors="raise")
        if not (stamps % 3600 == 0).all():
            raise ValueError(f"{venue} candle not on an exact UTC hour")
        frame.index = pd.to_datetime(stamps.astype(int), unit="s", utc=True)
        frame = frame.astype(float)
        frame = frame.loc[frame.index.isin(hours)].sort_index()
        if frame.index.has_duplicates:
            if (frame.groupby(level=0).nunique() > 1).any().any():
                raise ValueError(f"{venue} conflicting bars")
            frame = frame.loc[~frame.index.duplicated()]
        print(
            venue, len(frame), "missing", len(hours.difference(frame.index)), flush=True
        )
        if frame.empty or (venue == "kraken" and len(frame) != len(hours)):
            raise ValueError(
                f"{venue} incomplete, missing {hours.difference(frame.index)[:3]}"
            )
        series[venue] = frame.close
        series[venue + "_volume"] = frame.volume

    k = get(
        "kraken",
        "https://api.kraken.com/0/public/OHLC",
        pair="XBTUSD",
        interval=60,
        since=int(hours[0].timestamp()) - 3600,
    )
    if k["error"]:
        raise ValueError(k["error"])
    add("kraken", [(r[0], r[4], r[6]) for r in k["result"]["XXBTZUSD"]])
    b = get(
        "bitstamp",
        "https://www.bitstamp.net/api/v2/ohlc/btcusd/",
        step=3600,
        limit=len(hours),
        start=int(hours[0].timestamp()),
    )
    add(
        "bitstamp",
        [(r["timestamp"], r["close"], r["volume"]) for r in b["data"]["ohlc"]],
    )
    values = []
    for i in range(0, len(hours), 240):
        portion = hours[i : i + 240]
        c = get(
            f"coinbase-{i}",
            "https://api.exchange.coinbase.com/products/BTC-USD/candles",
            granularity=3600,
            start=portion[0].strftime("%Y-%m-%dT%H:%M:%SZ"),
            end=(portion[-1] + pd.Timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        values.extend((r[0], r[4], r[5]) for r in c)
        time.sleep(0.4)
    add("coinbase", values)
    frame = pd.DataFrame(series, index=hours)
    frame.index.name = "start"
    validate(frame)
    frame.to_csv(directory / "bars.csv")
    (directory / "manifest.json").write_text(
        json.dumps(
            dict(
                start=start,
                end=end,
                requests=requests,
                bars_sha256=hashlib.sha256(
                    (directory / "bars.csv").read_bytes()
                ).hexdigest(),
            ),
            indent=2,
        )
    )
    return frame


def validate(frame):
    if (
        not isinstance(frame.index, pd.DatetimeIndex)
        or len(frame) < 2
        or str(frame.index.tz) != "UTC"
        or not frame.index.floor("h").equals(frame.index)
        or not (frame.index.to_series().diff().iloc[1:] == pd.Timedelta(hours=1)).all()
    ):
        raise ValueError("Need contiguous, ordered, unique UTC hours")
    for v in VENUES:
        if not frame[v].isna().equals(frame[v + "_volume"].isna()):
            raise ValueError("Inconsistent missing data")
    if (
        frame.kraken.isna().any()
        or np.isinf(frame.values).any()
        or (frame[VENUES] <= 0).any().any()
        or (frame[[v + "_volume" for v in VENUES]] < 0).any().any()
    ):
        raise ValueError("Invalid price or volume")


if __name__ == "__main__":
    print(fetch().describe())
