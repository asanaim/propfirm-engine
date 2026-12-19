"""Request bodies are capped before anything reads them (audit M12,
D-15.133)."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import httpx

from propfirm.api.app import Deps, create_app
from propfirm.api.body_limit import MAX_BODY, MAX_WEBHOOK_BODY, BodyLimit, cap_for
from propfirm.settings.service import Settings
from tests.auth_rig import FakeCustomers, verifier
from tests.test_app_binding import CLIENTS
from tests.test_settings import BASE, T0, Engine, MemoryAcceptances, MemoryRecords


def api() -> httpx.AsyncClient:
    settings = Settings(BASE, MemoryRecords(), Engine(), acceptances=MemoryAcceptances())
    deps = Deps(
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        Engine(),
        verifier(),
        FakeCustomers(),
        policy=settings,
        settings=settings,
        clock=lambda: T0,
        app_clients=CLIENTS,
    )
    transport = httpx.ASGITransport(app=create_app(deps), raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://api")


def test_the_api_refuses_an_oversized_webhook_body() -> None:
    async def go() -> list[int]:
        async with api() as c:
            big = await c.post("/webhooks/payments/any", content=b"x" * (MAX_WEBHOOK_BODY + 1))
            small = await c.post("/webhooks/payments/any", content=b"{}")
            return [big.status_code, small.status_code]

    big, small = asyncio.run(go())
    assert big == 413
    assert small != 413  # reaches the route (which refuses it on its own terms)


def test_a_body_without_a_length_is_counted_as_it_arrives() -> None:
    seen: list[int] = []

    async def inner(scope: Any, receive: Any, send: Any) -> None:
        total = 0
        while True:
            message = await receive()
            total += len(message.get("body", b""))
            if not message.get("more_body"):
                break
        seen.append(total)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    async def chunks(n: int) -> AsyncIterator[bytes]:
        for _ in range(n):
            yield b"x" * 256 * 1024

    async def go() -> list[int]:
        transport = httpx.ASGITransport(app=BodyLimit(inner))
        async with httpx.AsyncClient(transport=transport, base_url="http://api") as c:
            over = await c.post("/webhooks/didit", content=chunks(8))  # 2 MiB, streamed
            under = await c.post("/webhooks/didit", content=chunks(2))
            return [over.status_code, under.status_code]

    assert asyncio.run(go()) == [413, 200]
    assert seen == [512 * 1024]  # the oversized body never reached the end of the app


def test_caps() -> None:
    assert cap_for("/webhooks/didit") == MAX_WEBHOOK_BODY
    assert cap_for("/me/tickets") == MAX_BODY
    # a support ticket's three 4 MiB files in base64 fit under the general cap
    assert MAX_BODY > 3 * 5_592_408 + 64 * 1024
