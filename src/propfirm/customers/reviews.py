"""A review request after a paid payout (build plan section 11, line 4;
D-15.56): a portal notice with the link to the firm's public review page,
no reward offered.

The notice is worked out when the portal asks, from the payouts and the
trader's earlier answers, so nothing is written until the trader answers:
- it is for the trader's most recently paid payout, while that payout was
  paid within `show_days`;
- it is never shown again for a payout the trader opened or dismissed;
- after any answer, no new request for `gap_days`.

The link is the policy's `url` (empty: no request at all), the same for
every trader, with nothing about the trader in it. The wording asks for an
honest account, good or bad, and offers nothing in return. An answer is an
append-only record, one per payout.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import asyncpg

from propfirm.pgschema import check_schema

DAY_MS = 86_400_000
ANSWERS = ("opened", "dismissed")


class ReviewRefused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class PolicySource(Protocol):
    async def current(self) -> Any: ...


@dataclass(frozen=True, slots=True)
class Paid:
    """A paid payout of the trader's."""

    po: str
    paid_at: int
    amount_cents: int


@dataclass(frozen=True, slots=True)
class Answer:
    """The trader's answer to an earlier request."""

    po: str
    ts: int


def due(
    paid: Sequence[Paid], answers: Sequence[Answer], now: int, show_days: int, gap_days: int
) -> Paid | None:
    """The payout to ask about now, or None: the most recently paid one, if
    it was paid within `show_days` (at or before `now`), has no answer, and
    no answer was given in the last `gap_days`. Ties on the paid time go
    to the larger payout number, so the result never depends on order."""
    recent = [p for p in paid if now - show_days * DAY_MS <= p.paid_at <= now]
    if not recent:
        return None
    latest = max(recent, key=lambda p: (p.paid_at, p.po))
    if any(a.po == latest.po for a in answers):
        return None
    if any(a.ts > now - gap_days * DAY_MS for a in answers):
        return None
    return latest


class ReviewRequests:
    def __init__(self, pool: asyncpg.Pool, schema: str, policy: PolicySource) -> None:
        """The customers schema must be migrated (CustomerStore.open)."""
        self._pool = pool
        self._s = check_schema(schema)
        self._policy = policy

    async def _section(self) -> Any:
        return (await self._policy.current()).reviews

    async def shown(self, cif: str, now: int) -> dict[str, Any] | None:
        """The request the portal shows the trader now, or None (always
        None while the policy has no review page)."""
        policy = await self._section()
        if not policy.on:
            return None
        s = self._s
        since = now - policy.show_days * DAY_MS
        paid = [
            Paid(str(r["po"]), int(r["paid_at"]), int(r["trader_amount_cents"]))
            for r in await self._pool.fetch(
                f"SELECT po, paid_at, trader_amount_cents FROM {s}.payouts "
                f"WHERE cif = $1 AND status = 'paid' AND paid_at IS NOT NULL "
                f"AND paid_at >= $2 ORDER BY paid_at, po",
                cif,
                since,
            )
        ]
        answers = [
            Answer(str(r["po"]), int(r["ts"]))
            for r in await self._pool.fetch(
                f"SELECT po, ts FROM {s}.review_answers WHERE cif = $1 ORDER BY ts",
                cif,
            )
        ]
        pick = due(paid, answers, now, policy.show_days, policy.gap_days)
        if pick is None:
            return None
        return {
            "po": pick.po,
            "paid_at": pick.paid_at,
            "amount_cents": pick.amount_cents,
            "url": policy.url,
        }

    async def answer(self, cif: str, po: str, answer: str, now: int) -> bool:
        """Record the trader's answer to the request for `po`; False when
        that payout already has one (the first answer stands). Refused for a
        payout that is not the trader's or not paid."""
        if answer not in ANSWERS:
            raise ReviewRefused("answer", "the answer: opened or dismissed")
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                f"SELECT cif, status FROM {s}.payouts WHERE po = $1",
                po,
            )
            if row is None or str(row["cif"]) != cif:
                raise ReviewRefused("unknown", "no payout of yours by that number")
            if row["status"] != "paid":
                raise ReviewRefused("not_paid", "the payout is not paid")
            written = await conn.fetchval(
                f"INSERT INTO {s}.review_answers (po, cif, answer, ts) "
                f"VALUES ($1, $2, $3, $4) ON CONFLICT (po) DO NOTHING RETURNING po",
                po,
                cif,
                answer,
                now,
            )
        return written is not None
