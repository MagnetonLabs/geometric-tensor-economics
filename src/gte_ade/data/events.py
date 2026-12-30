"""Point-in-time data contract. Retain releases, including missing-value revisions."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import pandas as pd


def utc(value: datetime | str) -> pd.Timestamp:
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is None:
        raise ValueError("timestamps must include a UTC offset")
    return stamp.tz_convert("UTC")


def lagged(value: datetime, lag: timedelta) -> pd.Timestamp:
    if pd.isna(lag) or lag < timedelta(0):
        raise ValueError("lag must be nonnegative")
    return utc(value) + lag


@dataclass(frozen=True)
class Event:
    source: str
    asset: str
    observed_at: datetime
    available_at: datetime
    fields: dict[str, Any]

    def __post_init__(self):
        object.__setattr__(self, "observed_at", utc(self.observed_at))
        object.__setattr__(self, "available_at", utc(self.available_at))
        if self.available_at < self.observed_at:
            raise ValueError("availability precedes observation")


def as_of(events: Iterable[Event], cutoff: datetime) -> list[Event]:
    """All visible records in release order, including prior vintages."""
    when = utc(cutoff)
    return sorted(
        (e for e in events if e.available_at <= when), key=lambda e: e.available_at
    )


def latest(events: Iterable[Event], cutoff: datetime) -> dict[tuple[str, str], Event]:
    """Latest observation per series, breaking ties by latest visible vintage."""
    result = {}
    for event in as_of(events, cutoff):
        key = (event.source, event.asset)
        if key not in result or result[key].observed_at <= event.observed_at:
            result[key] = event
    return result
