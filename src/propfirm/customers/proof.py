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

The public payout list (plan section 10, line 2; D-15.46): the last
`list_size` payouts paid in the window, newest first, each with the day it
was paid, the trader as first name and last initial ("Ada L."), the amount
sent, the coin and network, and the transaction hash. A hash is shown only
when it has the form of a chain transaction hash; a reference typed by
staff that has another form is left off, the payout stays listed. Traders
who opted out of public lists (the leaderboard choice, now covering both)
and erased customers are never listed.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import asyncpg

from propfirm.customers.leaderboard import display_name
from propfirm.pgschema import check_schema
from propfirm.policy import Policy

HOUR_MS = 3_600_000
DAY_MS = 86_400_000
TTL_MS = 60_000  # the page is read from the records at most once a minute


# A transaction hash as chains write it: 64 hex digits, with 0x on EVM chains
# (ERC20, BEP20, POLYGON), without on TRON (TRC20)
TX_HASH = re.compile(r"(0x)?[0-9a-fA-F]{64}")


@dataclass(frozen=True, slots=True)
class PaidPayout:
    """One paid payout as the records hold it, before it is made public."""

    paid_at: int
    full_name: str
    net_cents: int  # what was sent: the trader's amount less the method's charge
    currency: str
    network: str
    tx: str | None  # the provider's or staff's transaction reference


class PaidPayouts(Protocol):
    async def durations(self, since: int) -> list[int]:
        """Request to paid, in milliseconds, of each payout paid at or
        after `since`."""
        ...

    async def latest(self, since: int, limit: int) -> list[PaidPayout]:
        """The last `limit` payouts paid at or after `since`, newest first,
        of traders who may be listed in public."""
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


def public_tx(ref: str | None) -> str | None:
    """The reference if it is a chain transaction hash, else None."""
    if ref is None:
        return None
    ref = ref.strip()
    return ref if TX_HASH.fullmatch(ref) else None


def payout_list(paid: Sequence[PaidPayout]) -> list[dict[str, Any]]:
    """The public rows: first name and last initial only, never the full
    name, the wallet address or the account."""
    return [
        {
            "paid_at": p.paid_at,
            "name": display_name(p.full_name),
            "amount_cents": p.net_cents,
            "currency": p.currency,
            "network": p.network,
            "tx": public_tx(p.tx),
        }
        for p in paid
    ]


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

    async def latest(self, since: int, limit: int) -> list[PaidPayout]:
        s = self._s
        rows = await self._pool.fetch(
            f"SELECT p.paid_at, c.full_name, p.trader_amount_cents - p.charge_cents AS net, "
            f"p.currency, w.network, (SELECT e.detail->>'tx' FROM {s}.payout_events e "
            f"WHERE e.po = p.po AND e.kind = 'paid' ORDER BY e.id DESC LIMIT 1) AS tx "
            f"FROM {s}.payouts p JOIN {s}.cif c ON c.cif = p.cif "
            f"JOIN {s}.wallets w ON w.wal = p.wal "
            f"WHERE p.status = 'paid' AND p.paid_at >= $1 "
            f"AND {s}.leaderboard_shown(p.cif) AND c.subject NOT LIKE 'erased:%' "
            f"ORDER BY p.paid_at DESC, p.po DESC LIMIT $2",
            since,
            limit,
        )
        return [
            PaidPayout(
                int(r["paid_at"]),
                r["full_name"],
                int(r["net"]),
                r["currency"],
                r["network"],
                r["tx"],
            )
            for r in rows
        ]
