"""The monthly transparency report (build plan section 10, line 3; D-15.47).

For each of the last `report_months` completed calendar months (UTC), read
from the records when the proof page is read, never typed:

- Payouts paid: how many, and the amount sent, from the operator ledger's
  `payout_paid` entries (the cash that left the firm, the trader's amount
  less the withdrawal charge). The ledger is the record (D-14.16); an entry
  posted late counts in the month it records.
- Payout times: the median and slowest time from the trader's request to
  paid of the payouts paid that month, in whole hours rounded up, the
  median of an even count being the slower of the two middle payouts
  (the proof page's rule, D-15.45). Shown only once `min_payouts` were
  paid in the month.
- Payouts denied: how many, and how many on each ground the employee
  picked (DENIAL_GROUNDS). The written reason, which only the trader reads,
  is never published. A denial recorded before grounds existed counts as
  not given.

The report starts at the month of the first payout ever requested, so a
firm with no payouts yet publishes no empty months. The current month is
never reported: it is not over.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import asyncpg

from propfirm.customers.books import CASH, month_of, month_start, next_month
from propfirm.customers.payout_flow import DENIAL_GROUNDS, NO_GROUND
from propfirm.customers.proof import payout_times
from propfirm.pgschema import check_schema

GROUNDS = (*DENIAL_GROUNDS, NO_GROUND)  # the order grounds are published in


@dataclass(frozen=True, slots=True)
class MonthRecords:
    """What the report is built from, for the months asked about."""

    first_request: int | None  # the first payout ever requested; None: none yet
    paid: Sequence[tuple[int, int]]  # each ledger payout_paid entry: (occurred at, cents sent)
    took: Sequence[tuple[int, int]]  # each payout paid: (paid at, request to paid in ms)
    denied: Sequence[tuple[int, str | None]]  # each denial: (denied at, ground or None)


class TransparencyRecords(Protocol):
    async def read(self, start: int, end: int) -> MonthRecords:
        """The records of [start, end), and the first payout request ever."""
        ...


def previous_month(month: str) -> str:
    year, number = (int(x) for x in month.split("-"))
    return f"{year - 1:04d}-12" if number == 1 else f"{year:04d}-{number - 1:02d}"


def report_months(now: int, first_request: int | None, count: int) -> list[str]:
    """The completed UTC months to report, newest first: at most `count`,
    none before the month of the first payout request, never the current
    month."""
    if first_request is None or count < 1:
        return []
    first = month_of(first_request)
    months: list[str] = []
    month = previous_month(month_of(now))
    while len(months) < count and month >= first:
        months.append(month)
        month = previous_month(month)
    return months


def monthly_reports(
    records: MonthRecords, months: Sequence[str], min_payouts: int
) -> list[dict[str, Any]]:
    """One report per month, in the order given."""
    paid: dict[str, list[int]] = {m: [] for m in months}
    took: dict[str, list[int]] = {m: [] for m in months}
    denied: dict[str, Counter[str]] = {m: Counter() for m in months}
    for at, cents in records.paid:
        if (m := month_of(at)) in paid:
            paid[m].append(cents)
    for at, ms in records.took:
        if (m := month_of(at)) in took:
            took[m].append(ms)
    for at, ground in records.denied:
        if (m := month_of(at)) in denied:
            denied[m][ground if ground in DENIAL_GROUNDS else NO_GROUND] += 1
    out = []
    for m in months:
        times = payout_times(took[m], min_payouts)
        out.append(
            {
                "month": m,
                "payouts_paid": len(paid[m]),
                "amount_paid_cents": sum(paid[m]),
                # None: fewer than min_payouts were paid in the month
                "payout_times": None
                if times is None
                else {
                    "count": times.count,
                    "median_hours": times.median_hours,
                    "slowest_hours": times.slowest_hours,
                },
                "payouts_denied": sum(denied[m].values()),
                "denied_by_ground": [
                    {"ground": g, "count": denied[m][g]} for g in GROUNDS if denied[m][g]
                ],
            }
        )
    return out


def report_span(months: Sequence[str]) -> tuple[int, int]:
    """[start, end) in ms of the months given (newest first)."""
    return month_start(months[-1]), month_start(next_month(months[0]))


class Transparency:
    """The report's records: the operator ledger and the payout records."""

    def __init__(self, pool: asyncpg.Pool, schema: str) -> None:
        self._pool = pool
        self._s = check_schema(schema)

    async def read(self, start: int, end: int) -> MonthRecords:
        s = self._s
        first = await self._pool.fetchval(
            f"SELECT min(ts) FROM {s}.payout_events WHERE kind = 'requested'"
        )
        paid = await self._pool.fetch(
            f"SELECT e.occurred_at, -p.amount_cents AS sent FROM {s}.ops_entries e "
            f"JOIN {s}.ops_postings p ON p.entry_id = e.entry_id "
            f"WHERE e.kind = 'payout_paid' AND p.account = $1 "
            f"AND e.occurred_at >= $2 AND e.occurred_at < $3",
            CASH,
            start,
            end,
        )
        took = await self._pool.fetch(
            f"SELECT paid_at, paid_at - requested_at AS took FROM {s}.payouts "
            f"WHERE status = 'paid' AND paid_at >= $1 AND paid_at < $2 "
            f"AND paid_at >= requested_at",
            start,
            end,
        )
        denied = await self._pool.fetch(
            f"SELECT ts, detail->>'ground' AS ground FROM {s}.payout_events "
            f"WHERE kind = 'denied' AND ts >= $1 AND ts < $2",
            start,
            end,
        )
        return MonthRecords(
            None if first is None else int(first),
            [(int(r["occurred_at"]), int(r["sent"])) for r in paid],
            [(int(r["paid_at"]), int(r["took"])) for r in took],
            [(int(r["ts"]), r["ground"]) for r in denied],
        )
