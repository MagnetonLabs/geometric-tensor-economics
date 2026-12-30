"""Public releases with distinct economic dates and publication boundaries."""

import csv
from datetime import UTC, date, datetime, timedelta
from io import BytesIO, TextIOWrapper
from urllib.parse import quote
from zipfile import ZipFile

import httpx

from .events import Event, lagged, utc


def _day(value: str) -> datetime:
    return datetime.combine(date.fromisoformat(value), datetime.min.time(), UTC)


def sec_facts(
    client: httpx.Client,
    cik: int,
    concept: str,
    unit: str,
    *,
    user_agent: str,
    taxonomy: str = "us-gaap",
    lag: timedelta = timedelta(),
) -> list[Event]:
    """One XBRL concept in a specified unit. Preserve comparative restatements."""
    if not 0 < cik < 10**10 or "@" not in user_agent:
        raise ValueError(
            "provide a valid CIK and an identifying User-Agent with contact email"
        )
    issuer = f"CIK{cik:010d}"
    url = f"https://data.sec.gov/api/xbrl/companyfacts/{issuer}.json"
    response = client.get(url, headers={"User-Agent": user_agent})
    response.raise_for_status()
    rows = response.json()["facts"][taxonomy][concept]["units"][unit]
    events = []
    for row in rows:
        if _day(row["end"]) > _day(row["filed"]):
            continue
        # Preserve different durations ending on the same accounting date.
        asset = f"{issuer}/{taxonomy}/{concept}/{unit}"
        if "start" in row:
            asset += f"/from-{row['start']}"
        events.append(
            Event(
                "sec",
                asset,
                _day(row["end"]),
                lagged(_day(row["filed"]) + timedelta(days=1, hours=5), lag),
                {
                    "value": row["val"],
                    "accession": row["accn"],
                    "form": row["form"],
                    "filed": row["filed"],
                },
            )
        )
    return events


def fred_vintages(
    client: httpx.Client,
    series: str,
    start: date,
    end: date,
    *,
    api_key: str,
    through: date,
    lag: timedelta = timedelta(),
) -> list[Event]:
    """Use FRED real-time periods from the earliest supported vintage to through."""
    if not api_key or start > end or through < start:
        raise ValueError("check FRED key and observation/vintage dates")
    params = {
        "series_id": series,
        "observation_start": start.isoformat(),
        "observation_end": end.isoformat(),
        "realtime_start": "1776-07-04",
        "realtime_end": through.isoformat(),
        "file_type": "json",
        "output_type": 1,
        "api_key": api_key,
        "offset": 0,
        "limit": 100000,
    }
    events = []
    while True:
        # FRED requires query authentication. Keep the full URL out of exceptions.
        try:
            response = client.get(
                "https://api.stlouisfed.org/fred/series/observations", params=params
            )
        except httpx.RequestError:
            response = None
        if response is None:
            raise RuntimeError("FRED transport error")
        if response.status_code != 200:
            raise RuntimeError(f"FRED HTTP {response.status_code}")
        page = response.json()
        rows = page["observations"]
        for row in rows:
            vintage = row["realtime_start"]
            if _day(row["date"]) > _day(vintage):
                continue
            events.append(
                Event(
                    "fred",
                    series,
                    _day(row["date"]),
                    lagged(_day(vintage) + timedelta(days=1, hours=6), lag),
                    {
                        "value": None if row["value"] == "." else float(row["value"]),
                        "vintage": vintage,
                    },
                )
            )
        params["offset"] += len(rows)
        if params["offset"] >= int(page["count"]):
            return events
        if not rows:
            raise ValueError("incomplete FRED page")


def gdelt_events(
    client: httpx.Client, batch: datetime, *, lag: timedelta = timedelta(minutes=15)
) -> list[Event]:
    """Fetch one 15-minute GDELT 2.0 event export."""
    stamp = utc(batch)
    if stamp != stamp.floor("15min"):
        raise ValueError("expected a quarter-hour boundary")
    name = f"{stamp:%Y%m%d%H%M%S}.export.CSV"
    response = client.get(f"https://data.gdeltproject.org/gdeltv2/{quote(name)}.zip")
    response.raise_for_status()
    events = []
    with ZipFile(BytesIO(response.content)) as archive:
        if (
            len(archive.infolist()) != 1
            or archive.infolist()[0].file_size > 128_000_000
        ):
            raise ValueError("unexpected GDELT archive")
        with TextIOWrapper(
            archive.open(archive.infolist()[0]), encoding="utf-8"
        ) as stream:
            for row in csv.reader(stream, delimiter="\t", quoting=csv.QUOTE_NONE):
                if len(row) != 61:
                    raise ValueError("unexpected GDELT 2.0 event schema")
                observed = datetime.strptime(row[1], "%Y%m%d").replace(tzinfo=UTC)
                added = datetime.strptime(row[59], "%Y%m%d%H%M%S").replace(tzinfo=UTC)
                events.append(
                    Event(
                        "gdelt",
                        row[53] or "global",
                        observed,
                        lagged(max(stamp, added, observed), lag),
                        {
                            "id": row[0],
                            "code": row[26],
                            "tone": float(row[34]),
                            "url": row[60],
                        },
                    )
                )
    return events
