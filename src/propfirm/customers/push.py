"""Browser notifications beside the emails (rule AC12; D-15.42).

A trader turns them on in the portal for one browser at a time; the
browser gives its push address and keys (`push_subscriptions`). Every
notice the outbox already holds for an email (`notifications`) is also
pushed to each browser the trader had turned on when the notice was
written: its subject as the title, one fixed line, and the portal page a
tap opens. The weekly statement is email only (a digest, not an alert);
the early warnings before a breach are push only (D-15.50), and so is a
marketing message's push row, written only for traders whose marketing
push choice is on (D-15.54); its email, if any, is another row, never
pushed.

Push is an extra channel, never the record: the email is still sent and
kept. A notice not pushed within `FRESH_MS` is not pushed at all, so
switching push on, or a long outage, never floods a phone with old news.
A browser that withdrew (404 or 410 from its push service) is ended; a
failure is tried again after `RETRY_MS`, at most `MAX_ATTEMPTS` times.

`push_subscriptions` holds personal data (a browser's address): insert-only
by the code, erasable. `push_subscription_ends` and `push_events` are
append-only. Nothing is sent until the firm's key pair is in force (the
`push` extension switched on, its private key approved by an owner).
"""

import json
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import asyncpg
import httpx
from cryptography.hazmat.primitives.asymmetric import ec

from propfirm.customers.notifications import NOTICE_KINDS
from propfirm.customers.preferences import wanted_sql
from propfirm.customers.webpush import (
    PushError,
    PushSender,
    Request,
    Subscription,
    VapidKeys,
    endpoint_allowed,
    key_pair,
    message,
    outcome,
    request,
)
from propfirm.pgschema import check_schema
from propfirm.settings.extensions import Extension, secret_owner
from propfirm.settings.methods import MethodSecret

log = logging.getLogger(__name__)

PUSH_LINE = "Open the portal for the details."
# the portal page a tap opens, per notice kind; the weekly statement is
# email only
PAGES = {
    "wallet_changed": "/payouts",
    "stage_passed": "/accounts",
    "ticket_answered": "/support",
    "purchase_paid": "/accounts",
    "account_breached": "/accounts",
    "account_voided": "/accounts",
    "customer_blocked": "/",
    "refund_approved": "/billing",
    "chargeback_recorded": "/billing",
    "payout_update": "/payouts",
    "loss_warning": "/accounts",  # D-15.50: pushed only, never emailed
    "marketing": "/",  # D-15.54: the home page shows the whole message
}
URGENT = frozenset({"wallet_changed", "account_breached", "customer_blocked", "loss_warning"})
MAX_BROWSERS = 10  # browsers one trader may have turned on at once
FRESH_MS = 86_400_000  # a notice older than a day is not pushed
RETRY_MS = 60_000
MAX_ATTEMPTS = 5
END_REASONS = ("trader", "gone", "replaced", "moved", "erased")

assert set(PAGES) <= set(NOTICE_KINDS)


class PushRefused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class Due:
    """One notice to push to one browser."""

    ntf: str
    psb: str
    kind: str
    subject: str
    endpoint: str
    p256dh: str
    auth: str
    attempts: int


class PushStore:
    def __init__(self, pool: asyncpg.Pool, schema: str) -> None:
        """The customers schema must be migrated (CustomerStore.open)."""
        self._pool = pool
        self._s = check_schema(schema)

    async def subscribe(self, cif: str, sub: Subscription, ts: int) -> str:
        """Turn push on for one browser; returns its PSB. The same browser
        again keeps its PSB (new keys replace it); a browser another trader
        had turned on moves to this one, so a shared computer shows only
        the trader signed in last."""
        sub.check()
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            # one subscriber at a time per address, and per trader
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", sub.endpoint)
            await conn.execute(f"SELECT 1 FROM {s}.cif WHERE cif = $1 FOR UPDATE", cif)
            same = await conn.fetch(
                f"SELECT p.psb, p.cif, p.p256dh, p.auth FROM {s}.push_subscriptions p "
                f"WHERE p.endpoint = $1 AND NOT EXISTS (SELECT 1 FROM "
                f"{s}.push_subscription_ends e WHERE e.psb = p.psb) ORDER BY p.psb",
                sub.endpoint,
            )
            for row in same:
                if row["cif"] == cif and (row["p256dh"], row["auth"]) == (sub.p256dh, sub.auth):
                    return str(row["psb"])
                reason = "replaced" if row["cif"] == cif else "moved"
                await self._end(conn, str(row["psb"]), reason, ts)
            active = await conn.fetchval(
                f"SELECT count(*) FROM {s}.push_subscriptions p WHERE p.cif = $1 "
                f"AND NOT EXISTS (SELECT 1 FROM {s}.push_subscription_ends e "
                f"WHERE e.psb = p.psb)",
                cif,
            )
            if active >= MAX_BROWSERS:
                raise PushRefused(
                    "too_many",
                    f"notifications are on in {MAX_BROWSERS} browsers already; turn one off first",
                )
            number = await conn.fetchval(f"SELECT nextval('{s}.psb_seq')")
            psb = f"PSB{number:08d}"
            await conn.execute(
                f"INSERT INTO {s}.push_subscriptions (psb, cif, endpoint, p256dh, auth, "
                f"created_at) VALUES ($1, $2, $3, $4, $5, $6)",
                psb,
                cif,
                sub.endpoint,
                sub.p256dh,
                sub.auth,
                ts,
            )
            return psb

    async def end(self, cif: str, endpoint: str, ts: int) -> bool:
        """Turn push off for one of the trader's browsers; False if it was
        not on."""
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", endpoint)
            rows = await conn.fetch(
                f"SELECT p.psb FROM {s}.push_subscriptions p WHERE p.cif = $1 "
                f"AND p.endpoint = $2 AND NOT EXISTS (SELECT 1 FROM "
                f"{s}.push_subscription_ends e WHERE e.psb = p.psb)",
                cif,
                endpoint,
            )
            for row in rows:
                await self._end(conn, str(row["psb"]), "trader", ts)
            return bool(rows)

    async def _end(self, conn: Any, psb: str, reason: str, ts: int) -> None:
        await conn.execute(
            f"INSERT INTO {self._s}.push_subscription_ends (psb, reason, ended_at) "
            f"VALUES ($1, $2, $3) ON CONFLICT (psb) DO NOTHING",
            psb,
            reason,
            ts,
        )

    async def count(self, cif: str) -> int:
        """Browsers the trader has push turned on in."""
        s = self._s
        value = await self._pool.fetchval(
            f"SELECT count(*) FROM {s}.push_subscriptions p WHERE p.cif = $1 "
            f"AND NOT EXISTS (SELECT 1 FROM {s}.push_subscription_ends e WHERE e.psb = p.psb)",
            cif,
        )
        return int(value)

    async def due(self, now: int, limit: int = 100) -> list[Due]:
        """Notices to push now, oldest first: written while the browser was
        on, at most `FRESH_MS` old, not yet sent nor refused for good, past
        the wait after a failure, and of a kind its trader had not switched
        off for push when it was written (D-15.75)."""
        s = self._s
        wanted = wanted_sql(s, "push")
        rows = await self._pool.fetch(
            f"SELECT n.ntf, p.psb, n.kind, n.subject, p.endpoint, p.p256dh, p.auth, "
            f"count(f.id) AS attempts, max(f.ts) AS last_failed "
            f"FROM {s}.notifications n JOIN {s}.push_subscriptions p "
            f"ON p.cif = n.cif AND p.created_at <= n.created_at "
            f"LEFT JOIN {s}.push_events f ON f.ntf = n.ntf AND f.psb = p.psb "
            f"AND f.kind = 'failed' "
            f"WHERE n.kind = ANY($1::text[]) AND n.created_at >= $2 "
            f"AND {wanted} "
            f"AND p.endpoint <> 'erased' "
            f"AND NOT EXISTS (SELECT 1 FROM {s}.push_subscription_ends e WHERE e.psb = p.psb) "
            f"AND NOT EXISTS (SELECT 1 FROM {s}.push_events d WHERE d.ntf = n.ntf "
            f"AND d.psb = p.psb AND d.kind IN ('sent', 'gone')) "
            f"GROUP BY n.ntf, p.psb, n.kind, n.subject, p.endpoint, p.p256dh, p.auth "
            f"HAVING count(f.id) < $3 AND (count(f.id) = 0 OR max(f.ts) <= $4) "
            f"ORDER BY n.ntf, p.psb LIMIT $5",
            list(PAGES),
            now - FRESH_MS,
            MAX_ATTEMPTS,
            now - RETRY_MS,
            limit,
        )
        return [
            Due(
                str(r["ntf"]),
                str(r["psb"]),
                str(r["kind"]),
                str(r["subject"]),
                str(r["endpoint"]),
                str(r["p256dh"]),
                str(r["auth"]),
                int(r["attempts"]),
            )
            for r in rows
        ]

    async def record(self, ntf: str, psb: str, kind: str, ts: int, detail: dict[str, Any]) -> None:
        """One push attempt; a browser gone is also ended, in one transaction."""
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute(
                f"INSERT INTO {s}.push_events (ntf, psb, kind, ts, detail) "
                f"VALUES ($1, $2, $3, $4, $5::jsonb)",
                ntf,
                psb,
                kind,
                ts,
                json.dumps(detail, sort_keys=True),
            )
            if kind == "gone":
                await self._end(conn, psb, "gone", ts)

    async def for_notice(self, ntf: str) -> list[dict[str, Any]]:
        """Each push attempt of one notice, oldest first."""
        rows = await self._pool.fetch(
            f"SELECT psb, kind, ts, detail::text AS detail FROM {self._s}.push_events "
            f"WHERE ntf = $1 ORDER BY id",
            ntf,
        )
        return [{**dict(r), "detail": json.loads(r["detail"])} for r in rows]


class SettingsSource(Protocol):
    async def extensions(self) -> dict[str, Extension]: ...

    async def secrets(self) -> dict[tuple[str, str], MethodSecret]: ...


class Opener(Protocol):
    def open(self, secret: MethodSecret) -> str: ...


class KeySource(Protocol):
    async def keys(self) -> VapidKeys | None: ...


@dataclass(frozen=True, slots=True)
class SettingsKeys:
    """The firm's key pair in force: the `push` extension switched on with
    its public key, and its private key approved (rules AC14, AC16). None
    while either is missing, or if they do not match."""

    settings: SettingsSource
    vault: Opener

    async def keys(self) -> VapidKeys | None:
        ext = (await self.settings.extensions()).get("push")
        if ext is None or not ext.enabled:
            return None
        sealed = (await self.settings.secrets()).get((secret_owner("push"), "private_key"))
        if sealed is None:
            return None
        try:
            return key_pair(ext.public_id, self.vault.open(sealed))
        except Exception as exc:  # no secrets key, or a pair that does not match
            log.warning("push key pair unusable: %s", type(exc).__name__)
            return None


@dataclass(frozen=True, slots=True)
class HttpPushSender:
    """POSTs to the browsers' push services, only to their addresses, and
    follows no redirect."""

    client: httpx.AsyncClient
    timeout_s: float = 10.0
    name: str = "webpush"

    async def send(self, req: Request) -> int:
        if not endpoint_allowed(req.endpoint):
            raise PushError("not a push service address")
        response = await self.client.post(
            req.endpoint,
            content=req.body,
            headers=dict(req.headers),
            timeout=self.timeout_s,
            follow_redirects=False,
        )
        return int(response.status_code)


def fresh_salt() -> bytes:
    return os.urandom(16)


def fresh_key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


class Pushes:
    def __init__(
        self,
        store: PushStore,
        keys: KeySource,
        sender: PushSender,
        subject: str | None,
        salt: Callable[[], bytes] = fresh_salt,
        server_key: Callable[[], ec.EllipticCurvePrivateKey] = fresh_key,
    ) -> None:
        """`subject`: the VAPID contact (`webpush.subject_from`); None keeps
        push off. `salt` and `server_key` are fresh per message (RFC 8291)."""
        self._store = store
        self._keys = keys
        self._sender = sender
        self._subject = subject
        self._salt = salt
        self._server_key = server_key

    @property
    def store(self) -> PushStore:
        return self._store

    async def public_key(self) -> str | None:
        """The key a browser subscribes with; None while push is off."""
        if self._subject is None:
            return None
        keys = await self._keys.keys()
        return None if keys is None else keys.public_key

    async def advance(self, ts: int) -> int:
        """Push what is due; returns how many were sent. Off: nothing is
        read, sent or recorded."""
        if self._subject is None:
            return 0
        keys = await self._keys.keys()
        if keys is None:
            return 0
        sent = 0
        for d in await self._store.due(ts):
            detail: dict[str, Any] = {"sender": self._sender.name, "attempt": d.attempts + 1}
            try:
                req = request(
                    Subscription(d.endpoint, d.p256dh, d.auth),
                    message(d.subject, PUSH_LINE, PAGES[d.kind]),
                    keys,
                    self._subject,
                    ts // 1000,
                    self._salt(),
                    self._server_key(),
                    "high" if d.kind in URGENT else "normal",
                )
                status = await self._sender.send(req)
            except Exception as exc:
                log.warning("push %s to %s failed: %s", d.ntf, d.psb, type(exc).__name__)
                await self._store.record(
                    d.ntf, d.psb, "failed", ts, {**detail, "error": type(exc).__name__}
                )
                continue
            kind = outcome(status)
            await self._store.record(d.ntf, d.psb, kind, ts, {**detail, "status": status})
            sent += kind == "sent"
        return sent
