"""The public proof page (build plan step 6; D-15.45).

Three things a trader can check before buying, each read from the records
when the page is read (at most once a minute), never typed:

- Payout times: how long the payouts paid in the last `window_days` took,
  from the trader's request to paid. Shown only once `min_payouts` were
  paid in the window. Times are whole hours rounded up, and the middle of
  an even count is the slower of the two, so the published time is never
  better than the real one.
- Reserve coverage: the ratio K of the reserve to what the firm owes and
  may owe, rounded down to two decimals, and its state (normal, amber, red,
  breach). Never an amount.
- The rule versions in force: each product's stages and their rule set
  versions, the versions every rule outcome records.

A payout delay is already published (D-14.23); the page repeats it.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import asyncpg

from propfirm.pgschema import check_schema
from propfirm.policy import Policy

HOUR_MS = 3_600_000
DAY_MS = 86_400_000
TTL_MS = 60_000  # the page is read from the records at most once a minute


class PaidPayouts(Protocol):
    async def durations(self, since: int) -> list[int]:
        """Request to paid, in milliseconds, of each payout paid at or
        after `since`."""
        ...


@dataclass(frozen=True, slots=True)
class PayoutTimes:
    count: int  # payouts paid in the window
    median_hours: int
    slowest_hours: int


def hours_up(ms: int) -> int:
    """Whole hours, rounded up: 1 ms is 1 hour, 0 is 0."""
    if ms < 0:
        raise ValueError("a duration is never negative")
    return -(-ms // HOUR_MS)


def payout_times(durations_ms: Sequence[int], min_payouts: int) -> PayoutTimes | None:
    """The median and slowest time of the payouts given; None with fewer
    than `min_payouts`. The median of an even count is the upper middle
    value (the slower one), never an average."""
    if len(durations_ms) < max(min_payouts, 1):
        return None
    ordered = sorted(durations_ms)
    return PayoutTimes(
        count=len(ordered),
        median_hours=hours_up(ordered[len(ordered) // 2]),
        slowest_hours=hours_up(ordered[-1]),
    )


def rule_versions(policy: Policy) -> list[dict[str, Any]]:
    """Each product and the rule set version of each of its stages."""
    return [
        {
            "product": p.id,
            "name": p.name,
            "stages": [{"stage": r.stage.value, "rsv_id": r.rsv_id} for r in p.rule_sets],
        }
        for p in policy.products
    ]


class Proof:
    """Paid payouts, read from the payout records."""

    def __init__(self, pool: asyncpg.Pool, schema: str) -> None:
        self._pool = pool
        self._s = check_schema(schema)

    async def durations(self, since: int) -> list[int]:
        rows = await self._pool.fetch(
            f"SELECT paid_at - requested_at AS took FROM {self._s}.payouts "
            f"WHERE status = 'paid' AND paid_at >= $1 AND paid_at >= requested_at",
            since,
        )
        return [int(r["took"]) for r in rows]
