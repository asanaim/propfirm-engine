"""Support tickets, disputes and appeals (rule AC21; D-13.13, D-15.7).

A trader opens a ticket (TKT) in the portal with a category, a subject, a
message and up to three files (PNG, JPEG or PDF, 4 MiB each), optionally
naming one of their accounts (ACC) or payouts (PO). Staff and trader
reply in one thread. The status is derived from the records, never
stored: closed (its last close or reopen was a close), answered (the last
message is the firm's) or pending (the last message is the trader's).
Every message, file and step is an append-only record.

Disputes: a breach (`breach_dispute`, the account is breached) or a
denied payout (`payout_dispute`) is disputed within `[support]
dispute_days` (a breach: from the end of the account's last trading day,
the nearest the records place it; a payout: from its denial), once per
breach or payout. A specialist of the desk that made the call (risk for
a breach, payouts for a payout) decides: upheld (the firm's call
stands), reversed or goodwill (a free retake or a discount). The trader
may appeal once within `[support] appeal_days`; a team lead of that desk
who did not make the first decision decides the appeal, and that
decision is final and closes the ticket. A decision records the outcome;
a reversal or a remedy is then carried out through the approval flows
that change balances and states (outline M25), never by support.

Attachments are checked by their first bytes, not their names, stored
with their SHA-256, and served only as downloads. An erasure (D-15.5)
overwrites subjects, messages and file contents; hashes and sizes stay.
"""

import base64
import binascii
import hashlib
import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol, get_args

import asyncpg

from propfirm.customers.notifications import insert_notice, ticket_notice
from propfirm.pgschema import check_schema

DAY_MS = 86_400_000
Category = Literal[
    "general",
    "billing",
    "technical",
    "rules",
    "kyc",
    "payout",
    "access",
    "complaint",
    "breach_dispute",
    "payout_dispute",
]
CATEGORIES: tuple[str, ...] = get_args(Category)
DISPUTES = {"breach_dispute": "breach", "payout_dispute": "payout"}
DisputeOutcome = Literal["upheld", "reversed", "goodwill"]
OUTCOMES: tuple[str, ...] = get_args(DisputeOutcome)
SUBJECT_MIN, SUBJECT_MAX = 3, 120
BODY_MAX = 5000
FILE_MAX = 4 * 1024 * 1024
FILES_PER_MESSAGE = 3
FILES_PER_TICKET = 20
# what a file is, from its first bytes
SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "image/png", ".png"),
    (b"\xff\xd8\xff", "image/jpeg", ".jpg"),
    (b"%PDF-", "application/pdf", ".pdf"),
)
_UNSAFE = re.compile(r"[^A-Za-z0-9._ -]+")
FIRM = "pipridge support"  # how a trader sees an employee's message


class TicketRefused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class Settings(Protocol):
    async def current(self) -> Any: ...

    async def notices(self) -> Any: ...


class LiveAccounts(Protocol):
    async def account(self, account_id: str) -> dict[str, Any] | None: ...


@dataclass(frozen=True, slots=True)
class Upload:
    name: str
    mime: str
    content: bytes


def check_file(name: str, data: str) -> Upload:
    """A file as sent (base64), checked by its first bytes; its name made
    safe and given the extension of what it is."""
    try:
        content = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise TicketRefused("file", "a file did not arrive whole; attach it again") from exc
    if not content:
        raise TicketRefused("file", "a file is empty")
    if len(content) > FILE_MAX:
        raise TicketRefused("file", "a file is larger than 4 MB")
    kind = next(((m, e) for magic, m, e in SIGNATURES if content.startswith(magic)), None)
    if kind is None:
        raise TicketRefused("file", "attach PNG, JPEG or PDF files only")
    mime, ext = kind
    safe = _UNSAFE.sub("_", name).strip(" ._")[:80] or "file"
    stem = safe.rsplit(".", 1)[0] if "." in safe else safe
    return Upload(f"{stem or 'file'}{ext}", mime, content)


def ticket_status(lifecycle: str | None, last_from_staff: bool) -> str:
    """closed, answered (the firm wrote last) or pending (the trader did)."""
    if lifecycle == "closed":
        return "closed"
    return "answered" if last_from_staff else "pending"


def dispute_stage(category: str, steps: Sequence[str]) -> str | None:
    """Where a dispute stands, from its decision steps in order: open,
    decided, appealed, final. None: not a dispute."""
    if category not in DISPUTES:
        return None
    if "appeal_decided" in steps:
        return "final"
    if "appealed" in steps:
        return "appealed"
    return "decided" if "decided" in steps else "open"


def _clean(text: str, longest: int, what: str) -> str:
    body = text.strip()
    if not body:
        raise TicketRefused("empty", f"write the {what}")
    if len(body) > longest:
        raise TicketRefused("long", f"the {what} is longer than {longest} characters")
    return body


_SUMMARY = (
    "SELECT t.tkt, t.cif, t.category, t.subject, t.acc, t.po, t.created_at, "
    "(SELECT e.kind FROM {s}.ticket_events e WHERE e.tkt = t.tkt "
    "AND e.kind IN ('closed', 'reopened') ORDER BY e.id DESC LIMIT 1) AS lifecycle, "
    "(SELECT m.staff IS NOT NULL FROM {s}.ticket_messages m WHERE m.tkt = t.tkt "
    "ORDER BY m.id DESC LIMIT 1) AS last_staff, "
    "(SELECT max(m.at) FROM {s}.ticket_messages m WHERE m.tkt = t.tkt) AS last_at, "
    "(SELECT e.actor FROM {s}.ticket_events e WHERE e.tkt = t.tkt AND e.kind = 'taken' "
    "ORDER BY e.id DESC LIMIT 1) AS assignee, "
    "(SELECT coalesce(array_agg(e.kind ORDER BY e.id), '{{}}') FROM {s}.ticket_events e "
    "WHERE e.tkt = t.tkt AND e.kind IN ('decided', 'appealed', 'appeal_decided')) AS steps "
    "FROM {s}.tickets t"
)


def like_contains(text: str) -> str:
    """A LIKE pattern (escape character backslash) that matches `text`
    anywhere, in lower case; the wildcards % and _ in `text` match only
    themselves."""
    escaped = text.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _summary(r: Any, staff: bool) -> dict[str, Any]:
    out = {
        "tkt": r["tkt"],
        "category": r["category"],
        "subject": r["subject"],
        "acc": r["acc"],
        "po": r["po"],
        "created_at": r["created_at"],
        "last_at": r["last_at"],
        "status": ticket_status(r["lifecycle"], bool(r["last_staff"])),
        "dispute": dispute_stage(r["category"], list(r["steps"])),
    }
    if staff:
        out |= {"cif": r["cif"], "assignee": r["assignee"]}
    return out


def _author(employee: str | None, cif: str, staff: bool) -> str:
    """Who wrote a message, as the reader sees it: staff see the employee's
    login or the CIF; a trader sees the firm or themselves."""
    if employee is None:
        return cif if staff else "you"
    return employee if staff else FIRM


class Support:
    def __init__(
        self, pool: asyncpg.Pool, schema: str, settings: Settings, live: LiveAccounts
    ) -> None:
        self._pool = pool
        self._s = check_schema(schema)
        self._settings = settings
        self._live = live
        self._summary = _SUMMARY.format(s=self._s)

    async def _policy(self) -> Any:
        return (await self._settings.current()).support

    # --- disputes: what may be disputed now ------------------------------------------

    async def _breach_deadline(self, acc: str, created_at: int, days: int) -> int | None:
        """When a breach of `acc` may no longer be disputed; None: not breached."""
        view = await self._live.account(acc)
        if view is None or view.get("status") != "breached":
            return None
        traded = [*view.get("trading_day_ids", []), *(d for d, _ in view.get("day_pnl", []))]
        ended = max(traded) + DAY_MS if traded else created_at
        return int(ended + days * DAY_MS)

    async def disputable(self, cif: str, now: int) -> list[dict[str, Any]]:
        """Breaches and denied payouts the trader may still dispute."""
        s, days = self._s, (await self._policy()).dispute_days
        out: list[dict[str, Any]] = []
        for r in await self._pool.fetch(
            f"SELECT a.acc, a.created_at FROM {s}.accounts a WHERE a.cif = $1 AND NOT EXISTS "
            f"(SELECT 1 FROM {s}.tickets t WHERE t.acc = a.acc "
            f"AND t.category = 'breach_dispute') ORDER BY a.acc",
            cif,
        ):
            until = await self._breach_deadline(r["acc"], r["created_at"], days)
            if until is not None and now < until:
                out.append({"category": "breach_dispute", "acc": r["acc"], "until": until})
        for r in await self._pool.fetch(
            f"SELECT p.po, p.acc, (SELECT max(e.ts) FROM {s}.payout_events e "
            f"WHERE e.po = p.po AND e.kind = 'denied') AS denied_at FROM {s}.payouts p "
            f"WHERE p.cif = $1 AND p.status = 'denied' AND NOT EXISTS "
            f"(SELECT 1 FROM {s}.tickets t WHERE t.po = p.po "
            f"AND t.category = 'payout_dispute') ORDER BY p.po",
            cif,
        ):
            until = int(r["denied_at"] + days * DAY_MS)
            if now < until:
                out.append(
                    {"category": "payout_dispute", "acc": r["acc"], "po": r["po"], "until": until}
                )
        return out

    # --- the trader ------------------------------------------------------------------

    async def open(
        self,
        cif: str,
        category: str,
        subject: str,
        body: str,
        files: Sequence[Upload],
        now: int,
        acc: str | None = None,
        po: str | None = None,
    ) -> str:
        if category not in CATEGORIES:
            raise TicketRefused("category", "choose a category")
        topic = " ".join(subject.split())
        if not SUBJECT_MIN <= len(topic) <= SUBJECT_MAX:
            raise TicketRefused(
                "subject", f"a subject of {SUBJECT_MIN} to {SUBJECT_MAX} characters, please"
            )
        text = _clean(body, BODY_MAX, "message")
        if len(files) > FILES_PER_MESSAGE:
            raise TicketRefused("files", f"at most {FILES_PER_MESSAGE} files a message")
        policy = await self._policy()
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", f"ticket:{cif}")
            if category == "breach_dispute" and acc is None:
                raise TicketRefused("target", "choose the breached account")
            if category == "payout_dispute" and po is None:
                raise TicketRefused("target", "choose the denied payout")
            if po is not None:
                row = await conn.fetchrow(
                    f"SELECT acc, status FROM {s}.payouts WHERE po = $1 AND cif = $2", po, cif
                )
                if row is None:
                    raise TicketRefused("unknown", "no payout of yours by that number")
                if acc is not None and acc != row["acc"]:
                    raise TicketRefused("target", "that payout is from another account")
                acc = str(row["acc"])
            if acc is not None and not await conn.fetchval(
                f"SELECT 1 FROM {s}.accounts WHERE acc = $1 AND cif = $2", acc, cif
            ):
                raise TicketRefused("unknown", "no account of yours by that number")
            if category in DISPUTES:
                await self._may_dispute(conn, cif, category, acc, po, now, policy.dispute_days)
            opened = await conn.fetchval(
                f"SELECT count(*) FROM ({self._summary} WHERE t.cif = $1) x "
                f"WHERE x.lifecycle IS DISTINCT FROM 'closed'",
                cif,
            )
            if opened >= policy.open_tickets:
                raise TicketRefused(
                    "too_many", f"you have {opened} open tickets; close one to open another"
                )
            tkt = f"TKT{await conn.fetchval(f"SELECT nextval('{s}.tkt_seq')"):08d}"
            await conn.execute(
                f"INSERT INTO {s}.tickets (tkt, cif, category, subject, acc, po, created_at) "
                f"VALUES ($1, $2, $3, $4, $5, $6, $7)",
                tkt,
                cif,
                category,
                topic,
                acc,
                po,
                now,
            )
            await self._message(conn, tkt, cif, None, text, files, now)
            return tkt

    async def _may_dispute(
        self,
        conn: Any,
        cif: str,
        category: str,
        acc: str | None,
        po: str | None,
        now: int,
        days: int,
    ) -> None:
        s = self._s
        if category == "breach_dispute":
            assert acc is not None
            if await conn.fetchval(
                f"SELECT 1 FROM {s}.tickets WHERE acc = $1 AND category = 'breach_dispute'", acc
            ):
                raise TicketRefused("disputed", "this breach is disputed already")
            created = await conn.fetchval(
                f"SELECT created_at FROM {s}.accounts WHERE acc = $1", acc
            )
            until = await self._breach_deadline(acc, created, days)
            if until is None:
                raise TicketRefused("not_disputable", "that account is not breached")
        else:
            assert po is not None
            if await conn.fetchval(
                f"SELECT 1 FROM {s}.tickets WHERE po = $1 AND category = 'payout_dispute'", po
            ):
                raise TicketRefused("disputed", "this payout is disputed already")
            row = await conn.fetchrow(
                f"SELECT p.status, (SELECT max(e.ts) FROM {s}.payout_events e "
                f"WHERE e.po = p.po AND e.kind = 'denied') AS denied_at "
                f"FROM {s}.payouts p WHERE p.po = $1",
                po,
            )
            if row is None or row["status"] != "denied" or row["denied_at"] is None:
                raise TicketRefused("not_disputable", "that payout was not denied")
            until = int(row["denied_at"] + days * DAY_MS)
        if now >= until:
            raise TicketRefused("late", f"a dispute is raised within {days} days")

    async def _message(
        self,
        conn: Any,
        tkt: str,
        cif: str,
        staff: str | None,
        body: str,
        files: Sequence[Upload],
        now: int,
    ) -> int:
        s = self._s
        if len(files) > FILES_PER_MESSAGE:
            raise TicketRefused("files", f"at most {FILES_PER_MESSAGE} files a message")
        if files:
            held = await conn.fetchval(
                f"SELECT count(*) FROM {s}.ticket_files f JOIN {s}.ticket_messages m "
                f"ON m.id = f.message WHERE m.tkt = $1",
                tkt,
            )
            if held + len(files) > FILES_PER_TICKET:
                raise TicketRefused("files", f"a ticket holds at most {FILES_PER_TICKET} files")
        mid: int = await conn.fetchval(
            f"INSERT INTO {s}.ticket_messages (tkt, cif, staff, body, at) "
            f"VALUES ($1, $2, $3, $4, $5) RETURNING id",
            tkt,
            cif,
            staff,
            body,
            now,
        )
        for f in files:
            await conn.execute(
                f"INSERT INTO {s}.ticket_files (message, name, mime, size, sha256, content) "
                f"VALUES ($1, $2, $3, $4, $5, $6)",
                mid,
                f.name,
                f.mime,
                len(f.content),
                hashlib.sha256(f.content).hexdigest(),
                f.content,
            )
        return mid

    async def _locked(self, conn: Any, tkt: str) -> Any:
        row = await conn.fetchrow(
            f"{self._summary} WHERE t.tkt = $1",
            tkt,
        )
        if row is None:
            raise TicketRefused("unknown", "no ticket by that number")
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", f"ticket:{row['cif']}")
        # read again under the lock: another step may have landed meanwhile
        return await conn.fetchrow(f"{self._summary} WHERE t.tkt = $1", tkt)

    async def _event(
        self, conn: Any, tkt: str, kind: str, actor: str, now: int, detail: dict[str, Any]
    ) -> None:
        await conn.execute(
            f"INSERT INTO {self._s}.ticket_events (tkt, kind, actor, at, detail) "
            f"VALUES ($1, $2, $3, $4, $5::jsonb)",
            tkt,
            kind,
            actor,
            now,
            json.dumps(detail, sort_keys=True),
        )

    async def reply(
        self,
        tkt: str,
        body: str,
        files: Sequence[Upload],
        now: int,
        *,
        cif: str | None = None,
        staff: str | None = None,
    ) -> int:
        """A message from the ticket's trader (`cif`) or an employee (`staff`)."""
        assert (cif is None) != (staff is None)
        text = _clean(body, BODY_MAX, "message")
        async with self._pool.acquire() as conn, conn.transaction():
            row = await self._locked(conn, tkt)
            if cif is not None and row["cif"] != cif:
                raise TicketRefused("unknown", "no ticket of yours by that number")
            if row["lifecycle"] == "closed":
                raise TicketRefused("closed", "the ticket is closed; open a new one")
            mid = await self._message(conn, tkt, row["cif"], staff, text, files, now)
            if staff is not None:
                await self._notify(conn, row, "A new reply", now)
            return mid

    async def close(self, tkt: str, actor: str, now: int, *, cif: str | None = None) -> None:
        async with self._pool.acquire() as conn, conn.transaction():
            row = await self._locked(conn, tkt)
            if cif is not None and row["cif"] != cif:
                raise TicketRefused("unknown", "no ticket of yours by that number")
            if row["lifecycle"] == "closed":
                raise TicketRefused("closed", "the ticket is closed already")
            await self._event(conn, tkt, "closed", actor, now, {})

    async def reopen(self, tkt: str, actor: str, now: int) -> None:
        """An employee reopens a closed ticket (never a final dispute)."""
        async with self._pool.acquire() as conn, conn.transaction():
            row = await self._locked(conn, tkt)
            if row["lifecycle"] != "closed":
                raise TicketRefused("open", "the ticket is open")
            if dispute_stage(row["category"], list(row["steps"])) == "final":
                raise TicketRefused("final", "the appeal decision is final")
            await self._event(conn, tkt, "reopened", actor, now, {})

    async def take(self, tkt: str, actor: str, now: int) -> None:
        """An employee takes the ticket: it is theirs to answer."""
        async with self._pool.acquire() as conn, conn.transaction():
            row = await self._locked(conn, tkt)
            if row["assignee"] == actor:
                return
            await self._event(conn, tkt, "taken", actor, now, {})

    # --- decisions and the appeal ----------------------------------------------------

    async def decide(
        self,
        tkt: str,
        actor: str,
        outcome: str,
        rationale: str,
        now: int,
        may: Callable[[str], bool],
    ) -> str:
        """The dispute's decision, or the appeal's when it was appealed; the
        rationale goes to the trader. `may` says whether the actor holds a
        permission (`dispute.breach`, `appeal.payout` and so on), read with
        the ticket locked. Returns the dispute's new stage."""
        if outcome not in OUTCOMES:
            raise TicketRefused("outcome", "upheld, reversed or goodwill")
        text = _clean(rationale, BODY_MAX, "rationale")
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            row = await self._locked(conn, tkt)
            stage = dispute_stage(row["category"], list(row["steps"]))
            if stage is None:
                raise TicketRefused("not_dispute", "only a dispute is decided")
            if stage in ("decided", "final"):
                raise TicketRefused("decided", "decided already; the trader may appeal")
            desk = DISPUTES[row["category"]]
            needed = f"{'appeal' if stage == 'appealed' else 'dispute'}.{desk}"
            if not may(needed):
                raise TicketRefused("forbidden", needed)
            if stage == "appealed":
                first = await conn.fetchval(
                    f"SELECT actor FROM {s}.ticket_events WHERE tkt = $1 AND kind = 'decided' "
                    f"ORDER BY id LIMIT 1",
                    tkt,
                )
                if first == actor:
                    raise TicketRefused("same_person", "another reviewer decides the appeal")
            kind = "appeal_decided" if stage == "appealed" else "decided"
            await self._event(conn, tkt, kind, actor, now, {"outcome": outcome})
            words = {"upheld": "upheld", "reversed": "reversed", "goodwill": "goodwill remedy"}
            title = "Appeal decision" if kind == "appeal_decided" else "Decision"
            await self._message(
                conn, tkt, row["cif"], actor, f"{title}: {words[outcome]}.\n\n{text}", (), now
            )
            if kind == "appeal_decided":
                await self._event(conn, tkt, "closed", actor, now, {"final": True})
                await self._notify(conn, row, "Your appeal was decided", now)
                return "final"
            await self._notify(conn, row, "A decision", now)
            return "decided"

    async def appeal(self, tkt: str, cif: str, reason: str, now: int) -> None:
        """The trader appeals the decision once, within `appeal_days`."""
        text = _clean(reason, BODY_MAX, "reason")
        days = (await self._policy()).appeal_days
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            row = await self._locked(conn, tkt)
            if row["cif"] != cif:
                raise TicketRefused("unknown", "no ticket of yours by that number")
            stage = dispute_stage(row["category"], list(row["steps"]))
            if stage != "decided":
                raise TicketRefused(
                    "not_appealable",
                    "only a decided dispute is appealed, once"
                    if stage in ("appealed", "final")
                    else "the dispute is not decided yet",
                )
            decided = await conn.fetchval(
                f"SELECT at FROM {s}.ticket_events WHERE tkt = $1 AND kind = 'decided'", tkt
            )
            if now >= decided + days * DAY_MS:
                raise TicketRefused("late", f"an appeal is made within {days} days")
            if row["lifecycle"] == "closed":
                await self._event(conn, tkt, "reopened", cif, now, {})
            await self._event(conn, tkt, "appealed", cif, now, {})
            await self._message(conn, tkt, cif, None, f"Appeal: {text}", (), now)

    async def _notify(self, conn: Any, row: Any, news: str, now: int) -> None:
        s = self._s
        person = await conn.fetchrow(
            f"SELECT email, full_name FROM {s}.cif WHERE cif = $1", row["cif"]
        )
        if person is None:
            return
        notice = ticket_notice(
            person["email"],
            person["full_name"],
            row["tkt"],
            row["subject"],
            news,
            await self._settings.notices(),
        )
        await insert_notice(conn, s, row["cif"], notice, now, {"tkt": row["tkt"]})

    # --- reading ---------------------------------------------------------------------

    async def tickets(
        self,
        cif: str | None = None,
        status: str | None = None,
        category: str | None = None,
        q: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Newest first: one trader's (`cif`), or all, for staff. `q` keeps
        tickets whose subject holds it (any case), or whose CIF, account or
        payout reference is it (rule AC06); `limit` keeps the newest that many."""
        text = None if q is None else q.strip()
        rows = await self._pool.fetch(
            f"{self._summary} WHERE ($1::text IS NULL OR t.cif = $1) "
            "AND ($2::text IS NULL OR t.category = $2) "
            "AND ($3::text IS NULL OR lower(t.subject) LIKE $3 ESCAPE '\\' "
            "OR upper($4) IN (t.tkt, t.cif, t.acc, t.po)) ORDER BY t.tkt DESC",
            cif,
            category,
            None if not text else like_contains(text),
            text,
        )
        out = [_summary(r, staff=cif is None) for r in rows]
        kept = [t for t in out if status is None or t["status"] == status]
        return kept if limit is None else kept[:limit]

    async def ticket(self, tkt: str, cif: str | None = None, now: int = 0) -> dict[str, Any]:
        """One ticket with its thread and steps; a trader (`cif`) sees only
        their own, and the firm's messages as from `FIRM`. `appealable`: the
        decision may be appealed at `now`."""
        s = self._s
        row = await self._pool.fetchrow(f"{self._summary} WHERE t.tkt = $1", tkt)
        if row is None or (cif is not None and row["cif"] != cif):
            raise TicketRefused("unknown", "no ticket by that number")
        staff = cif is None
        messages = await self._pool.fetch(
            f"SELECT id, staff, body, at FROM {s}.ticket_messages WHERE tkt = $1 ORDER BY id",
            tkt,
        )
        files = await self._pool.fetch(
            f"SELECT f.id, f.message, f.name, f.mime, f.size, f.sha256 FROM {s}.ticket_files f "
            f"JOIN {s}.ticket_messages m ON m.id = f.message WHERE m.tkt = $1 ORDER BY f.id",
            tkt,
        )
        by_message: dict[int, list[dict[str, Any]]] = {}
        for f in files:
            by_message.setdefault(f["message"], []).append(
                {"id": f["id"], "name": f["name"], "mime": f["mime"], "size": f["size"]}
                | ({"sha256": f["sha256"]} if staff else {})
            )
        events = await self._pool.fetch(
            f"SELECT kind, actor, at, detail FROM {s}.ticket_events WHERE tkt = $1 ORDER BY id",
            tkt,
        )
        steps = [
            {
                "kind": e["kind"],
                "at": e["at"],
                "outcome": json.loads(e["detail"]).get("outcome"),
            }
            | ({"actor": e["actor"]} if staff else {})
            for e in events
            if staff or e["kind"] != "taken"
        ]
        appeal_until = None
        if (
            row["category"] in DISPUTES
            and dispute_stage(row["category"], list(row["steps"])) == "decided"
        ):
            decided = next(e["at"] for e in events if e["kind"] == "decided")
            appeal_until = decided + (await self._policy()).appeal_days * DAY_MS
        return _summary(row, staff) | {
            "appeal_until": appeal_until,
            "appealable": appeal_until is not None and now < appeal_until,
            "messages": [
                {
                    "id": m["id"],
                    "from": "staff" if m["staff"] is not None else "trader",
                    "author": _author(m["staff"], row["cif"], staff),
                    "body": m["body"],
                    "at": m["at"],
                    "files": by_message.get(m["id"], []),
                }
                for m in messages
            ],
            "steps": steps,
        }

    async def file(self, tkt: str, fid: int, cif: str | None = None) -> Upload:
        s = self._s
        row = await self._pool.fetchrow(
            f"SELECT f.name, f.mime, f.content, t.cif FROM {s}.ticket_files f "
            f"JOIN {s}.ticket_messages m ON m.id = f.message JOIN {s}.tickets t ON t.tkt = m.tkt "
            f"WHERE f.id = $1 AND t.tkt = $2",
            fid,
            tkt,
        )
        if row is None or (cif is not None and row["cif"] != cif):
            raise TicketRefused("unknown", "no file by that number")
        return Upload(row["name"], row["mime"], bytes(row["content"]))
