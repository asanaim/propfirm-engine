"""The reference price connector as it runs (D-14.36, D-15.15): a stream
read line by line into the 10 minute window, quotes offered to the router
when OANDA is the backup provider, reconnection with backoff, the OANDA
request itself, and the command line's refusals."""

import asyncio
import contextlib
import json
import sys
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx
import pytest
import valkey.asyncio as avalkey

from propfirm.market.oanda import time_ms
from propfirm.market.router import decode_candidate
from propfirm.service import reference
from propfirm.service.feeder import now_ms
from propfirm.service.reference import Connector, ReferenceReader, oanda_lines

pytestmark = pytest.mark.integration


def price(ts: str, bid: str, ask: str, name: str = "EUR_USD") -> str:
    return json.dumps({
        "type": "PRICE", "time": ts, "instrument": name, "tradeable": True,
        "bids": [{"price": bid, "liquidity": 1}], "asks": [{"price": ask, "liquidity": 1}],
    })  # fmt: skip


HEARTBEAT = '{"type":"HEARTBEAT","time":"2026-12-05T10:00:05Z"}'


def rfc3339(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"


def lines_of(*rows: str) -> reference.Lines:
    @contextlib.asynccontextmanager
    async def open_lines() -> AsyncIterator[AsyncIterator[str]]:
        async def gen() -> AsyncIterator[str]:
            for row in rows:
                yield row

        yield gen()

    return open_lines


def test_a_stream_fills_the_window_and_offers_the_router(valkey_url: str) -> None:
    async def scenario() -> None:
        client = avalkey.Valkey.from_url(valkey_url)
        prefix = f"t{uuid.uuid4().hex[:8]}:reference"
        stream = f"{prefix}:candidates"
        try:
            # times within the window (older quotes are trimmed when stored)
            t1, t2 = rfc3339(now_ms() - 3_000), rfc3339(now_ms() - 2_000)
            rows = (
                price(t1, "1.08215", "1.08229"),
                "not json",  # a bad line is skipped, not fatal
                price(t2, "1.08216", "1.08230"),
                price(t2, "1.1", "1.2", name="SPX500_USD"),  # not ours
                HEARTBEAT,  # stores the batch
            )
            connector = Connector(client, lines_of(*rows), prefix, candidates=stream)
            await connector.run_once()
            reader = ReferenceReader(client, prefix)
            first, second = time_ms(t1), time_ms(t2)
            assert await reader.at("EUR/USD", second, 5_000) == (second, 108_216, 108_230)
            assert await reader.oldest("EUR/USD") == first
            assert await reader.oldest("GBP/USD") is None
            offered = [decode_candidate(f) for _, f in await client.xrange(stream)]
            assert [(c.provider, c.symbol, c.source_ts) for c in offered] == [
                ("oanda", "EUR/USD", first), ("oanda", "EUR/USD", second)]  # fmt: skip
            assert offered[0].price == (108_215 + 108_229) // 2  # the mid, rounded down
        finally:
            keys = [k async for k in client.scan_iter(match=f"{prefix}*")]
            if keys:
                await client.delete(*keys)
            await client.aclose()

    asyncio.run(scenario())


def test_a_lost_connection_is_retried_until_stopped(
    valkey_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reference, "BACKOFF_SECONDS", (0.01, 0.02))
    tries: list[int] = []

    @contextlib.asynccontextmanager
    async def failing() -> AsyncIterator[AsyncIterator[str]]:
        tries.append(1)
        raise httpx.ConnectError("refused")
        yield  # pragma: no cover

    async def scenario() -> None:
        client = avalkey.Valkey.from_url(valkey_url)
        stop = asyncio.Event()
        running = asyncio.create_task(Connector(client, failing).run(stop))
        while len(tries) < 3:
            await asyncio.sleep(0.01)
        stop.set()
        await asyncio.wait_for(running, 2)
        await client.aclose()

    asyncio.run(scenario())
    assert len(tries) >= 3


def test_silence_ends_a_connection(valkey_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reference, "SILENT_SECONDS", 0.05)

    @contextlib.asynccontextmanager
    async def silent() -> AsyncIterator[AsyncIterator[str]]:
        async def gen() -> AsyncIterator[str]:
            await asyncio.sleep(10)
            yield ""  # pragma: no cover

        yield gen()

    async def scenario() -> None:
        client = avalkey.Valkey.from_url(valkey_url)
        with pytest.raises(TimeoutError):
            await Connector(client, silent).run_once()
        await client.aclose()

    asyncio.run(scenario())


def test_the_oanda_request(monkeypatch: pytest.MonkeyPatch) -> None:
    """The stream request: the account's pricing stream, the instruments
    asked, the token as a bearer; an error status ends the connection."""
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if "GBP_USD" in str(request.url):
            return httpx.Response(401, text="unauthorized")
        return httpx.Response(200, text=HEARTBEAT + "\n" + HEARTBEAT + "\n")

    real = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer), **kw)
    )

    async def scenario() -> list[str]:
        opened = oanda_lines("https://stream.test", "001-1", "secret-token", ["EUR/USD", "XAU/USD"])
        async with opened() as lines:
            got = [line async for line in lines]
        with pytest.raises(httpx.HTTPStatusError):
            async with oanda_lines("https://stream.test", "001-1", "t", ["GBP/USD"])():
                pass  # pragma: no cover
        return got

    got = asyncio.run(scenario())
    assert got == [HEARTBEAT, HEARTBEAT]
    first = seen[0]
    assert first.url.path == "/v3/accounts/001-1/pricing/stream"
    assert first.url.params["instruments"] == "EUR_USD,XAU_USD"
    assert first.headers["authorization"] == "Bearer secret-token"


@pytest.mark.parametrize(
    ("argv", "env", "message"),
    [
        (["reference"], {}, "set OANDA_TOKEN and OANDA_ACCOUNT"),
        (["reference"], {"OANDA_TOKEN": "t", "OANDA_ACCOUNT": "a",
                         "PROPFIRM_REFERENCE_SYMBOLS": "EUR/USD,BTC/USD"}, "no OANDA instrument"),
        (["reference", "--purge"], {}, "--confirm must be exactly"),
        (["reference", "--purge", "--confirm", "yes"], {}, "--confirm must be exactly"),
    ],
)  # fmt: skip
def test_the_command_line_refuses_what_it_cannot_run(
    monkeypatch: pytest.MonkeyPatch, argv: list[str], env: dict[str, str], message: str
) -> None:
    for name in ("OANDA_TOKEN", "OANDA_ACCOUNT", "PROPFIRM_REFERENCE_SYMBOLS"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(SystemExit, match=message):
        asyncio.run(reference.main())
