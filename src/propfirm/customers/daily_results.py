"""The account page's statistics and daily results (build plan section 9,
part A, line 1; D-15.67), as FTMO's account page shows them: statistics
tiles, a daily summary table and a month calendar of daily results.

The statistics are those of the trader's analysis (`analysis.summary`) over
the account's closed trades, with the lots traded added. A trade is one
close; its result is its realized profit less its share of the commission.

A day is a trading day, 17:00 New York to 17:00 New York, named by the New
York date it closes on (the day that starts Monday 17:00 is Tuesday's). Its
result is the engine's own daily figure (`day_pnl`: realized profit net of
commission and swaps), the figure the daily loss and the best day rules
read, so a day shown here is the day the rules saw. Its trades, wins,
losses and lots count the closes in it. A day with a commission or a swap
but no close shows with no trades.

A portal view only: nothing here is a rule, decides anything or is
recorded, and the engine never reads it, so replays are unchanged. Money
and lots stay integers (cents, hundredths of a lot); the ratios are those of
`analysis.summary`, rounded there.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from typing import Any

from propfirm.analysis import Trade, summary, trades_from
from propfirm.rules.clock import NEW_YORK, NEW_YORK_17


def closing_date(day: int) -> str:
    """A trading day's id (its 17:00 New York start, ms UTC) as the New York
    date it closes on, "YYYY-MM-DD". The portal's `tradingDayLabel` agrees."""
    start = datetime.fromtimestamp(day // 1000, tz=NEW_YORK)
    return (start.date() + timedelta(days=1)).isoformat()


def _day_pnl(account: Mapping[str, Any]) -> dict[int, int]:
    """The engine's daily figures, rows that are not two whole numbers left
    out (an older or damaged view)."""
    rows = account.get("day_pnl")
    out: dict[int, int] = {}
    if not isinstance(rows, list):
        return out
    for row in rows:
        if isinstance(row, list | tuple) and len(row) == 2 and all(_whole(v) for v in row):
            out[int(row[0])] = int(row[1])
    return out


def statistics(trades: list[Trade]) -> dict[str, Any]:
    """The statistics tiles: the analysis summary and the lots traded."""
    return {**summary(trades), "lots": sum(t.volume for t in trades)}


def daily_rows(trades: Iterable[Trade], day_pnl: Mapping[int, int]) -> list[dict[str, Any]]:
    """One row per trading day with a close or a daily figure, oldest first."""
    by_day: dict[int, list[Trade]] = defaultdict(list)
    for t in trades:
        by_day[NEW_YORK_17.day_start(t.closed)].append(t)
    rows = []
    for day in sorted(set(by_day) | set(day_pnl)):
        closes = by_day.get(day, [])
        rows.append(
            {
                "day": day,
                "date": closing_date(day),
                "trades": len(closes),
                "wins": sum(1 for t in closes if t.result_cents > 0),
                "losses": sum(1 for t in closes if t.result_cents < 0),
                "lots": sum(t.volume for t in closes),
                "result_cents": day_pnl.get(day, sum(t.result_cents for t in closes)),
            }
        )
    return rows


def account_results(
    account: Mapping[str, Any], events: Iterable[Mapping[str, Any]]
) -> dict[str, Any]:
    """The statistics and the daily rows of one account, from its live view
    and its journal events (another account's closes are left out)."""
    acc = account.get("account_id")
    trades = [t for t in trades_from(events) if acc is None or t.account_id == acc]
    return {"stats": statistics(trades), "days": daily_rows(trades, _day_pnl(account))}


def _whole(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)
