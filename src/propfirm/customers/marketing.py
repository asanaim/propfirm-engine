"""Marketing messages as a channel of their own, with a consent record
(build plan section 11, line 3; rule AC25; D-15.54).

A marketing message is a short title, a few lines of text and one portal
page to open. It is never one of the account, payout or security notices:
it has its own kinds in the outbox and its own switches.

Channels, each with the trader's choice kept as an append-only record
(latest wins) beside the exact wording they saw:
- `notice`: shown on the portal's home page while it is fresh
  (`keep_days`). On unless the trader turns it off (`notice_default`).
- `push`: a browser notification, in the browsers the trader turned
  notifications on in. On unless the trader turns it off (`push_default`).
  Nothing is pushed while push is off (no key pair in force, D-15.42).
- `email`: off for every trader until they turn it on themselves, and
  sent only while the operator's switch (`email`) is on. The switch stays
  off (owner decision, 14 Nov 2026: emails only for serious matters); the
  record exists so email can be switched on later without new code.

Sending is publishing, so a message is a decision under the two person
rule (AC00), like a newsletter campaign: one staff member with settings
rights proposes it, a different one approves or rejects it, its maker may
cancel it before then. On approval the outbox gets one push row for each
trader whose push choice is on and who has a browser turned on, and,
while the email switch is on, one email row for each trader who chose
email. No reward, price or outside link can be put in a message: the link
is one of the portal's own pages (`LINKS`).

Every step is an append-only record: messages, their events, the choices.
"""

import hashlib
from dataclasses import dataclass
from typing import Any, Protocol

import asyncpg

from propfirm.customers.drafts import unfinished
from propfirm.customers.notifications import Notice, insert_notice
from propfirm.pgschema import check_schema

CHANNELS = ("notice", "push", "email")
STATES = ("proposed", "approved", "rejected", "cancelled")
DAY_MS = 86_400_000
TITLE_MIN, TITLE_MAX = 3, 80
BODY_MIN, BODY_MAX = 10, 600
# the portal pages a message may open; a message never links outside
LINKS = ("/", "/shop", "/accounts", "/news", "/tools", "/analysis", "/leaderboard", "/partner")
# what the trader agrees to, per channel; the version kept with each choice
WORDING = {
    "notice": "Show me pipridge offers and news as notices in the portal.",
    "push": "Send me pipridge offers and news as notifications in the browsers "
    "where I turned notifications on.",
    "email": "Email me pipridge offers and news. I can turn this off at any time.",
}
WORDING_VERSION = hashlib.sha256(
    "\n".join(f"{c}: {WORDING[c]}" for c in CHANNELS).encode()
).hexdigest()[:12]
EMAIL_FOOTER = (
    "\n\n--\nYou get this because you chose pipridge offers and news by email. "
    "Turn it off on the profile page of the portal: {portal}/profile"
)


class MarketingRefused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class PolicySource(Protocol):
    async def current(self) -> Any: ...


def wanted(channel: str, latest: bool | None, policy: Any) -> bool:
    """The trader's choice for a channel: their latest record, else the
    default (`policy` is the `[marketing]` section). Email is never on by
    default."""
    if channel not in CHANNELS:
        raise ValueError(f"unknown channel {channel!r}")
    if latest is not None:
        return latest
    if channel == "notice":
        return bool(policy.notice_default)
    if channel == "push":
        return bool(policy.push_default)
    return False


def check_message(title: str, body: str, link: str) -> None:
    """Refuse a message that is unfinished, the wrong size or links
    anywhere but the portal's own pages."""
    if unfinished(title) or unfinished(body):
        raise MarketingRefused("unfinished", "write the sections marked [[ ]] before proposing it")
    if not TITLE_MIN <= len(title.strip()) <= TITLE_MAX:
        raise MarketingRefused("title", f"the title: {TITLE_MIN} to {TITLE_MAX} characters")
    if not BODY_MIN <= len(body.strip()) <= BODY_MAX:
        raise MarketingRefused("body", f"the text: {BODY_MIN} to {BODY_MAX} characters")
    if link not in LINKS:
        raise MarketingRefused("link", "the link: one of the portal's own pages")
    if "http://" in body.lower() or "https://" in body.lower() or "www." in body.lower():
        raise MarketingRefused("link", "no web address in the text; pick the page to open")


@dataclass(frozen=True, slots=True)
class Message:
    id: int
    title: str
    body: str
    link: str
    created_by: str
    created_at: int
    state: str  # proposed, approved, rejected, cancelled
    decided_by: str | None
    decided_at: int | None
    reason: str | None
    pushed: int  # outbox rows written for browsers at approval
    emailed: int  # outbox rows written for emails at approval

    def view(self) -> dict[str, Any]:
        """What the portal shows of an approved message."""
        return {
            "id": self.id,
            "title": self.title,
            "body": self.body,
            "link": self.link,
            "at": self.decided_at,
        }


class Marketing:
    def __init__(
        self, pool: asyncpg.Pool, schema: str, policy: PolicySource, portal_url: str | None = None
    ) -> None:
        """The customers schema must be migrated (CustomerStore.open)."""
        self._pool = pool
        self._s = check_schema(schema)
        self._policy = policy
        self._portal = (portal_url or "").rstrip("/")

    async def _section(self) -> Any:
        return (await self._policy.current()).marketing

    # --- the trader's choices -----------------------------------------------------------

    async def choices(self, cif: str) -> dict[str, bool]:
        """Each channel's choice now (the latest record, else the default)."""
        policy = await self._section()
        rows = await self._pool.fetch(
            f"SELECT DISTINCT ON (channel) channel, wanted FROM {self._s}.marketing_choices "
            f"WHERE cif = $1 ORDER BY channel, id DESC",
            cif,
        )
        latest = {str(r["channel"]): bool(r["wanted"]) for r in rows}
        return {c: wanted(c, latest.get(c), policy) for c in CHANNELS}

    async def choose(self, cif: str, channel: str, on: bool, version: str, now: int) -> bool:
        """Record a choice with the wording version the trader saw; nothing
        is written when it does not change. Turning a channel off is always
        taken; turning one on is refused while messages are off, and email
        while the operator's email switch is off."""
        if channel not in CHANNELS:
            raise MarketingRefused("channel", "the channel: notice, push or email")
        if version != WORDING_VERSION:
            raise MarketingRefused("wording", "the wording changed; read it again and choose")
        policy = await self._section()
        if on and not policy.on:
            raise MarketingRefused("off", "marketing messages are switched off")
        if channel == "email" and on and not policy.email:
            raise MarketingRefused("email_off", "marketing emails are not offered")
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute(f"SELECT 1 FROM {s}.cif WHERE cif = $1 FOR UPDATE", cif)
            latest = await conn.fetchval(
                f"SELECT wanted FROM {s}.marketing_choices WHERE cif = $1 AND channel = $2 "
                f"ORDER BY id DESC LIMIT 1",
                cif,
                channel,
            )
            if wanted(channel, latest, policy) == on and latest is not None:
                return False
            await conn.execute(
                f"INSERT INTO {s}.marketing_choices (cif, channel, wanted, wording_version, ts) "
                f"VALUES ($1, $2, $3, $4, $5)",
                cif,
                channel,
                on,
                version,
                now,
            )
        return True

    async def history(self, cif: str) -> list[dict[str, Any]]:
        """Every choice the trader recorded, oldest first (the consent record)."""
        rows = await self._pool.fetch(
            f"SELECT channel, wanted, wording_version, ts FROM {self._s}.marketing_choices "
            f"WHERE cif = $1 ORDER BY id",
            cif,
        )
        return [dict(r) for r in rows]

    async def shown(self, cif: str, now: int) -> list[dict[str, Any]]:
        """The approved messages the portal shows the trader now, newest
        first: none while their notice choice is off or messages are off."""
        policy = await self._section()
        if not policy.on or not (await self.choices(cif))["notice"]:
            return []
        since = now - policy.keep_days * DAY_MS
        return [m.view() for m in await self.messages(approved_since=since)]

    # --- proposing and deciding ---------------------------------------------------------

    async def propose(self, title: str, body: str, link: str, by: str, now: int) -> int:
        policy = await self._section()
        if not policy.on:
            raise MarketingRefused("off", "marketing messages are switched off")
        check_message(title, body, link)
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            mid = await conn.fetchval(
                f"INSERT INTO {s}.marketing_messages (title, body, link, created_by, created_at) "
                f"VALUES ($1, $2, $3, $4, $5) RETURNING id",
                title.strip(),
                body.strip(),
                link,
                by,
                now,
            )
            await conn.execute(
                f"INSERT INTO {s}.marketing_events (message, kind, by_whom, at) "
                f"VALUES ($1, 'proposed', $2, $3)",
                mid,
                by,
                now,
            )
        return int(mid)

    async def decide(
        self, mid: int, kind: str, by: str, reason: str | None, now: int
    ) -> tuple[int, int]:
        """Approve, reject or cancel a proposed message; approving writes
        the outbox rows and returns (pushed, emailed)."""
        if kind not in ("approved", "rejected", "cancelled"):
            raise ValueError("unknown decision")
        policy = await self._section()
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                f"SELECT title, body, link, created_by FROM {s}.marketing_messages "
                f"WHERE id = $1 FOR UPDATE",
                mid,
            )
            if row is None:
                raise MarketingRefused("unknown", "no message by that number")
            state = await conn.fetchval(
                f"SELECT kind FROM {s}.marketing_events WHERE message = $1 "
                f"ORDER BY seq DESC LIMIT 1",
                mid,
            )
            if state != "proposed":
                raise MarketingRefused("decided", f"the message is already {state}")
            maker = str(row["created_by"])
            if kind == "cancelled" and by != maker:
                raise MarketingRefused("not_maker", "only its maker cancels a proposal")
            if kind != "cancelled" and by == maker:
                raise MarketingRefused(
                    "same_person", "a second person approves or rejects a message"
                )
            if kind == "approved" and not policy.on:
                raise MarketingRefused("off", "marketing messages are switched off")
            await conn.execute(
                f"INSERT INTO {s}.marketing_events (message, kind, by_whom, at, reason) "
                f"VALUES ($1, $2, $3, $4, $5)",
                mid,
                kind,
                by,
                now,
                reason,
            )
            if kind != "approved":
                return 0, 0
            title, body = str(row["title"]), str(row["body"])
            detail = {"message": mid, "link": str(row["link"])}
            pushed = 0
            for cif, email in await self._audience(conn, "push", policy):
                notice = Notice("marketing", email, title, body)
                await insert_notice(conn, s, cif, notice, now, detail)
                pushed += 1
            emailed = 0
            if policy.email:
                text = body + EMAIL_FOOTER.format(portal=self._portal)
                for cif, email in await self._audience(conn, "email", policy):
                    notice = Notice("marketing_email", email, title, text)
                    await insert_notice(conn, s, cif, notice, now, detail)
                    emailed += 1
        return pushed, emailed

    async def _audience(self, conn: Any, channel: str, policy: Any) -> list[tuple[str, str]]:
        """(cif, email) of each registered, not erased trader whose choice
        for the channel is on; for push, only those with a browser on."""
        s = self._s
        default = wanted(channel, None, policy)
        rows = await conn.fetch(
            f"SELECT c.cif, c.email FROM {s}.cif c "
            f"WHERE c.status = 'registered' AND c.subject NOT LIKE 'erased:%' "
            f"AND coalesce((SELECT m.wanted FROM {s}.marketing_choices m "
            f"WHERE m.cif = c.cif AND m.channel = $1 ORDER BY m.id DESC LIMIT 1), $2) "
            # push goes only to traders with a browser subscribed and not ended
            f"AND (NOT $3 OR EXISTS (SELECT 1 FROM {s}.push_subscriptions p "
            f"WHERE p.cif = c.cif AND p.endpoint <> 'erased' AND NOT EXISTS ("
            f"SELECT 1 FROM {s}.push_subscription_ends e WHERE e.psb = p.psb))) "
            f"ORDER BY c.cif",
            channel,
            default,
            channel == "push",
        )
        return [(str(r["cif"]), str(r["email"])) for r in rows]

    # --- reading ------------------------------------------------------------------------

    async def messages(self, approved_since: int | None = None) -> list[Message]:
        """Every message with its decision, newest first; with
        `approved_since`, only those approved at or after it."""
        s = self._s
        rows = await self._pool.fetch(
            f"SELECT m.id, m.title, m.body, m.link, m.created_by, m.created_at, "
            f"e.kind AS state, e.by_whom, e.at AS decided_at, e.reason, "
            f"(SELECT count(*) FROM {s}.notifications n WHERE n.kind = 'marketing' "
            f" AND n.detail->>'message' = m.id::text) AS pushed, "
            f"(SELECT count(*) FROM {s}.notifications n WHERE n.kind = 'marketing_email' "
            f" AND n.detail->>'message' = m.id::text) AS emailed "
            f"FROM {s}.marketing_messages m JOIN LATERAL (SELECT kind, by_whom, at, reason "
            f"FROM {s}.marketing_events WHERE message = m.id ORDER BY seq DESC LIMIT 1) e ON true "
            f"WHERE $1::bigint IS NULL OR (e.kind = 'approved' AND e.at >= $1::bigint) "
            f"ORDER BY m.id DESC",
            approved_since,
        )
        return [
            Message(
                int(r["id"]),
                str(r["title"]),
                str(r["body"]),
                str(r["link"]),
                str(r["created_by"]),
                int(r["created_at"]),
                str(r["state"]),
                None if r["state"] == "proposed" else str(r["by_whom"]),
                None if r["state"] == "proposed" else int(r["decided_at"]),
                r["reason"],
                int(r["pushed"]),
                int(r["emailed"]),
            )
            for r in rows
        ]
