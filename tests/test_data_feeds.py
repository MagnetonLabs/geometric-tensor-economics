import asyncio
import json
from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import MagicMock
from zipfile import ZipFile

import httpx
import pandas as pd
import pytest

from gte_ade.data import (
    Event,
    as_of,
    coinbase_trades,
    databento_trades,
    fred_vintages,
    gdelt_events,
    ib_bars,
    latest,
    massive_trades,
    sec_facts,
)

T = datetime(2025, 1, 1, tzinfo=UTC)
DAY = timedelta(days=1)


def mock_client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_observation_and_release_order():
    with pytest.raises(ValueError):
        Event("test", "x", T.replace(tzinfo=None), T, {})
    with pytest.raises(ValueError):
        Event("test", "x", T, T - DAY, {})
    initial = Event("test", "x", T, T + DAY, {})
    revised = Event("test", "x", T, T + 3 * DAY, {})
    new = Event("test", "x", T + DAY, T + 2 * DAY, {})
    assert latest([revised, initial], T + DAY)[("test", "x")] == initial
    assert latest([revised, initial], T + 3 * DAY)[("test", "x")] == revised
    assert latest([new, revised], T + 3 * DAY)[("test", "x")] == new


def test_sec_amendments_and_unit():
    def sec(request):
        assert request.url.path.endswith("CIK0000000123.json")
        assert request.headers["User-Agent"] == "Example a@example.com"
        facts = [
            {
                "end": "2024-12-31",
                "filed": "2025-01-01",
                "accn": "A",
                "form": "10-K",
                "val": 9,
            },
            {
                "end": "2024-12-31",
                "filed": "2025-02-02",
                "accn": "B",
                "form": "10-K/A",
                "val": 6,
            },
        ]
        facts.append(dict(facts[0], end="2026-01-01"))
        return httpx.Response(
            200, json={"facts": {"us-gaap": {"Assets": {"units": {"USD": facts}}}}}
        )

    with mock_client(sec) as client:
        events = sec_facts(
            client, 123, "Assets", "USD", user_agent="Example a@example.com"
        )
    assert len(events) == 2
    assert not as_of(events, T + DAY)
    assert as_of(events, T + DAY + timedelta(hours=5))[0].fields["value"] == 9
    assert next(iter(latest(events, T + 40 * DAY).values())).fields["value"] == 6


def test_fred_revisions_and_missing():
    def fred(request):
        params = request.url.params
        assert params["realtime_start"] == "1776-07-04"
        assert params["realtime_end"] == "2025-01-31"
        index = int(params["offset"])
        row = {
            "date": "2024-12-01",
            "realtime_start": f"2025-01-0{index + 1}",
            "value": ["4.0", "."][index],
        }
        return httpx.Response(200, json={"count": 2, "observations": [row]})

    with mock_client(fred) as client:
        rows = fred_vintages(
            client,
            "X",
            date(2024, 12, 1),
            T.date(),
            api_key="test",
            through=date(2025, 1, 31),
            lag=timedelta(hours=1),
        )
    assert not as_of(rows, T + DAY + timedelta(hours=6))
    assert latest(rows, T + 2 * DAY)[("fred", "X")].fields["value"] == 4.0
    assert latest(rows, T + 3 * DAY)[("fred", "X")].fields["value"] is None


def test_gdelt_publication():
    row = [""] * 61
    row[0], row[1], row[26], row[34], row[53], row[59] = (
        "42",
        "20241201",
        "010",
        "1.1",
        "US",
        "20250101000200",
    )
    buf = BytesIO()
    with ZipFile(buf, "w") as archive:
        archive.writestr("events", "\t".join(row))
    with mock_client(lambda req: httpx.Response(200, content=buf.getvalue())) as client:
        events = gdelt_events(client, T)
    assert events[0].available_at == T + timedelta(minutes=17)
    assert events[0].asset == "US"


@pytest.mark.parametrize("ticker", ["AAPL", "O:AAPL250117C00200000"])
def test_massive_pagination_and_timing(ticker):
    ns = pd.Timestamp(T).value

    def massive(request):
        assert request.headers["Authorization"] == "Bearer test"
        page = {
            "results": [
                {
                    "participant_timestamp": ns,
                    "sip_timestamp": ns + 2,
                    "price": 10,
                    "size": 2,
                }
            ]
        }
        if "cursor" not in request.url.params:
            assert request.url.params["timestamp.gte"] == str(ns)
            page["next_url"] = f"https://api.massive.com/v3/trades/{ticker}?cursor=abc"
        return httpx.Response(200, json=page)

    with mock_client(massive) as client:
        rows = list(massive_trades(client, ticker, T, T + DAY, api_key="test"))
    assert len(rows) == 2
    assert not as_of(rows, T)
    assert rows[0].available_at.value == ns + 2


def test_massive_rejects_external_cursor():
    page = {"results": [], "next_url": "https://example.org/steal"}
    with (
        mock_client(lambda req: httpx.Response(200, json=page)) as client,
        pytest.raises(ValueError),
    ):
        list(massive_trades(client, "AAPL", T, T + DAY, api_key="test"))


def test_databento_receive_time():
    sdk = MagicMock()
    sdk.timeseries.get_range.return_value.to_df.return_value = pd.DataFrame(
        [
            {
                "ts_event": T,
                "symbol": "AAPL",
                "price": 5,
                "size": 3,
                "instrument_id": 7,
                "sequence": 10,
            }
        ],
        index=pd.DatetimeIndex([T + timedelta(milliseconds=1)], name="ts_recv"),
    )
    rows = list(databento_trades(sdk, "XNAS.ITCH", "AAPL", T, T + DAY))
    assert rows[0].available_at == T + timedelta(milliseconds=1)
    assert sdk.timeseries.get_range.call_args.kwargs["schema"] == "trades"


def test_ib_completed_bars_and_disconnect():
    ib = MagicMock()
    contract = SimpleNamespace(localSymbol="AAPL")
    ib.reqHistoricalData.return_value = [
        SimpleNamespace(date=t, open=1, high=2, low=1, close=2, volume=5)
        for t in (T, T + timedelta(minutes=1))
    ]
    rows = ib_bars(contract, T + timedelta(seconds=90), factory=lambda: ib)
    assert len(rows) == 1 and rows[0].available_at == T + timedelta(minutes=1)
    ib.connect.assert_called_once_with(
        "127.0.0.1", 7497, clientId=71, readonly=True, fetchFields=0
    )
    ib.reqHistoricalData.side_effect = TimeoutError
    with pytest.raises(TimeoutError):
        ib_bars(contract, T, factory=lambda: ib)
    assert ib.disconnect.call_count == 2


def test_coinbase_receipt_and_gap():
    class Socket:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            self.closed = True

        async def send(self, payload):
            assert json.loads(payload)["product_ids"] == ["BTC-USD"]

        async def __aiter__(self):
            for kind, number in [("last_match", 1), ("match", 2), ("match", 4)]:
                yield json.dumps(
                    {
                        "type": kind,
                        "product_id": "BTC-USD",
                        "trade_id": number,
                        "price": "4.2",
                        "size": "2",
                        "side": "buy",
                        "time": T.isoformat(),
                    }
                )

    async def run():
        socket = Socket()
        feed = coinbase_trades(
            connector=lambda url: socket, clock=lambda: T + timedelta(seconds=1)
        )
        row = await anext(feed)
        assert row.fields["trade_id"] == 2 and row.available_at == T + timedelta(
            seconds=1
        )
        with pytest.raises(RuntimeError, match="nonconsecutive"):
            await anext(feed)
        assert socket.closed

    asyncio.run(run())


def test_fred_skips_projection_and_advances_offset():
    def fred(request):
        offset = int(request.url.params["offset"])
        row = {
            "date": ["2026-01-01", "2024-12-01"][offset],
            "realtime_start": "2025-01-01",
            "value": "1",
        }
        return httpx.Response(200, json={"count": 2, "observations": [row]})

    with mock_client(fred) as client:
        rows = fred_vintages(
            client,
            "X",
            date(2024, 12, 1),
            date(2026, 1, 1),
            through=T.date(),
            api_key="test",
        )
    assert [r.observed_at.date() for r in rows] == [date(2024, 12, 1)]


def test_fred_transport_exception_has_no_key_chain():
    def failed(request):
        raise httpx.ConnectError(str(request.url), request=request)

    with mock_client(failed) as client, pytest.raises(RuntimeError) as error:
        fred_vintages(
            client, "X", T.date(), T.date(), through=T.date(), api_key="secret"
        )
    assert error.value.__context__ is None
    assert "secret" not in str(error.value)


def test_ib_future_end_and_stock_identity():
    ib = MagicMock()
    ib.reqHistoricalData.return_value = [
        SimpleNamespace(date=t, open=1, high=2, low=1, close=2, volume=5)
        for t in (T, T + timedelta(minutes=1))
    ]
    for local in ("", "AAPL"):
        stock = SimpleNamespace(
            localSymbol=local, symbol="AAPL", secType="STK", currency="USD"
        )
        bars = ib_bars(
            stock, T + DAY, factory=lambda: ib, clock=lambda: T + timedelta(seconds=90)
        )
        assert [bar.asset for bar in bars] == ["STK/AAPL/USD"]
