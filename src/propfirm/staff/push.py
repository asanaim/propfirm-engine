"""Browser notifications for staff (rule AC12; D-15.43).

The Office's own notifications (`notifications`, the bell) are also pushed
to each browser a staff login has turned them on in. A notification goes
to a browser only while it reaches that login (its permission, or addressed
to the member), is open and not acknowledged by them, was written after the
browser was turned on, and is at most `FRESH_MS` old. Whom it reaches is
worked out when it is pushed, from the directory as it stands then, so a
leaver, or someone whose permission was withdrawn, gets nothing more. Only
logins in the staff directory get pushes: a login known only by its
sign-in role (the fallback while the directory is filled) has no record
here to end when it leaves, so it is never offered them.

The title is the notification's own title; the text is one fixed line, and
a tap opens the Office. Push is an extra channel, never the record: the
bell and the emails are unchanged. Every push is kept (`push_events`);
a browser that withdrew is ended. Nothing is sent until the firm's key
pair is in force, the same pair as the portal's (`customers.push`).
"""

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import asyncpg
from cryptography.hazmat.primitives.asymmetric import ec

from propfirm.customers.push import (
    FRESH_MS,
    MAX_ATTEMPTS,
    MAX_BROWSERS,
    RETRY_MS,
    KeySource,
    PushRefused,
    fresh_key,
    fresh_salt,
)
from propfirm.customers.webpush import (
    PushSender,
    Subscription,
    VapidKeys,
    message,
    outcome,
    request,
)
from propfirm.pgschema import check_schema
from propfirm.staff.desk import reaches
from propfirm.staff.model import Access

log = logging.getLogger(__name__)

STAFF_LINE = "Open the Office for the details."
OFFICE_PAGE = "/"
PAGE = 200  # due rows read at a time

AccessOf = Callable[[str, int], Awaitable[Access]]


@dataclass(frozen=True, slots=True)
class StaffDue:
    """One notification to push to one browser."""

    notification: int
    psb: int
    subject: str  # the login the browser belongs to
    audience: str
    title: str
    urgent: bool
    endpoint: str
    p256dh: str
    auth: str
    attempts: int  # failed so far


class StaffPushStore:
    def __init__(self, pool: asyncpg.Pool, schema: str) -> None:
        self._pool = pool
        self._s = check_schema(schema)

    async def subscribe(self, subject: str, sub: Subscription, ts: int) -> int:
        """Turn push on for one browser of one login; returns its number.
        The same browser again keeps it (new keys replace it); a browser
        another login had turned on moves to this one."""
        sub.check()
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", sub.endpoint)
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", f"push:{subject}")
            same = await conn.fetch(
                f"SELECT p.psb, p.subject, p.p256dh, p.auth FROM {s}.push_subscriptions p "
                f"WHERE p.endpoint = $1 AND NOT EXISTS (SELECT 1 FROM "
                f"{s}.push_subscription_ends e WHERE e.psb = p.psb) ORDER BY p.psb",
                sub.endpoint,
            )
            for row in same:
                if row["subject"] == subject and (row["p256dh"], row["auth"]) == (
                    sub.p256dh,
                    sub.auth,
                ):
                    return int(row["psb"])
                reason = "replaced" if row["subject"] == subject else "moved"
                await self._end(conn, int(row["psb"]), reason, ts)
            active = await conn.fetchval(
                f"SELECT count(*) FROM {s}.push_subscriptions p WHERE p.subject = $1 "
                f"AND NOT EXISTS (SELECT 1 FROM {s}.push_subscription_ends e "
                f"WHERE e.psb = p.psb)",
                subject,
            )
            if active >= MAX_BROWSERS:
                raise PushRefused(
                    "too_many",
                    f"notifications are on in {MAX_BROWSERS} browsers already; turn one off first",
                )
            psb: int = await conn.fetchval(
                f"INSERT INTO {s}.push_subscriptions (subject, endpoint, p256dh, auth, "
                f"created_at) VALUES ($1, $2, $3, $4, $5) RETURNING psb",
                subject,
                sub.endpoint,
                sub.p256dh,
                sub.auth,
                ts,
            )
            return psb

    async def end(self, subject: str, endpoint: str, ts: int) -> bool:
        """Turn push off for one browser of the login; False if it was not on."""
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", endpoint)
            rows = await conn.fetch(
                f"SELECT p.psb FROM {s}.push_subscriptions p WHERE p.subject = $1 "
                f"AND p.endpoint = $2 AND NOT EXISTS (SELECT 1 FROM "
                f"{s}.push_subscription_ends e WHERE e.psb = p.psb)",
                subject,
                endpoint,
            )
            for row in rows:
                await self._end(conn, int(row["psb"]), "member", ts)
            return bool(rows)

    async def _end(self, conn: Any, psb: int, reason: str, ts: int) -> None:
        await conn.execute(
            f"INSERT INTO {self._s}.push_subscription_ends (psb, reason, ended_at) "
            f"VALUES ($1, $2, $3) ON CONFLICT (psb) DO NOTHING",
            psb,
            reason,
            ts,
        )

    async def count(self, subject: str) -> int:
        """Browsers the login has push turned on in."""
        s = self._s
        value = await self._pool.fetchval(
            f"SELECT count(*) FROM {s}.push_subscriptions p WHERE p.subject = $1 "
            f"AND NOT EXISTS (SELECT 1 FROM {s}.push_subscription_ends e WHERE e.psb = p.psb)",
            subject,
        )
        return int(value)

    async def due(
        self, now: int, after: tuple[int, int] = (0, 0), limit: int = 200
    ) -> list[StaffDue]:
        """Each open notification, at most `FRESH_MS` old, not acknowledged
        by the browser's login, for each browser turned on before it was
        written, not yet sent nor refused for good, and not failed in the
        last `RETRY_MS` nor `MAX_ATTEMPTS` times; in (notification, browser)
        order, after `after`. Whom it reaches is for the caller
        (`StaffPushes`), which pages on past the rows it skips."""
        s = self._s
        rows = await self._pool.fetch(
            f"SELECT n.id AS notification, p.psb, p.subject, n.audience, n.title, n.urgent, "
            f"p.endpoint, p.p256dh, p.auth, count(f.id) AS attempts "
            f"FROM {s}.notifications n JOIN {s}.push_subscriptions p ON p.created_at <= n.ts "
            f"LEFT JOIN {s}.push_events f ON f.notification = n.id AND f.psb = p.psb "
            f"AND f.kind = 'failed' "
            f"WHERE n.ts >= $1 AND (n.id, p.psb) > ($5, $6) "
            f"AND NOT EXISTS (SELECT 1 FROM {s}.notification_closes c "
            f"WHERE c.notification = n.id) "
            f"AND NOT EXISTS (SELECT 1 FROM {s}.notification_acks a "
            f"WHERE a.notification = n.id AND a.subject = p.subject) "
            f"AND NOT EXISTS (SELECT 1 FROM {s}.push_subscription_ends e WHERE e.psb = p.psb) "
            f"AND NOT EXISTS (SELECT 1 FROM {s}.push_events d WHERE d.notification = n.id "
            f"AND d.psb = p.psb AND d.kind IN ('sent', 'gone')) "
            f"GROUP BY n.id, p.psb "
            f"HAVING count(f.id) < $2 AND (count(f.id) = 0 OR max(f.ts) <= $3) "
            f"ORDER BY n.id, p.psb LIMIT $4",
            now - FRESH_MS,
            MAX_ATTEMPTS,
            now - RETRY_MS,
            limit,
            after[0],
            after[1],
        )
        return [
            StaffDue(
                r["notification"],
                r["psb"],
                r["subject"],
                r["audience"],
                r["title"],
                r["urgent"],
                r["endpoint"],
                r["p256dh"],
                r["auth"],
                r["attempts"],
            )
            for r in rows
        ]

    async def record(
        self, notification: int, psb: int, kind: str, ts: int, detail: dict[str, Any]
    ) -> None:
        """One push attempt; a browser gone is also ended, in one transaction."""
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute(
                f"INSERT INTO {s}.push_events (notification, psb, kind, ts, detail) "
                f"VALUES ($1, $2, $3, $4, $5::jsonb)",
                notification,
                psb,
                kind,
                ts,
                json.dumps(detail, sort_keys=True),
            )
            if kind == "gone":
                await self._end(conn, psb, "gone", ts)

    async def for_notification(self, notification: int) -> list[dict[str, Any]]:
        """Each push attempt of one notification, oldest first."""
        rows = await self._pool.fetch(
            f"SELECT psb, kind, ts, detail::text AS detail FROM {self._s}.push_events "
            f"WHERE notification = $1 ORDER BY id",
            notification,
        )
        return [{**dict(r), "detail": json.loads(r["detail"])} for r in rows]


class StaffPushes:
    def __init__(
        self,
        store: StaffPushStore,
        keys: KeySource,
        sender: PushSender,
        subject: str | None,
        access_of: AccessOf,
        salt: Callable[[], bytes] = fresh_salt,
        server_key: Callable[[], ec.EllipticCurvePrivateKey] = fresh_key,
    ) -> None:
        """`subject`: the VAPID contact; None keeps push off. `access_of`:
        a login's staff access now (the directory)."""
        self._store = store
        self._keys = keys
        self._sender = sender
        self._subject = subject
        self._access_of = access_of
        self._salt = salt
        self._server_key = server_key

    @property
    def store(self) -> StaffPushStore:
        return self._store

    async def public_key(self) -> str | None:
        """The key a browser subscribes with; None while push is off."""
        if self._subject is None:
            return None
        keys = await self._keys.keys()
        return None if keys is None else keys.public_key

    async def advance(self, ts: int) -> int:
        """Push what is due to whom it reaches now; returns how many were
        sent. Off: nothing is read, sent or recorded."""
        if self._subject is None:
            return 0
        keys = await self._keys.keys()
        if keys is None:
            return 0
        sent = 0
        access: dict[str, Access] = {}
        after = (0, 0)
        while True:
            page = await self._store.due(ts, after, PAGE)
            for d in page:
                sent += await self._push(d, ts, keys, self._subject, access)
            if len(page) < PAGE:
                return sent
            after = (page[-1].notification, page[-1].psb)

    async def _push(
        self, d: StaffDue, ts: int, keys: VapidKeys, subject: str, access: dict[str, Access]
    ) -> int:
        """One due row; 1 if it was sent."""
        if d.subject not in access:
            access[d.subject] = await self._access_of(d.subject, ts)
        who = access[d.subject]
        if who.source != "directory" or who.tier is None or not reaches(d.audience, who):
            return 0  # not theirs (now): nothing sent, nothing kept
        detail: dict[str, Any] = {"sender": self._sender.name, "attempt": d.attempts + 1}
        try:
            req = request(
                Subscription(d.endpoint, d.p256dh, d.auth),
                message(d.title, STAFF_LINE, OFFICE_PAGE),
                keys,
                subject,
                ts // 1000,
                self._salt(),
                self._server_key(),
                "high" if d.urgent else "normal",
            )
            status = await self._sender.send(req)
        except Exception as exc:
            log.warning("staff push %s to %s failed: %s", d.notification, d.psb, type(exc).__name__)
            await self._store.record(
                d.notification, d.psb, "failed", ts, {**detail, "error": type(exc).__name__}
            )
            return 0
        kind = outcome(status)
        await self._store.record(d.notification, d.psb, kind, ts, {**detail, "status": status})
        return int(kind == "sent")
