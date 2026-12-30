"""Local-only snapshot of Kenneth French's 12 daily US industry portfolios.

The Data Library permits research summaries, not redistribution of the data.
https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html
"""

import csv
import hashlib
import json
import re
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile

import httpx
import numpy as np
import pandas as pd

URL = (
    "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
    "12_Industry_Portfolios_daily_CSV.zip"
)
DEFAULT_ZIP = Path("data/raw/industries/12_Industry_Portfolios_Daily_CSV.zip")
INDUSTRIES = (
    "NoDur Durbl Manuf Enrgy Chems BusEq Telcm Utils Shops Hlth Money Other".split()
)
_VALUE = "Average Value Weighted Returns -- Daily"
_EQUAL = "Average Equal Weighted Returns -- Daily"


def _parse(content: bytes) -> pd.DataFrame:
    try:
        with ZipFile(BytesIO(content)) as archive:
            members = archive.infolist()
            if (
                len(members) != 1
                or members[0].filename.lower() != "12_industry_portfolios_daily.csv"
            ):
                raise ValueError("Expected a single 12-industry daily CSV")
            if members[0].file_size > 32 * 1024**2:
                raise ValueError("Unexpectedly large industry CSV")
            lines = archive.read(members[0]).decode("utf-8-sig").splitlines()
    except BadZipFile as exc:
        raise ValueError("Expected a valid ZIP archive") from exc

    starts = [i + 1 for i, line in enumerate(lines) if " ".join(line.split()) == _VALUE]
    if len(starts) != 1:
        raise ValueError("Expected one value-weighted daily block")
    begin = starts[0]
    end = next(
        (i for i in range(begin, len(lines)) if not lines[i].strip()), len(lines)
    )
    following = next((" ".join(s.split()) for s in lines[end:] if s.strip()), None)
    if following and following != _EQUAL:
        raise ValueError("Unexpected row after value-weighted daily block")
    if end <= begin + 1:
        raise ValueError("Empty value-weighted daily block")

    rows = csv.reader(lines[begin:end], strict=True)
    if [s.strip() for s in next(rows)] != ["", *INDUSTRIES]:
        raise ValueError("Unexpected industry names or order")
    dates, data = [], []
    for row in rows:
        if len(row) != 13 or not re.fullmatch(r"[0-9]{8}", row[0].strip()):
            raise ValueError("Expected YYYYMMDD and twelve daily returns")
        dates.append(row[0].strip())
        data.append([v.strip() or None for v in row[1:]])
    index = pd.to_datetime(dates, format="%Y%m%d").rename("date")
    if not index.is_unique or not index.is_monotonic_increasing:
        raise ValueError("Expected unique daily dates in ascending order")
    returns = pd.DataFrame(data, columns=INDUSTRIES, index=index).apply(pd.to_numeric)
    returns = returns.replace([-99.99, -999], np.nan)
    if np.isinf(returns.to_numpy()).any() or (returns < -100).any().any():
        raise ValueError("Invalid daily simple return")
    return returns / 100.0


def load(path: Path = DEFAULT_ZIP) -> pd.DataFrame:
    """Load fractional daily simple returns with dividends. Preserve source gaps."""
    content = path.read_bytes()
    metadata = path.with_suffix(".json")
    if metadata.exists():
        digest = json.loads(metadata.read_text(encoding="utf-8"))["sha256"]
        if hashlib.sha256(content).hexdigest() != digest:
            raise ValueError("Industry ZIP does not match its saved SHA-256")
    return _parse(content)


def download(path: Path = DEFAULT_ZIP) -> dict:
    """Validate the public download before saving. An existing vintage is immutable."""
    sidecar = path.with_suffix(".json")
    if path.exists() or sidecar.exists():
        raise FileExistsError(f"Refusing to overwrite {path} or {sidecar}")
    response = httpx.get(URL, timeout=60)
    response.raise_for_status()
    content = response.content
    downloaded = datetime.now(UTC).isoformat()
    frame = _parse(content)
    metadata = dict(
        url=URL,
        downloaded_at=downloaded,
        sha256=hashlib.sha256(content).hexdigest(),
        rows=len(frame),
        start=str(frame.index[0].date()),
        end=str(frame.index[-1].date()),
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as output:
        try:
            output.write(content)
            output.flush()
            with sidecar.open("x", encoding="utf-8") as out:
                out.write(json.dumps(metadata, indent=2) + "\n")
        except OSError:
            path.unlink(missing_ok=True)
            raise
    return metadata


if __name__ == "__main__":
    print(json.dumps(download(), indent=2))
