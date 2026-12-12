"""A review request after a paid payout or an account that ended in a
breach (build plan section 11, line 4; D-15.56, D-15.57): a portal notice
with the link to the firm's public review page, no reward offered.

Asking after a breach as well as after a payout keeps the request from
going only to traders likely to be pleased; review sites forbid asking
selectively. A void (rule abuse) is not an occasion.

The notice is worked out when the portal asks, from the payouts, the
breach notices and the trader's earlier answers, so nothing is written
until the trader answers:
- it is for the trader's latest occasion (a payout paid, an account that
  ended in a breach), while that happened within `show_days`;
- it is never shown again for an occasion the trader opened or dismissed;
- after any answer, no new request for `gap_days`;
- none while the trader turned requests off (their latest choice, else
  the policy's `ask_default`).

An account ended when the engine's breach reached the customer records:
the `account_breached` notice written then, at that time.

The link is the policy's `url` (empty: no request at all), the same for
every trader, with nothing about the trader in it. The wording asks for an
honest account, good or bad, and offers nothing in return. An answer is an
append-only record, one per occasion; a choice is an append-only record,
the latest stands.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import asyncpg

from propfirm.pgschema import check_schema

DAY_MS = 86_400_000
ANSWERS = ("opened", "dismissed")
KINDS = ("payout", "account")


class ReviewRefused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class PolicySource(Protocol):
    async def current(self) -> Any: ...


@dataclass(frozen=True, slots=True)
class Occasion:
    """Something a review may be asked about: a payout of the trader's that
    was paid (`ref` the payout, `amount_cents` what the trader got), or an
    account of theirs that ended in a breach (`ref` the account, no
    amount). `at`: when it happened."""

    kind: str
    ref: str
    at: int
    amount_cents: int | None = None


@dataclass(frozen=True, slots=True)
class Answer:
    """The trader's answer to an earlier request."""

    ref: str
    ts: int


def due(
    occasions: Sequence[Occasion],
    answers: Sequence[Answer],
    now: int,
    show_days: int,
    gap_days: int,
) -> Occasion | None:
    """The occasion to ask about now, or None: the latest one, if it
    happened within `show_days` (at or before `now`), has no answer, and no
    answer was given in the last `gap_days`. Ties on the time go to the
    larger reference, so the result never depends on order."""
    recent = [o for o in occasions if now - show_days * DAY_MS <= o.at <= now]
    if not recent:
        return None
    latest = max(recent, key=lambda o: (o.at, o.ref))
    if any(a.ref == latest.ref for a in answers):
        return None
    if any(a.ts > now - gap_days * DAY_MS for a in answers):
        return None
    return latest


def asked(latest: bool | None, ask_default: bool) -> bool:
    """Whether the trader is asked: their latest choice, else the default."""
    return ask_default if latest is None else latest


class ReviewRequests:
    def __init__(self, pool: asyncpg.Pool, schema: str, policy: PolicySource) -> None:
        """The customers schema must be migrated (CustomerStore.open)."""
        self._pool = pool
        self._s = check_schema(schema)
        self._policy = policy

    async def _section(self) -> Any:
        return (await self._policy.current()).reviews

    async def _latest_choice(self, conn: Any, cif: str) -> bool | None:
        value = await conn.fetchval(
            f"SELECT wanted FROM {self._s}.review_choices WHERE cif = $1 ORDER BY id DESC LIMIT 1",
            cif,
        )
        return None if value is None else bool(value)

    async def wanted(self, cif: str) -> bool:
        """Whether the trader is asked for reviews now (their choice)."""
        policy = await self._section()
        return asked(await self._latest_choice(self._pool, cif), policy.ask_default)

    async def choose(self, cif: str, wanted: bool, now: int) -> bool:
        """Record the trader's choice; nothing is written when it does not
        change a choice they already made. Always taken, also while the
        firm asks nobody, so it holds once requests start."""
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute(f"SELECT 1 FROM {s}.cif WHERE cif = $1 FOR UPDATE", cif)
            if await self._latest_choice(conn, cif) == wanted:
                return False
            await conn.execute(
                f"INSERT INTO {s}.review_choices (cif, wanted, ts) VALUES ($1, $2, $3)",
                cif,
                wanted,
                now,
            )
        return True

    async def shown(self, cif: str, now: int) -> dict[str, Any] | None:
        """The request the portal shows the trader now, or None (always
        None while the policy has no review page or the trader turned
        requests off)."""
        policy = await self._section()
        if not policy.on or not await self.wanted(cif):
            return None
        s = self._s
        since = now - policy.show_days * DAY_MS
        occasions = [
            Occasion("payout", str(r["po"]), int(r["paid_at"]), int(r["trader_amount_cents"]))
            for r in await self._pool.fetch(
                f"SELECT po, paid_at, trader_amount_cents FROM {s}.payouts "
                f"WHERE cif = $1 AND status = 'paid' AND paid_at IS NOT NULL "
                f"AND paid_at >= $2 ORDER BY paid_at, po",
                cif,
                since,
            )
        ]
        occasions += [
            Occasion("account", str(r["acc"]), int(r["at"]))
            for r in await self._pool.fetch(
                f"SELECT a.acc, min(n.created_at) AS at FROM {s}.notifications n "
                f"JOIN {s}.accounts a ON a.acc = n.detail->>'acc' AND a.cif = n.cif "
                f"WHERE n.cif = $1 AND n.kind = 'account_breached' "
                f"GROUP BY a.acc HAVING min(n.created_at) >= $2 ORDER BY a.acc",
                cif,
                since,
            )
        ]
        answers = [
            Answer(str(r["ref"]), int(r["ts"]))
            for r in await self._pool.fetch(
                f"SELECT coalesce(po, acc) AS ref, ts FROM {s}.review_answers "
                f"WHERE cif = $1 ORDER BY ts, id",
                cif,
            )
        ]
        pick = due(occasions, answers, now, policy.show_days, policy.gap_days)
        if pick is None:
            return None
        return {
            "kind": pick.kind,
            "ref": pick.ref,
            "at": pick.at,
            "amount_cents": pick.amount_cents,
            "url": policy.url,
        }

    async def answer(self, cif: str, ref: str, answer: str, now: int) -> bool:
        """Record the trader's answer to the request for `ref` (a payout or
        an account); False when it already has one (the first answer
        stands). Refused for a payout or account that is not the trader's,
        a payout not paid, or an account that did not end in a breach."""
        if answer not in ANSWERS:
            raise ReviewRefused("answer", "the answer: opened or dismissed")
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            if ref.startswith("PO"):
                row = await conn.fetchrow(f"SELECT cif, status FROM {s}.payouts WHERE po = $1", ref)
                if row is None or str(row["cif"]) != cif:
                    raise ReviewRefused("unknown", "no payout of yours by that number")
                if row["status"] != "paid":
                    raise ReviewRefused("not_paid", "the payout is not paid")
                written = await conn.fetchval(
                    f"INSERT INTO {s}.review_answers (cif, po, answer, ts) "
                    f"VALUES ($1, $2, $3, $4) ON CONFLICT (po) DO NOTHING RETURNING id",
                    cif,
                    ref,
                    answer,
                    now,
                )
            elif ref.startswith("ACC"):
                owner = await conn.fetchval(f"SELECT cif FROM {s}.accounts WHERE acc = $1", ref)
                if owner is None or str(owner) != cif:
                    raise ReviewRefused("unknown", "no account of yours by that number")
                ended = await conn.fetchval(
                    f"SELECT 1 FROM {s}.notifications WHERE cif = $1 "
                    f"AND kind = 'account_breached' AND detail->>'acc' = $2 LIMIT 1",
                    cif,
                    ref,
                )
                if ended is None:
                    raise ReviewRefused("not_ended", "the account did not end in a breach")
                written = await conn.fetchval(
                    f"INSERT INTO {s}.review_answers (cif, acc, answer, ts) "
                    f"VALUES ($1, $2, $3, $4) ON CONFLICT (acc) DO NOTHING RETURNING id",
                    cif,
                    ref,
                    answer,
                    now,
                )
            else:
                raise ReviewRefused("unknown", "no payout or account of yours by that number")
        return written is not None
