"""Request limits per client address at the API's edge (D-15.116).

Build plan step 7 asked for rate limits at Caddy. Caddy's standard image has
no rate limiter (it needs a plugin and a custom build), so the limit lives
here, in front of every route, counted in Valkey so that every API process
shares it:

- every request from one address: `per_min` a minute (default 900);
- a request that changes something and was not signed in (newsletter,
  contact, captcha posts, or any write whose token failed): `write_per_min`
  a minute (default 30). Counted after the answer, once it is known whether
  the sign-in held, so a made-up Authorization header does not escape it.

Not counted: a request without the proxy's address header when one is
configured (it came from inside the platform's network, as the demo seed
and the load test do), the payment and identity providers' webhooks (signed, and
sent in bursts) and the health check. Sign-in itself is Keycloak's, which
locks an account after failed attempts (`bruteForceProtected`).

The Office's staff routes (`/staff/`) are left out of the per-address count
only for staff signed in: a whole office shares one address and polls. A
staff request that does not sign in, whatever its method, counts against
the smaller limit for changes without a sign-in (audit M1, D-15.123): the
staff API is not only reachable from the Office's allowed addresses, so an
unsigned flood there is limited like one anywhere else.

Over the limit the answer is 429 with Retry-After, the seconds to the next
minute. If Valkey cannot be reached the request passes: the limiter never
takes the API down with it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Protocol

MINUTE_MS = 60_000
EXEMPT = ("/webhooks/", "/health")
STAFF = "/staff/"  # counted only when the request does not sign in


class Store(Protocol):
    def pipeline(self, transaction: bool = True) -> Any: ...


@dataclass(frozen=True, slots=True)
class Verdict:
    allowed: bool
    retry_after_s: int = 0
    kind: str = ""  # "all" or "write" when refused


class EdgeLimit:
    def __init__(
        self, store: Store, prefix: str, per_min: int = 900, write_per_min: int = 30
    ) -> None:
        self._store = store
        self._prefix = prefix
        self.per_min = per_min
        self.write_per_min = write_per_min

    @staticmethod
    def counted(path: str) -> bool:
        return not path.startswith(EXEMPT)

    @staticmethod
    def is_write(method: str) -> bool:
        return method not in ("GET", "HEAD", "OPTIONS")

    @staticmethod
    def is_staff(path: str) -> bool:
        return path.startswith(STAFF)

    def _keys(self, ip: str, now: int) -> tuple[str, str, int]:
        minute = now // MINUTE_MS
        base = f"{self._prefix}:edge"
        return f"{base}:all:{ip}:{minute}", f"{base}:write:{ip}:{minute}", minute

    async def check(self, ip: str, method: str, path: str, now: int) -> Verdict:
        """Before the route: counts the request, and refuses it when either
        limit is spent. Writes are counted after the answer (`wrote`), when
        it is known whether the caller was signed in: a header alone does
        not exempt a request."""
        if not ip or not self.counted(path):
            return Verdict(True)
        every, writes, minute = self._keys(ip, now)
        retry = max(1, -(-((minute + 1) * MINUTE_MS - now) // 1000))
        staff = self.is_staff(path)
        write = (staff or self.is_write(method)) and self.write_per_min > 0
        count_all = self.per_min > 0 and not staff
        try:
            pipe = self._store.pipeline(transaction=False)
            if count_all:
                pipe.incr(every)
                pipe.pexpire(every, 2 * MINUTE_MS)
            if write:
                pipe.get(writes)
            got = await pipe.execute()
        except Exception:  # fail open: the limiter never takes the API down
            logging.getLogger(__name__).exception("edge limit not checked")
            return Verdict(True)
        if count_all and int(got[0]) > self.per_min:
            return Verdict(False, retry, "all")
        if write and int(got[-1] or 0) >= self.write_per_min:
            return Verdict(False, retry, "write")
        return Verdict(True)

    async def wrote(self, ip: str, method: str, path: str, signed_in: bool, now: int) -> None:
        """After the route: one more change made, or staff request sent,
        without a sign-in."""
        unsigned = self.is_write(method) or self.is_staff(path)
        if not ip or not self.counted(path) or signed_in or not unsigned:
            return
        if self.write_per_min <= 0:
            return
        _, writes, _ = self._keys(ip, now)
        try:
            pipe = self._store.pipeline(transaction=False)
            pipe.incr(writes)
            pipe.pexpire(writes, 2 * MINUTE_MS)
            await pipe.execute()
        except Exception:
            logging.getLogger(__name__).exception("edge write not counted")
