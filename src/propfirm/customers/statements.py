"""The weekly account statement (D-15.10): an analysis of each trader's
open accounts, emailed once a week after the market closes.

Each Saturday from 06:00 UTC, every registered trader with an open account
(active, or passed and waiting) gets one email covering each such account:
balance and equity, the week's realized result and its trading days, the
best day's share of the week's profit, the room left to the daily and the
maximum loss floors, the profit target still to make, and whether the
consistency rule holds. The week is the seven days before Saturday 00:00
UTC; a trading day belongs to it when it starts (17:00 New York) inside
it. Figures come from the engine's live view and the records, in whole
cents, and say nothing that is not on the trader's dashboard.

A trader turns the statement off or on in the portal (Profile); the
choice is an append-only record and it is on until turned off. A
statement is written to the outbox once per trader and week (a key on
both), so a restart or a second API process never sends it twice; a
round writes at most `BATCH` and the next round continues.
"""

import datetime as dt
from collections.abc import Sequence
from typing import Any, Protocol

import asyncpg

from propfirm.customers.notifications import (
    Notice,
    NoticeSource,
    customer_contact,
    insert_notice,
    item_text,
    usd,
    wording,
)
from propfirm.pgschema import check_schema
from propfirm.settings.notices import Notices

DAY_MS = 86_400_000
WEEK_MS = 7 * DAY_MS
SEND_AFTER_MS = 6 * 3_600_000  # Saturday 06:00 UTC: Friday's close is settled
OPEN = ("active", "passed")
BATCH = 200
STAGES = {"s1": "Stage 1", "s2": "Stage 2", "funded": "Funded"}


class LiveAccounts(Protocol):
    async def account(self, account_id: str) -> dict[str, Any] | None: ...


def period_end(now: int) -> int:
    """The latest Saturday 00:00 UTC at or before `now`."""
    d = dt.datetime.fromtimestamp(now / 1000, tz=dt.UTC)
    saturday = d.date() - dt.timedelta(days=(d.weekday() - 5) % 7)
    start = dt.datetime(saturday.year, saturday.month, saturday.day, tzinfo=dt.UTC)
    return int(start.timestamp() * 1000)


def period_text(end: int) -> str:
    first = dt.datetime.fromtimestamp((end - WEEK_MS) / 1000, tz=dt.UTC)
    last = dt.datetime.fromtimestamp((end - DAY_MS) / 1000, tz=dt.UTC)
    return f"{first.day} {first.strftime('%b')} to {last.day} {last.strftime('%b %Y')}"


def signed(cents: int) -> str:
    return f"+{usd(cents)}" if cents > 0 else usd(cents)


def account_lines(record: Any, view: dict[str, Any], end: int) -> list[str]:
    """One account's part of the statement, from its live view."""
    week = [(d, c) for d, c in view.get("day_pnl", []) if end - WEEK_MS <= d < end]
    result = sum(c for _, c in week)
    gains = [c for _, c in week if c > 0]
    title = f"{record['acc']}  {item_text(record['product_id'], record['size_cents'])}"
    stage = STAGES.get(record["stage"], record["stage"])
    lines = [
        f"{title}, {stage}" + (" (passed, in review)" if view["status"] == "passed" else ""),
        f"  Balance {usd(view['balance_cents'])}, equity {usd(view['equity_cents'])}",
        f"  This week: {signed(result)} over {len(week)} trading "
        + ("day" if len(week) == 1 else "days"),
    ]
    if gains and result > 0:
        share = max(gains) * 100 // sum(gains)  # rounded down: never flatters
        lines.append(f"  Best day: {share}% of the week's profit")
    daily = view["equity_cents"] - view["daily_floor_cents"]
    total = view["equity_cents"] - view["max_floor_cents"]
    lines.append(f"  Room to the daily loss floor {usd(daily)}, to the maximum {usd(total)}")
    target = view.get("target_balance_cents")
    if target is not None:
        left = target - view["balance_cents"]
        lines.append(
            "  Profit target reached" if left <= 0 else f"  Profit target: {usd(left)} to go"
        )
    lines.append(f"  Trading days so far: {view.get('trading_days', 0)}")
    if not view.get("consistency_ok", True):
        lines.append("  Consistency rule: not met yet (see the account's rules page)")
    return lines


def statement_text(blocks: Sequence[list[str]]) -> str:
    return "\n\n".join("\n".join(b) for b in blocks)


class Statements:
    def __init__(
        self,
        pool: asyncpg.Pool,
        schema: str,
        live: LiveAccounts,
        notices: NoticeSource | None = None,
    ) -> None:
        self._pool = pool
        self._s = check_schema(schema)
        self._live = live
        self._notices = notices

    async def wanted(self, cif: str) -> bool:
        on = await self._pool.fetchval(
            f"SELECT wanted FROM {self._s}.statement_choices WHERE cif = $1 "
            f"ORDER BY id DESC LIMIT 1",
            cif,
        )
        return True if on is None else bool(on)

    async def choose(self, cif: str, wanted: bool, now: int) -> None:
        await self._pool.execute(
            f"INSERT INTO {self._s}.statement_choices (cif, wanted, at) VALUES ($1, $2, $3)",
            cif,
            wanted,
            now,
        )

    async def run(self, now: int, limit: int = BATCH) -> int:
        """Write this week's statements not written yet; how many."""
        end = period_end(now)
        if now < end + SEND_AFTER_MS:
            return 0
        s = self._s
        rows = await self._pool.fetch(
            f"SELECT c.cif FROM {s}.cif c WHERE c.status = 'registered' "
            f"AND EXISTS (SELECT 1 FROM {s}.accounts a WHERE a.cif = c.cif) "
            f"AND NOT EXISTS (SELECT 1 FROM {s}.statements t "
            f"WHERE t.cif = c.cif AND t.period_end = $1) ORDER BY c.cif LIMIT $2",
            end,
            limit,
        )
        notices = await wording(self._notices)
        written = 0
        for r in rows:
            written += await self._one(r["cif"], end, now, notices)
        return written

    async def _one(self, cif: str, end: int, now: int, notices: Notices | None) -> int:
        """1 when an email was written; the trader is marked done either way
        (turned off, or no open account), so the next round moves on."""
        s = self._s
        blocks = []
        if await self.wanted(cif):
            for a in await self._pool.fetch(
                f"SELECT acc, product_id, size_cents, stage FROM {s}.accounts "
                f"WHERE cif = $1 ORDER BY acc",
                cif,
            ):
                view = await self._live.account(a["acc"])
                if view is not None and view.get("status") in OPEN:
                    blocks.append(account_lines(a, view, end))
        async with self._pool.acquire() as conn, conn.transaction():
            done = await conn.execute(
                f"INSERT INTO {s}.statements (cif, period_end, accounts, at) "
                f"VALUES ($1, $2, $3, $4) ON CONFLICT DO NOTHING",
                cif,
                end,
                len(blocks),
                now,
            )
            if done.endswith(" 0") or not blocks:
                return 0  # another process wrote it, or nothing to report
            contact = await customer_contact(conn, s, cif)
            if contact is None:
                return 0
            values = {
                "full_name": contact[1],
                "period": period_text(end),
                "accounts": statement_text(blocks),
            }
            subject, body = (notices or Notices()).render("account_statement", values)
            notice = Notice("account_statement", contact[0], subject, body)
            await insert_notice(conn, s, cif, notice, now, {"period_end": end})
            return 1
