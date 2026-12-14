"""The portal's notification bell (build plan section 9, part C, line 3;
D-15.89): the notices the firm wrote for a trader (the same rows that are
emailed or pushed: a stage passed, a payout's progress, a ticket answered,
a purchase paid, ...), newest first, and how many are new since the trader
last opened the bell.

Read only from `notifications`; a marketing message's email copy is left
out, its push row being the same message. Opening the bell is recorded in
`notice_reads` (append-only, the latest stands); nothing else is written.
"""

from typing import Any

import asyncpg

from propfirm.pgschema import check_schema

SHOWN = 30  # notices listed in the bell
LEFT_OUT = ("marketing_email",)  # the email copy of a message the bell already has


class Inbox:
    def __init__(self, pool: asyncpg.Pool, schema: str) -> None:
        """The customers schema must be migrated (CustomerStore.open)."""
        self._pool = pool
        self._s = check_schema(schema)

    async def seen_at(self, cif: str) -> int:
        """When the trader last opened the bell; 0 before ever."""
        at = await self._pool.fetchval(
            f"SELECT at FROM {self._s}.notice_reads WHERE cif = $1 ORDER BY id DESC LIMIT 1",
            cif,
        )
        return 0 if at is None else int(at)

    async def notices(self, cif: str, now: int) -> dict[str, Any]:
        """The latest notices (subject, kind, when) and the count written
        after the trader last opened the bell, none from the future."""
        s = self._s
        seen = await self.seen_at(cif)
        rows = await self._pool.fetch(
            f"SELECT ntf, kind, subject, created_at FROM {s}.notifications "
            f"WHERE cif = $1 AND created_at <= $2 AND NOT kind = ANY($3::text[]) "
            f"ORDER BY created_at DESC, ntf DESC LIMIT $4",
            cif,
            now,
            list(LEFT_OUT),
            SHOWN,
        )
        unread = await self._pool.fetchval(
            f"SELECT count(*) FROM {s}.notifications "
            f"WHERE cif = $1 AND created_at > $2 AND created_at <= $3 "
            f"AND NOT kind = ANY($4::text[])",
            cif,
            seen,
            now,
            list(LEFT_OUT),
        )
        return {
            "notices": [
                {
                    "ntf": r["ntf"],
                    "kind": r["kind"],
                    "subject": r["subject"],
                    "at": int(r["created_at"]),
                    "new": int(r["created_at"]) > seen,
                }
                for r in rows
            ],
            "unread": int(unread),
            "seen_at": seen,
        }

    async def mark_seen(self, cif: str, now: int) -> int:
        """Record that the trader opened the bell now; returns `now`."""
        await self._pool.execute(
            f"INSERT INTO {self._s}.notice_reads (cif, at) VALUES ($1, $2)", cif, now
        )
        return now
