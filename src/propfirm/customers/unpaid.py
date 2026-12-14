"""The unpaid order reminder (build plan section 11, line 5; D-15.61): a
notice on the portal's home page for an order the trader placed and has not
paid, shown when they next sign in; no email.

The reminder is worked out when the portal asks, from the trader's orders
and the orders they set aside, so nothing is written until they answer:
- it is for the trader's latest order still pending, placed within
  `remind_days` (and not in the future);
- not one paid with commission (paid at once; a pending one is finished by
  the checkout's reconcile, never by the trader);
- not once an order placed after it was paid: the trader bought since;
- not once the trader set it aside with "Not now" (one record per order);
- only while the way to pay it is kept (the provider's page, or a bank
  transfer's instructions), and only while the order could be placed
  again today (`Checkout.placeable`): an order past its unpaid hold keeps
  no room in the allocation cap, so paying it must not take the trader
  over a limit.

The order, its price and its invoice are unchanged: the reminder only
brings the trader back to the payment they started. A record of setting
one aside is append-only.
"""

from collections.abc import Awaitable, Callable, Container, Sequence
from typing import Any, Protocol

import asyncpg

from propfirm.customers.commission import PROVIDER as COMMISSION
from propfirm.customers.store import CustomerStore, OrderRecord
from propfirm.pgschema import check_schema

DAY_MS = 86_400_000
BOUGHT = ("paid", "provisioned")


class UnpaidRefused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class PolicySource(Protocol):
    async def current(self) -> Any: ...


def _key(o: OrderRecord) -> tuple[int, str]:
    return (o.created_at, o.ord)


def due(
    orders: Sequence[OrderRecord],
    set_aside: Container[str],
    now: int,
    remind_days: int,
) -> OrderRecord | None:
    """The order to remind the trader of now, or None: their latest order
    placed within `remind_days` (at or before `now`), if it is still
    pending, was not paid with commission, was not set aside, and no order
    placed after it was paid. Ties on the time go to the larger order
    number, so the result never depends on order."""
    placed = [o for o in orders if o.created_at <= now]
    pending = [
        o
        for o in placed
        if o.status == "pending"
        and o.provider != COMMISSION
        and o.created_at >= now - remind_days * DAY_MS
    ]
    if not pending:
        return None
    latest = max(pending, key=_key)
    if latest.ord in set_aside:
        return None
    if any(o.status in BOUGHT and _key(o) > _key(latest) for o in placed):
        return None
    return latest


Placeable = Callable[[OrderRecord, int], Awaitable[bool]]


class UnpaidReminders:
    def __init__(
        self, pool: asyncpg.Pool, schema: str, store: CustomerStore, policy: PolicySource
    ) -> None:
        """The customers schema must be migrated (CustomerStore.open)."""
        self._pool = pool
        self._s = check_schema(schema)
        self._store = store
        self._policy = policy

    async def _set_aside(self, cif: str) -> set[str]:
        rows = await self._pool.fetch(
            f"SELECT ord FROM {self._s}.unpaid_dismissals WHERE cif = $1", cif
        )
        return {str(r["ord"]) for r in rows}

    async def shown(self, cif: str, now: int, placeable: Placeable) -> dict[str, Any] | None:
        """The reminder the portal shows the trader now, or None. `pay_url`
        is the provider's page, "" for a method paid by hand (a bank
        transfer: the portal shows the method's instructions)."""
        policy = (await self._policy.current()).unpaid
        if not policy.on:
            return None
        orders = await self._store.orders_for(cif)
        pick = due(orders, await self._set_aside(cif), now, policy.remind_days)
        if pick is None:
            return None
        pay_url = await self._store.pay_link(pick.ord)
        if pay_url is None or not await placeable(pick, now):
            return None
        return {
            "ord": pick.ord,
            "product_id": pick.product_id,
            "size_cents": pick.size_cents,
            "price_cents": pick.price_cents,
            "created_at": pick.created_at,
            "provider": pick.provider,
            "pay_url": pay_url,
        }

    async def payment(
        self, cif: str, ord_id: str, now: int, placeable: Placeable
    ) -> dict[str, Any]:
        """Where to pay one of the trader's unpaid orders, for the billing
        page's pay button (D-15.87): as `shown`, but for the order named,
        whatever its age and whether or not its reminder was set aside or
        reminders are on. Refused: not the trader's order (`unknown`), not
        waiting for payment or paid with commission (`not_pending`), no way
        to pay it kept (`no_link`), or it could not be placed today
        (`not_placeable`: not on sale, or over a limit)."""
        order = await self._store.order(ord_id)
        if order is None or order.cif != cif:
            raise UnpaidRefused("unknown", "no order of yours by that number")
        if order.status != "pending" or order.provider == COMMISSION:
            raise UnpaidRefused("not_pending", "the order is not waiting for payment")
        pay_url = await self._store.pay_link(order.ord)
        if pay_url is None:
            raise UnpaidRefused("no_link", "no way to pay this order is kept")
        if not await placeable(order, now):
            raise UnpaidRefused("not_placeable", "this order cannot be paid today")
        return {
            "ord": order.ord,
            "product_id": order.product_id,
            "size_cents": order.size_cents,
            "price_cents": order.price_cents,
            "created_at": order.created_at,
            "provider": order.provider,
            "pay_url": pay_url,
        }

    async def set_aside(self, cif: str, ord_id: str, now: int) -> bool:
        """Record that the trader set the reminder for this order aside;
        False when it already was. Refused for an order that is not the
        trader's or is no longer waiting for payment."""
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(f"SELECT cif, status FROM {s}.orders WHERE ord = $1", ord_id)
            if row is None or str(row["cif"]) != cif:
                raise UnpaidRefused("unknown", "no order of yours by that number")
            if row["status"] != "pending":
                raise UnpaidRefused("not_pending", "the order is not waiting for payment")
            written = await conn.fetchval(
                f"INSERT INTO {s}.unpaid_dismissals (ord, cif, ts) VALUES ($1, $2, $3) "
                f"ON CONFLICT (ord) DO NOTHING RETURNING ts",
                ord_id,
                cif,
                now,
            )
        return written is not None
