"""The quota ledger and spend caps (M0; blueprint section 8).

Before an outside call a job reserves its units and its expected vendor
cost; after the call it settles the reservation with what was really used
(or releases it when the call did not happen). A provider's use today is
the sum of its units with today's UTC date, and its spend this month the
sum of its cost with this month: reservations count at once, so two jobs
cannot both take the last of a quota. A reservation that would pass the
daily quota or the monthly cap is refused with `OverBudget`, naming when
the job can try again (next UTC day or month).

Checks and the reservation run under a transaction lock per provider.
A provider with no quota and no cap configured is metered, not limited.
Spend is in micro dollars (`propfirm.seo_engine.units`).
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass

import asyncpg

from propfirm.pgschema import Conn, check_schema
from propfirm.seo_engine.errors import OverBudget
from propfirm.seo_engine.schedule import day_of, month_of, next_day, next_month
from propfirm.seo_engine.store import LOCK_CLASS
from propfirm.seo_engine.units import cents_to_micro


@dataclass(frozen=True, slots=True)
class Reservation:
    id: uuid.UUID
    provider: str
    units: int
    cost_micro: int
    at_ms: int
    job: str | None
    key: str | None


@dataclass(frozen=True, slots=True)
class Usage:
    provider: str
    units_today: int
    quota_today: int | None
    cost_month_micro: int
    cap_month_micro: int | None


class QuotaLedger:
    def __init__(
        self,
        pool: asyncpg.Pool,
        schema: str,
        quotas: Mapping[str, int],
        caps_cents: Mapping[str, int],
    ) -> None:
        self._pool = pool
        self._s = check_schema(schema)
        self._quotas = dict(quotas)
        self._caps = {p: cents_to_micro(c) for p, c in caps_cents.items()}

    async def _sums(self, conn: Conn, provider: str, now_ms: int) -> tuple[int, int]:
        row = await conn.fetchrow(
            f"SELECT coalesce(sum(units) FILTER (WHERE day = $2), 0) AS units, "
            f"coalesce(sum(cost_micro) FILTER (WHERE month = $3), 0) AS cost "
            f"FROM {self._s}.quota_ledger WHERE provider = $1 AND month = $3",
            provider, day_of(now_ms), month_of(now_ms),
        )  # fmt: skip
        assert row is not None
        return int(row["units"]), int(row["cost"])

    async def usage(self, provider: str, now_ms: int) -> Usage:
        async with self._pool.acquire() as conn:
            units, cost = await self._sums(conn, provider, now_ms)
        return Usage(provider, units, self._quotas.get(provider), cost, self._caps.get(provider))

    async def reserve(
        self,
        provider: str,
        units: int,
        cost_micro: int,
        now_ms: int,
        job: str | None = None,
        key: str | None = None,
    ) -> Reservation:
        if units < 0 or cost_micro < 0:
            raise ValueError("a reservation cannot be negative")
        rid = uuid.uuid4()
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute(
                "SELECT pg_advisory_xact_lock($1, hashtext($2))", LOCK_CLASS, f"quota:{provider}"
            )
            used, spent = await self._sums(conn, provider, now_ms)
            quota = self._quotas.get(provider)
            if quota is not None and used + units > quota:
                raise OverBudget(provider, "daily_quota", next_day(now_ms))
            cap = self._caps.get(provider)
            if cap is not None and spent + cost_micro > cap:
                raise OverBudget(provider, "monthly_cap", next_month(now_ms))
            await self._insert(conn, rid, provider, "reserve", units, cost_micro, now_ms, job, key)
        return Reservation(rid, provider, units, cost_micro, now_ms, job, key)

    async def settle(self, r: Reservation, units: int, cost_micro: int, now_ms: int) -> None:
        """Record what the call really used, as the difference from the
        reservation, dated with the reservation's day and month (a call that
        straddles midnight counts where it was reserved)."""
        async with self._pool.acquire() as conn:
            await self._insert(conn, r.id, r.provider, "settle", units - r.units,
                               cost_micro - r.cost_micro, r.at_ms, r.job, r.key,
                               now_ms)  # fmt: skip

    async def release(self, r: Reservation, now_ms: int) -> None:
        """The call did not happen: give the whole reservation back."""
        async with self._pool.acquire() as conn:
            await self._insert(conn, r.id, r.provider, "release", -r.units, -r.cost_micro,
                               r.at_ms, r.job, r.key, now_ms)  # fmt: skip

    async def _insert(
        self, conn: Conn, rid: uuid.UUID, provider: str, kind: str, units: int,
        cost_micro: int, dated_ms: int, job: str | None, key: str | None,
        at_ms: int | None = None,
    ) -> None:  # fmt: skip
        await conn.execute(
            f"INSERT INTO {self._s}.quota_ledger (provider, reservation, kind, day, month, units, "
            "cost_micro, job, key, at_ms) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)",
            provider, rid, kind, day_of(dated_ms), month_of(dated_ms), units, cost_micro, job, key,
            dated_ms if at_ms is None else at_ms,
        )  # fmt: skip
