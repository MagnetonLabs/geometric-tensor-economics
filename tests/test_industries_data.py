"""Local synthetic ZIP fixtures only, with no network or historical returns."""

import hashlib
import json
from datetime import UTC, datetime
from io import BytesIO
from zipfile import ZipFile

import httpx
import pandas as pd
import pytest

from gte_ade import industries_data as industry

TITLE = "    Average Value Weighted Returns -- Daily"
HEADER = (
    ", NoDur ,Durbl,Manuf,Enrgy, Chems, BusEq, Telcm, Utils, Shops,Hlth,Money, Other "
)
ROW = "20230103, 1.20, -99.99,-999.0, , -1.50,0,1,2,3,4,5,6"
OTHER = "20230104,1,2,3,4,5,6,7,8,9,10,11,12"


def _zip(
    rows=(ROW, OTHER),
    title=TITLE,
    header=HEADER,
    name="12_Industry_Portfolios_Daily.csv",
):
    content = "\r\n".join(
        [
            "Synthetic portfolios",
            "",
            title,
            header,
            *rows,
            "",
            "",
            " Average Equal Weighted Returns -- Daily",
            header,
            "20230103,9,9,9,9,9,9,9,9,9,9,9,9",
            "",
            "Synthetic footer",
        ]
    )
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr(name, content)
    return stream.getvalue()


def test_value_weighted_daily_only(tmp_path):
    path = tmp_path / "daily.zip"
    path.write_bytes(_zip())
    frame = industry.load(path)
    assert frame.columns.tolist() == industry.INDUSTRIES
    assert frame.index.equals(pd.DatetimeIndex(["2023-01-03", "2023-01-04"]))
    assert frame.iloc[0].NoDur == pytest.approx(0.012)
    assert frame.iloc[0].Chems == pytest.approx(-0.015)
    assert frame.iloc[0].BusEq == 0
    assert frame.iloc[0].isna().sum() == 3
    assert frame.iloc[1].Other == pytest.approx(0.12)


@pytest.mark.parametrize(
    "content",
    [
        b"not a zip",
        _zip(name="12_Industry_Portfolios.csv"),
        _zip(title="Average Value Weighted Returns -- Monthly"),
        _zip(header=HEADER.replace("Other", "Manuf")),
        _zip(rows=()),
        _zip(rows=(ROW, "", OTHER)),
        _zip(rows=(ROW, ROW)),
        _zip(rows=(OTHER, ROW)),
        _zip(rows=(ROW.rsplit(",", 1)[0],)),
        _zip(rows=(ROW.replace("20230103", "20230230"),)),
        _zip(rows=(ROW.replace("20230103", "202301"),)),
        _zip(rows=(ROW.replace("1.20", "-100.01"),)),
        _zip(rows=(ROW.replace("1.20", "inf"),)),
        _zip(rows=(ROW.replace("1.20", "bad"),)),
    ],
)
def test_reject_wrong_or_malformed_dataset(tmp_path, content):
    path = tmp_path / "daily.zip"
    path.write_bytes(content)
    with pytest.raises(ValueError):
        industry.load(path)


def test_download_records_vintage_and_rejects_overwrite(tmp_path, monkeypatch):
    path = tmp_path / "raw" / "daily.zip"
    content = _zip()
    calls = []

    def fetch(url, timeout):
        calls.append(url)
        return httpx.Response(200, content=content, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", fetch)
    meta = industry.download(path)
    assert meta == json.loads(path.with_suffix(".json").read_text())
    assert meta["sha256"] == hashlib.sha256(content).hexdigest()
    assert datetime.fromisoformat(meta["downloaded_at"]).tzinfo == UTC
    assert meta["url"] == industry.URL
    assert len(industry.load(path)) == 2
    with pytest.raises(FileExistsError):
        industry.download(path)
    assert calls == [industry.URL]
    path.write_bytes(_zip(rows=(OTHER,)))
    with pytest.raises(ValueError, match="SHA-256"):
        industry.load(path)


def test_invalid_response_never_saved(tmp_path, monkeypatch):
    path = tmp_path / "daily.zip"
    response = httpx.Response(
        200, content=b"Temporary outage", request=httpx.Request("GET", industry.URL)
    )
    monkeypatch.setattr(httpx, "get", lambda *args, **kwargs: response)
    with pytest.raises(ValueError):
        industry.download(path)
    assert not path.exists() and not path.with_suffix(".json").exists()
