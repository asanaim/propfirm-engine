"""The best day rule meter (build plan section 10, line 5; D-15.49).

On an account whose rule set has the consistency rule (1 Step and Instant
today: the best day at most 50 % of the profit), the portal shows how far
the rule is from being met: the best day's share of the profit, and the
days and the symbols that carry the profit.

The period is the one the rule reads:
- on an evaluation stage that needs the rule to pass (`consistency_at_pass`),
  every trading day of the account, as the engine checks it (`applies` is
  "pass");
- on a funded account, the days since the last payout, the payout's own day
  counting only what came after it, as the payout check reads them (D06,
  `applies` is "payout"); every day when there was no payout yet.
The days are the engine's own daily figures (`day_pnl`: realized profit net
of commission and swaps, per 17:00 New York day). The symbols are the same
amounts split by symbol, read from the account's journal events in the
period (closes, commissions and swaps after the last payout), so the days
and the symbols add up to the same profit.

Not modelled: the payout check also joins two days a re-entry links across
the boundary when the consistency gaming detector found one (D-14.30). The
meter shows the days as traded; a joined pair can only make the best day
larger at the payout check.

A portal view only: nothing here is a rule, decides anything or is recorded,
and the engine never reads it, so replays are unchanged.

Rounding (named, explicit): every share is in whole percent rounded up
(`share_percent_up`), so a share shown never understates how much of the
profit one day or one symbol carries; `met` is judged on the exact share
(best * 100 <= limit * total). With a whole percent limit, the best day
shown is at or under the limit exactly when the rule is met.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from fractions import Fraction
from typing import Any, TypeIs

from propfirm.policy import BestDayPolicy, PolicyError, parse_percent

# journal events that move the realized profit a day counts, with the field
# that holds the amount and its sign (the supervisor's `day_pnl`)
_AMOUNTS = {
    "PositionClosed": ("pnl_cents", 1),
    "CommissionCharged": ("commission_cents", -1),
    "SwapCharged": ("swap_cents", -1),
}


def share_percent_up(part: int, total: int) -> int | None:
    """`part` as a share of `total` in whole percent, rounded up; None when
    either is not above zero (a share of a loss means nothing)."""
    if part <= 0 or total <= 0:
        return None
    return -(-part * 100 // total)


def is_met(best: int, total: int, limit: Fraction) -> bool:
    """The consistency rule on exact figures: profit above zero and the best
    day at most `limit` of it (the engine's and the payout check's test)."""
    return total > 0 and best <= limit * total


def period_days(
    day_pnl: Iterable[Sequence[int]], payout_day_pnl: Sequence[int] | None
) -> list[tuple[int, int]]:
    """The days the rule reads, oldest first: every day, or from the last
    payout's day, that day less what it had made before the payout."""
    days = sorted((int(d), int(c)) for d, c in day_pnl)
    if payout_day_pnl is None:
        return days
    paid_day, before = int(payout_day_pnl[0]), int(payout_day_pnl[1])
    return [(d, c - before if d == paid_day else c) for d, c in days if d >= paid_day]


def symbol_pnl(events: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    """Realized profit net of commission and swaps per symbol, from the
    events after the last payout (all of them when there was none)."""
    ordered = sorted(events, key=lambda e: (int(e.get("seq", 0)), int(e.get("idx", 0))))
    start = 0
    for i, event in enumerate(ordered):
        if event.get("type") == "PayoutDebited":
            start = i + 1
    out: dict[str, int] = defaultdict(int)
    for event in ordered[start:]:
        found = _AMOUNTS.get(str(event.get("type")))
        if found is None:
            continue
        field, sign = found
        amount, symbol = event.get(field), event.get("symbol")
        if _whole(amount) and isinstance(symbol, str):
            out[symbol] += sign * amount
    return dict(out)


def _rows(amounts: Iterable[tuple[Any, int]], total: int, key: str) -> list[dict[str, Any]]:
    """Largest profit first; ties by the key, so the order is fixed."""
    ordered = sorted(amounts, key=lambda kv: (-kv[1], kv[0]))
    return [
        {key: k, "cents": cents, "share_percent": share_percent_up(cents, total)}
        for k, cents in ordered
    ]


def best_day_meter(
    account: Mapping[str, Any], events: Iterable[Mapping[str, Any]], policy: BestDayPolicy
) -> dict[str, Any] | None:
    """The meter of one live account, or None: switched off, no consistency
    rule on the account's rule set, or the figures missing (an older
    engine)."""
    if not policy.on:
        return None
    rules = account.get("rules")
    if not isinstance(rules, Mapping) or not rules.get("consistency_percent"):
        return None
    try:
        limit = parse_percent(rules["consistency_percent"], "consistency")
    except PolicyError:
        return None
    assert limit is not None
    day_pnl = account.get("day_pnl")
    if not isinstance(day_pnl, list) or not all(
        isinstance(row, list) and len(row) == 2 and all(_whole(v) for v in row) for row in day_pnl
    ):
        return None
    paid = account.get("payout_day_pnl")
    if paid is not None and not (
        isinstance(paid, list) and len(paid) == 2 and all(_whole(v) for v in paid)
    ):
        return None
    funded = account.get("target_balance_cents", 0) is None
    applies = "payout" if funded else "pass" if rules.get("consistency_at_pass") else "none"

    days = period_days(day_pnl, paid if funded else None)
    total = sum(c for _, c in days)
    best = max(days, key=lambda dc: (dc[1], -dc[0]), default=None)
    best_cents = 0 if best is None else best[1]
    symbols = symbol_pnl(events) if days else {}
    return {
        "limit_percent": rules["consistency_percent"],
        "applies": applies,
        "since_day": days[0][0] if days else None,
        "total_cents": total,
        "best_day": None if best is None else best[0],
        "best_cents": best_cents,
        "best_share_percent": share_percent_up(best_cents, total),
        "met": is_met(best_cents, total, limit),
        "trading_days": len(days),
        "days": _rows(days, total, "day")[: policy.rows],
        "symbols": _rows(symbols.items(), total, "symbol")[: policy.rows],
    }


def _whole(value: object) -> TypeIs[int]:
    return isinstance(value, int) and not isinstance(value, bool)
