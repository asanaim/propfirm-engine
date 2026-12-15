"""Incident records (outline M30; D-15.102).

An incident is anything that stops traders trading, paying or being paid,
or puts money or data at risk (`docs/runbooks.md`, section 1). The record
follows the outline's process: detect and classify, name a commander,
contain, communicate, remediate, then a post-incident review whose
corrective actions are tracked to closure.

Append-only (CLAUDE.md): `incidents` holds what was known when it was
opened; every later fact is a row of `incident_events`, and the incident's
state is folded from them in order:

- note: a line of the timeline;
- status: open -> contained -> resolved -> closed (forward only; closed
  needs the review and every corrective action done);
- severity: a new severity, with the reason in the note;
- commander: who leads it now;
- account: an account affected (ACCnnnnnnnn), for remediation and notices;
- action: a corrective action (numbered from 1 in the incident), an owner;
- action_done: that action done, with what was done;
- review: the post-incident review (root cause, what traders saw).

Remediation of accounts (reinstatement after a firm-caused breach, bad
price corrections) runs through its own records (corrections, disputes,
cases) and is linked here by a note; time is not extended after an outage
(D-15.93). Who may do what is the API's (`incident.work`, `incident.close`).
"""

import json
import re
from dataclasses import dataclass, field
from typing import Any, Final

import asyncpg

from propfirm.pgschema import check_schema

CLASSES: Final = (
    "outage",  # engine or server
    "price",  # feed error or bad ticks
    "rules",  # false breaches or passes
    "market",  # extreme market event
    "payments",  # payment provider or payout outage
    "data_breach",
    "ddos",
    "vendor",  # licence termination, de-risking
    "regulatory",
    "key_person",
    "other",
)
SEVERITIES: Final = ("sev1", "sev2", "sev3")  # sev1: traders cannot trade or be paid
STATUSES: Final = ("open", "contained", "resolved", "closed")
KINDS: Final = (
    "note",
    "status",
    "severity",
    "commander",
    "account",
    "action",
    "action_done",
    "review",
)
ACCOUNT: Final = re.compile(r"ACC[0-9]{8}")
REF: Final = re.compile(r"INC[0-9]{8}")


class IncidentRefused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class Event:
    id: int
    kind: str
    value: dict[str, Any]
    by: str
    at: int


@dataclass(slots=True)
class Action:
    no: int
    text: str
    owner: str
    done_at: int | None = None
    done_note: str | None = None


@dataclass(slots=True)
class Incident:
    ref: str
    cls: str
    severity: str
    title: str
    opened_by: str
    opened_at: int
    started_at: int
    status: str = "open"
    commander: str | None = None
    accounts: list[str] = field(default_factory=list)
    actions: list[Action] = field(default_factory=list)
    review: dict[str, str] | None = None
    status_at: dict[str, int] = field(default_factory=dict)
    events: list[Event] = field(default_factory=list)

    def apply(self, e: Event) -> None:
        """One event, in order (the fold; nothing is checked here: rows were
        checked when written)."""
        v = e.value
        if e.kind == "status":
            self.status = v["status"]
            self.status_at[self.status] = e.at
        elif e.kind == "severity":
            self.severity = v["severity"]
        elif e.kind == "commander":
            self.commander = v["commander"]
        elif e.kind == "account" and v["account"] not in self.accounts:
            self.accounts.append(v["account"])
        elif e.kind == "action":
            self.actions.append(Action(len(self.actions) + 1, v["text"], v["owner"]))
        elif e.kind == "action_done":
            action = self.actions[v["no"] - 1]
            action.done_at, action.done_note = e.at, v["note"]
        elif e.kind == "review":
            self.review = {"root_cause": v["root_cause"], "impact": v["impact"]}
        self.events.append(e)

    def view(self) -> dict[str, Any]:
        return {
            "ref": self.ref,
            "class": self.cls,
            "severity": self.severity,
            "title": self.title,
            "opened_by": self.opened_by,
            "opened_at": self.opened_at,
            "started_at": self.started_at,
            "status": self.status,
            "status_at": self.status_at,
            "commander": self.commander,
            "accounts": self.accounts,
            "actions": [
                {
                    "no": a.no,
                    "text": a.text,
                    "owner": a.owner,
                    "done_at": a.done_at,
                    "done_note": a.done_note,
                }
                for a in self.actions
            ],
            "review": self.review,
            "open_actions": sum(a.done_at is None for a in self.actions),
        }


def _text(value: Any, name: str, low: int, high: int) -> str:
    if not isinstance(value, str) or not low <= len(value.strip()) <= high:
        raise IncidentRefused("invalid", f"{name}: {low} to {high} characters")
    return value.strip()


def check_event(incident: Incident, kind: str, value: dict[str, Any]) -> dict[str, Any]:
    """The event as stored, or IncidentRefused (the rules of the process)."""
    if kind not in KINDS:
        raise IncidentRefused("invalid", f"kind: one of {', '.join(KINDS)}")
    if incident.status == "closed":
        raise IncidentRefused("closed", f"{incident.ref} is closed")
    if kind == "note":
        return {"text": _text(value.get("text"), "text", 1, 2000)}
    if kind == "status":
        status = value.get("status")
        if status not in STATUSES or STATUSES.index(status) <= STATUSES.index(incident.status):
            raise IncidentRefused("order", f"status moves forward from {incident.status} only")
        if status == "closed":
            if incident.status != "resolved":
                raise IncidentRefused("order", "an incident is resolved before it is closed")
            if incident.review is None:
                raise IncidentRefused("review", "the post-incident review comes first")
            undone = [a.no for a in incident.actions if a.done_at is None]
            if undone:
                raise IncidentRefused("actions", f"corrective actions not done: {undone}")
        return {"status": status, "text": _text(value.get("text"), "text", 3, 2000)}
    if kind == "severity":
        severity = value.get("severity")
        if severity not in SEVERITIES or severity == incident.severity:
            raise IncidentRefused("invalid", f"severity: another of {', '.join(SEVERITIES)}")
        return {"severity": severity, "text": _text(value.get("text"), "text", 3, 2000)}
    if kind == "commander":
        return {"commander": _text(value.get("commander"), "commander", 1, 120)}
    if kind == "account":
        account = value.get("account")
        if not isinstance(account, str) or not ACCOUNT.fullmatch(account):
            raise IncidentRefused("invalid", "account: ACC and 8 digits")
        if account in incident.accounts:
            raise IncidentRefused("duplicate", f"{account} is linked already")
        return {"account": account}
    if kind == "action":
        return {
            "text": _text(value.get("text"), "text", 3, 500),
            "owner": _text(value.get("owner"), "owner", 1, 120),
        }
    if kind == "action_done":
        no = value.get("no")
        if not isinstance(no, int) or isinstance(no, bool) or not 1 <= no <= len(incident.actions):
            raise IncidentRefused("invalid", "no: a corrective action of this incident")
        if incident.actions[no - 1].done_at is not None:
            raise IncidentRefused("duplicate", f"action {no} is done already")
        return {"no": no, "note": _text(value.get("note"), "note", 3, 1000)}
    # review
    if incident.status not in ("resolved",):
        raise IncidentRefused("order", "the review follows the resolution")
    if incident.review is not None:
        raise IncidentRefused("duplicate", "the review is recorded already")
    return {
        "root_cause": _text(value.get("root_cause"), "root_cause", 10, 4000),
        "impact": _text(value.get("impact"), "impact", 10, 4000),
    }


class Incidents:
    def __init__(self, pool: asyncpg.Pool, schema: str) -> None:
        self._pool = pool
        self._s = check_schema(schema)

    async def open(
        self, cls: str, severity: str, title: str, started_at: int, text: str, by: str, now: int
    ) -> str:
        if cls not in CLASSES:
            raise IncidentRefused("invalid", f"class: one of {', '.join(CLASSES)}")
        if severity not in SEVERITIES:
            raise IncidentRefused("invalid", f"severity: one of {', '.join(SEVERITIES)}")
        title = _text(title, "title", 3, 200)
        first = _text(text, "text", 3, 2000)
        if not 0 < started_at <= now:
            raise IncidentRefused("invalid", "started_at: a past moment")
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            no: int = await conn.fetchval(
                f"INSERT INTO {s}.incidents (class_, severity, title, opened_by, opened_at, "
                f"started_at) VALUES ($1, $2, $3, $4, $5, $6) RETURNING id",
                cls,
                severity,
                title,
                by,
                now,
                started_at,
            )
            await conn.execute(
                f"INSERT INTO {s}.incident_events (incident, kind, value, author, at) "
                f"VALUES ($1, 'note', $2, $3, $4)",
                no,
                json.dumps({"text": first}),
                by,
                now,
            )
        return f"INC{no:08d}"

    async def add(self, ref: str, kind: str, value: dict[str, Any], by: str, now: int) -> Incident:
        """Check and record one event under the incident's lock; the new state."""
        no = self._no(ref)
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", f"incident:{ref}")
            incident = await self._load(conn, no)
            if incident is None:
                raise IncidentRefused("unknown", f"no incident {ref}")
            stored = check_event(incident, kind, value)
            eid: int = await conn.fetchval(
                f"INSERT INTO {s}.incident_events (incident, kind, value, author, at) "
                f"VALUES ($1, $2, $3, $4, $5) RETURNING id",
                no,
                kind,
                json.dumps(stored, sort_keys=True),
                by,
                now,
            )
            incident.apply(Event(eid, kind, stored, by, now))
            return incident

    async def get(self, ref: str) -> Incident | None:
        async with self._pool.acquire() as conn:
            return await self._load(conn, self._no(ref))

    async def list(self, *, open_only: bool = False, limit: int = 200) -> list[Incident]:
        s = self._s
        rows = await self._pool.fetch(
            f"SELECT id FROM {s}.incidents ORDER BY id DESC LIMIT $1", limit
        )
        out: list[Incident] = []
        async with self._pool.acquire() as conn:
            for row in rows:
                incident = await self._load(conn, row["id"])
                if incident is not None and (not open_only or incident.status != "closed"):
                    out.append(incident)
        return out

    @staticmethod
    def _no(ref: str) -> int:
        if not REF.fullmatch(ref):
            raise IncidentRefused("unknown", f"no incident {ref}")
        return int(ref[3:])

    async def _load(self, conn: Any, no: int) -> Incident | None:
        s = self._s
        row = await conn.fetchrow(f"SELECT * FROM {s}.incidents WHERE id = $1", no)
        if row is None:
            return None
        incident = Incident(
            f"INC{no:08d}",
            row["class_"],
            row["severity"],
            row["title"],
            row["opened_by"],
            row["opened_at"],
            row["started_at"],
        )
        incident.status_at["open"] = row["opened_at"]
        for e in await conn.fetch(
            f"SELECT * FROM {s}.incident_events WHERE incident = $1 ORDER BY id", no
        ):
            incident.apply(Event(e["id"], e["kind"], json.loads(e["value"]), e["author"], e["at"]))
        return incident
