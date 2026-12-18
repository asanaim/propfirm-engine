"""Whether an order's money went back, so no account of it may trade (D-14.22;
audit H3, D-15.120).

An order is returned when it is refunded in full, or when a chargeback on it
is open or lost. Refunds and chargebacks end the order's active accounts at
once (customers.disputes); this check keeps a later account of the order
from opening: a stage 2 or funded account after a pass, an Instant account
after its agreement, or a first account still provisioning. A chargeback
won releases the order again.
"""

from collections.abc import Awaitable, Callable
from typing import Protocol

import asyncpg

from propfirm.journal.inputs import ExpireAccount, Input
from propfirm.pgschema import Conn
from propfirm.service.gateway import Outcome

REFUNDED = "refunded"  # refunded in full
CHARGED_BACK = "charged_back"  # a chargeback lost
DISPUTED = "disputed"  # a chargeback open: held until decided


async def order_returned(conn: Conn | asyncpg.Pool, schema: str, ord_id: str) -> str | None:
    """REFUNDED, CHARGED_BACK or DISPUTED, or None when the order stands."""
    s = schema
    row = await conn.fetchrow(
        f"SELECT o.price_cents, "
        f"(SELECT coalesce(sum(amount_cents), 0) FROM {s}.refunds "
        f"WHERE ord = $1 AND status = 'approved') AS refunded, "
        f"(SELECT bool_or(status = 'lost') FROM {s}.chargebacks "
        f"WHERE ord = $1 AND status IN ('open', 'lost')) AS lost "
        f"FROM {s}.orders o WHERE o.ord = $1",
        ord_id,
    )
    if row is None:
        return None
    if row["price_cents"] > 0 and row["refunded"] >= row["price_cents"]:
        return REFUNDED
    if row["lost"] is None:
        return None
    return CHARGED_BACK if row["lost"] else DISPUTED


class Submitter(Protocol):
    async def publish(self, item: Input) -> str: ...

    async def outcome(self, entry_id: str, wait_s: float) -> Outcome: ...


async def end_if_returned(
    returned: Callable[[str], Awaitable[str | None]],
    gateway: Submitter,
    ord_id: str,
    acc: str,
    ts: int,
    wait_s: float,
) -> bool:
    """End `acc`, just opened, when its order was returned while it opened
    (a refund or chargeback decided between the check and the opening);
    whether it was ended."""
    if await returned(ord_id) is None:
        return False
    entry = await gateway.publish(ExpireAccount(acc, ts))
    outcome = await gateway.outcome(entry, wait_s)
    return any(e.get("type") == "AccountExpired" for e in outcome.events)
