"""Early warnings before a breach, pushed to the trader's browsers (build
plan section 10, line 7; D-15.50).

The portal shows the early warnings of D-15.48 when it is open. This watch
sends the same warning as a browser notification, so a trader who is not
looking at the portal hears of it too. It writes a `loss_warning` notice
to the outbox; `Pushes` sends it to each browser the trader turned on, as
it sends every other notice. A `loss_warning` is never emailed
(`notifications.PUSH_ONLY`).

When, exactly:
- only while the policy's `[warnings]` has `on` and `push`, and the push
  key pair is in force (push off: nothing is read or written);
- only for an active account of a trader with at least one browser on;
- for the daily loss limit, once per level per trading day (the day is
  named by the account's `next_reset_ts`);
- for the maximum loss limit, once per level per floor (`max_floor_cents`;
  a trailing floor that moves up starts the levels again);
- a jump past several levels sends one notice, for the highest.

What was sent is read back from the outbox itself (the notice's detail
holds the account, the limit, the day or floor and the level), under a
lock per account, so a restart or a second process never sends a level
twice. Nothing here is a rule, decides anything for the account or is read
by the engine, so replays are unchanged. The level is the exact share, as
on the portal (`loss_warnings.level_reached`).
"""

import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol, TypeIs

import asyncpg

from propfirm.customers.loss_warnings import LIMITS, level_reached
from propfirm.customers.notifications import (
    customer_contact,
    insert_notice,
    loss_warning_notice,
)
from propfirm.pgschema import check_schema
from propfirm.settings.notices import Notices

log = logging.getLogger(__name__)

WATCH_MS = 15_000  # a fresh look at the live accounts at most this often
KNOWN_MAX = 50_000  # entries of the in-memory memo before it starts again
# the field of the live account that names the period a limit's levels run in
ARMS = {"daily": "next_reset_ts", "max": "max_floor_cents"}


@dataclass(frozen=True, slots=True)
class Reached:
    """The highest level reached now on one limit of one account."""

    limit: str  # "daily" | "max"
    arm: int  # the trading day (next reset) or the maximum floor it is for
    level: int  # percent


def reached(account: Mapping[str, Any], levels: tuple[int, ...]) -> list[Reached]:
    """The level reached on each limit of a live account; none on an account
    that is not active or lacks a figure (an older engine)."""
    if account.get("status") != "active" or not _whole(account.get("equity_cents")):
        return []
    equity = int(account["equity_cents"])
    out = []
    for name, floor_field, limit_field in LIMITS:
        floor, limit, arm = (
            account.get(floor_field),
            account.get(limit_field),
            account.get(ARMS[name]),
        )
        if not (_whole(floor) and _whole(limit) and _whole(arm)):
            continue
        level = level_reached(equity, floor, limit, levels)
        if level is not None:
            out.append(Reached(name, arm, level))
    return out


def due(now: Iterable[Reached], sent: Mapping[tuple[str, int], int]) -> list[Reached]:
    """What to send: each limit whose level now is above the highest already
    sent for the same day or floor."""
    return [r for r in now if r.level > sent.get((r.limit, r.arm), 0)]


class PolicyNow(Protocol):
    async def current(self) -> Any: ...

    async def version(self) -> int: ...

    async def notices(self) -> Notices: ...


class Live(Protocol):
    async def account(self, account_id: str) -> dict[str, Any] | None: ...


class PushSwitch(Protocol):
    async def public_key(self) -> str | None: ...


class Outbox(Protocol):
    async def watched(self) -> list[tuple[str, str]]: ...

    async def warn(
        self,
        cif: str,
        acc: str,
        now: Iterable[Reached],
        ts: int,
        version: int,
        notices: Notices | None,
    ) -> list[str]: ...


class LossPushStore:
    def __init__(self, pool: asyncpg.Pool, schema: str) -> None:
        """The customers schema must be migrated (CustomerStore.open)."""
        self._pool = pool
        self._s = check_schema(schema)

    async def watched(self) -> list[tuple[str, str]]:
        """(account, customer) of every trader with a browser turned on."""
        s = self._s
        rows = await self._pool.fetch(
            f"SELECT a.acc, a.cif FROM {s}.accounts a WHERE EXISTS (SELECT 1 FROM "
            f"{s}.push_subscriptions p WHERE p.cif = a.cif AND p.endpoint <> 'erased' "
            f"AND NOT EXISTS (SELECT 1 FROM {s}.push_subscription_ends e "
            f"WHERE e.psb = p.psb)) ORDER BY a.acc"
        )
        return [(str(r["acc"]), str(r["cif"])) for r in rows]

    async def sent(self, cif: str, acc: str) -> dict[tuple[str, int], int]:
        """The highest level sent per (limit, day or floor) of one account."""
        async with self._pool.acquire() as conn:
            return await self._sent(conn, cif, acc)

    async def _sent(self, conn: Any, cif: str, acc: str) -> dict[tuple[str, int], int]:
        rows = await conn.fetch(
            f"SELECT detail->>'limit' AS limit_name, (detail->>'arm')::bigint AS arm, "
            f"max((detail->>'level')::int) AS level FROM {self._s}.notifications "
            f"WHERE cif = $1 AND kind = 'loss_warning' AND detail->>'acc' = $2 "
            f"GROUP BY 1, 2",
            cif,
            acc,
        )
        return {(str(r["limit_name"]), int(r["arm"])): int(r["level"]) for r in rows}

    async def warn(
        self,
        cif: str,
        acc: str,
        now: Iterable[Reached],
        ts: int,
        version: int,
        notices: Notices | None,
    ) -> list[str]:
        """Write a notice for each level due, checked again under a lock per
        account so it is written once; returns the NTFs."""
        s = self._s
        written: list[str] = []
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", f"loss_warning:{acc}")
            todo = due(now, await self._sent(conn, cif, acc))
            if not todo:
                return written
            contact = await customer_contact(conn, s, cif)
            if contact is None:  # erased
                return written
            email, full_name = contact
            for r in todo:
                notice = loss_warning_notice(email, full_name, acc, r.limit, r.level, notices)
                detail = {
                    "acc": acc,
                    "limit": r.limit,
                    "arm": r.arm,
                    "level": r.level,
                    "settings_version": version,
                }
                written.append(await insert_notice(conn, s, cif, notice, ts, detail))
        return written


class LossPushes:
    def __init__(self, store: Outbox, policy: PolicyNow, live: Live, push: PushSwitch) -> None:
        self._store = store
        self._policy = policy
        self._live = live
        self._push = push
        self._last = -WATCH_MS
        # (acc, limit, arm) -> level known to be in the outbox; saves a read
        # while a trader sits above a level already sent
        self._known: dict[tuple[str, str, int], int] = {}

    async def watch(self, ts: int) -> int:
        """Look at the live accounts, at most every `WATCH_MS`; returns how
        many warnings were written."""
        if ts - self._last < WATCH_MS:
            return 0
        self._last = ts
        policy = (await self._policy.current()).warnings
        if not (policy.on and policy.push) or await self._push.public_key() is None:
            return 0
        version = await self._policy.version()
        notices = await self._policy.notices()
        written = 0
        for acc, cif in await self._store.watched():
            view = await self._live.account(acc)
            if view is None:
                continue
            now = [
                r
                for r in reached(view, policy.levels)
                if r.level > self._known.get((acc, r.limit, r.arm), 0)
            ]
            if not now:
                continue
            try:
                ntfs = await self._store.warn(cif, acc, now, ts, version, notices)
            except Exception:  # one account must not hold up the others
                log.exception("loss warning push for %s failed", acc)
                continue
            written += len(ntfs)
            if len(self._known) > KNOWN_MAX:  # old days and floors; the outbox stays the record
                self._known.clear()
            for r in now:
                key = (acc, r.limit, r.arm)
                self._known[key] = max(self._known.get(key, 0), r.level)
        return written


def _whole(value: object) -> TypeIs[int]:
    return isinstance(value, int) and not isinstance(value, bool)
