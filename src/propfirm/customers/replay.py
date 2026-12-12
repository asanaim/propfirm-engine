"""The breach replay in the portal (owner, 12 Dec 2026: "Replay view in the
portal"; D-15.60).

On a breached account's page the trader sees, on screen only, what led to
the breach: the one minute prices of the symbols traded around it, the
account's fills in that window, and the limit figures the engine decided
on (equity at the breach, the daily and maximum floors, the day's start).

Everything comes from records the platform already keeps and the portal
already shows a signed in trader: the account's journal events
(`account_events`) and the one minute bars (`bars`), both projections of the
journal that a licensed-data purge deletes. Nothing new is stored, so the
replay lasts only as long as the licensed prices do; after a purge the
breach is no longer in the history and no replay is offered. There is no
download: a file the trader keeps is not confirmed as covered by the price
licence (display to signed in users and non-display use; counsel question
C8), so the prices go only to the screen, as the chart's do.

The window: from `minutes_before` the breach, moved earlier to the opening
of any position closed in the window (the trade that led to the breach is
often older), but never more than `max_minutes` before it; to
`minutes_after` the breach (the close-out fills are at the breach itself).
A fill whose position was opened before the window is listed with its
opening, so every closed position shows where it started.

A portal view only: nothing here is a rule, decides anything or is
recorded, and the engine never reads it, so replays are unchanged. No
rounding: every figure is an integer the records hold.
"""

from collections.abc import Iterable, Mapping
from typing import Any

from propfirm.policy import ReplayPolicy

MINUTE_MS = 60_000

_FILLS = ("PositionOpened", "PositionClosed")


def _order(event: Mapping[str, Any]) -> tuple[int, int]:
    return int(event.get("seq", 0)), int(event.get("idx", 0))


def last_breach(events: Iterable[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """The account's breach (the last one, in journal order), or None."""
    found: Mapping[str, Any] | None = None
    for event in sorted(events, key=_order):
        if event.get("type") == "AccountBreached":
            found = event
    return found


def replay_window(
    breach_ts: int, earliest_open: int | None, policy: ReplayPolicy
) -> tuple[int, int]:
    """The window's first and last moment, ms UTC, both included."""
    start = breach_ts - policy.minutes_before * MINUTE_MS
    if earliest_open is not None:
        start = min(start, earliest_open)
    start = max(start, breach_ts - policy.max_minutes * MINUTE_MS)
    return start, breach_ts + policy.minutes_after * MINUTE_MS


def bars_request(start: int, end: int) -> tuple[int, int]:
    """The one minute bars that cover [start, end]: how many, and the bound
    they start before (the history reader's `limit` and `before`)."""
    first = start - start % MINUTE_MS
    before = end - end % MINUTE_MS + MINUTE_MS
    return (before - first) // MINUTE_MS, before


def bars_in(bars: Iterable[Mapping[str, int]], start: int, end: int) -> list[dict[str, int]]:
    """The bars whose minute overlaps [start, end], oldest first."""
    first = start - start % MINUTE_MS
    return [dict(b) for b in bars if first <= int(b["time"]) <= end]


def _fill(event: Mapping[str, Any]) -> dict[str, Any]:
    closing = event.get("type") == "PositionClosed"
    return {
        "ts": int(event["ts"]),
        "fill": "close" if closing else "open",
        "position_id": str(event["position_id"]),
        "symbol": str(event["symbol"]),
        "side": str(event["side"]),
        "volume": int(event["volume"]),
        "price": int(event["close_price"] if closing else event["price"]),
        "pnl_cents": int(event["pnl_cents"]) if closing else None,
        "reason": str(event["reason"]) if closing else None,
    }


def breach_replay(
    events: Iterable[Mapping[str, Any]], policy: ReplayPolicy
) -> dict[str, Any] | None:
    """The replay of one account without its prices (the route adds the
    bars of `symbols`), or None: switched off, or no breach in the history
    (none happened, or the licensed data was purged)."""
    if not policy.on:
        return None
    ordered = sorted(events, key=_order)
    breach = last_breach(ordered)
    if breach is None:
        return None
    at = int(breach["ts"])
    stop = _order(breach)
    # the day the breach fell in: the last reset recorded before it
    day: Mapping[str, Any] | None = None
    for event in ordered:
        if _order(event) >= stop:
            break
        if event.get("type") == "DayStarted":
            day = event
    fills = [e for e in ordered if e.get("type") in _FILLS and "position_id" in e]
    opened = {str(e["position_id"]): e for e in fills if e["type"] == "PositionOpened"}
    # widen the window to the openings of the positions closed in it, then
    # take the closes in the wider window too
    first, end = replay_window(at, None, policy)
    closed = [e for e in fills if e["type"] == "PositionClosed" and first <= int(e["ts"]) <= end]
    starts = [int(opened[p]["ts"]) for p in {str(e["position_id"]) for e in closed} if p in opened]
    start, end = replay_window(at, min(starts) if starts else None, policy)
    closed_ids = {
        str(e["position_id"])
        for e in fills
        if e["type"] == "PositionClosed" and start <= int(e["ts"]) <= end
    }
    trades = [
        _fill(e)
        for e in fills
        if start <= int(e["ts"]) <= end
        or (e["type"] == "PositionOpened" and str(e["position_id"]) in closed_ids)
    ]
    return {
        "breach": {
            "ts": at,
            "reasons": [str(r) for r in breach.get("reasons", [])],
            "equity_cents": int(breach["equity_cents"]),
            "daily_floor_cents": int(breach["daily_floor_cents"]),
            "max_floor_cents": int(breach["max_floor_cents"]),
            "rsv_id": str(breach["rsv_id"]),
        },
        "day": None
        if day is None
        else {
            "ts": int(day["ts"]),
            "base_cents": int(day["base_cents"]),
            "daily_floor_cents": int(day["daily_floor_cents"]),
            "max_floor_cents": int(day["max_floor_cents"]),
        },
        "window": {"start": start, "end": end},
        "interval": "1m",
        "trades": trades,
        "symbols": sorted({t["symbol"] for t in trades}),
    }
