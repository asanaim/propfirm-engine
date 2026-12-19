"""A cap on request bodies (audit M12, D-15.133).

The API read a whole body before any check: one unauthenticated request of
several gigabytes to a webhook route (exempt from the address limit) could
exhaust the one API process that also takes orders. This ASGI middleware,
the outermost, refuses with 413 a body over its route's cap: at once when
Content-Length says so, otherwise as soon as the bytes received pass it.

The caps are chosen from the largest body a route takes: a support ticket
carries up to three files of 4 MiB in base64 (about 17 MB), so the general
cap is 25 MB; the providers' webhooks send small JSON documents, capped at
1 MiB.
"""

from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

MAX_BODY = 25 * 1000 * 1000  # bytes
MAX_WEBHOOK_BODY = 1024 * 1024  # bytes
WEBHOOKS = "/webhooks/"

_REFUSED = b'{"detail":{"code":"body_too_large","message":"the request body is too large"}}'


class _TooLarge(Exception):
    pass


def cap_for(path: str) -> int:
    return MAX_WEBHOOK_BODY if path.startswith(WEBHOOKS) else MAX_BODY


class BodyLimit:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        cap = cap_for(str(scope.get("path", "")))
        for name, value in scope.get("headers", []):
            if name == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    declared = -1
                if declared < 0 or declared > cap:
                    await _refuse(send)
                    return
        received = 0
        started = False

        async def counted() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > cap:
                    raise _TooLarge
            return message

        async def watched(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, counted, watched)
        except _TooLarge:
            if not started:
                await _refuse(send)


async def _refuse(send: Send) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(_REFUSED)).encode()),
                (b"connection", b"close"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": _REFUSED})
