"""The engine's current state, published to Valkey for the API.

After each batch (at most every `publish_ms`) the engine process writes:

    {prefix}:head            journal seq and hash, engine time, trading
                             conditions in force
    {prefix}:hours           trading hours in force per symbol
    {prefix}:account:{id}    one account: status, balance, equity, margin,
                             floors and limits, the next reset and the
                             daily floor from then, target, trading days,
                             positions, pending orders, trailing orders
                             (current level, its last move and when), and
                             the numbers of its own
                             rule-set version (it may be older than the
                             catalogue's)
    {prefix}:quotes          hash: symbol -> current bid/ask, frozen, blocked
    {prefix}:news            restricted events not over yet (the calendar)

This is a cache, never a record: the journal decides and keeps everything,
and a restart republishes it. It holds quotes and fill prices, which come
from licensed prices, so it is flushed with every licensed-data purge.

Limit [DEFAULT]: every account is republished on each publish; fine for
P2 volumes, to be narrowed to changed accounts before load test 6.
"""

import json
from typing import Any

import valkey.asyncio as avalkey

from propfirm.journal.conditions import described
from propfirm.journal.machine import CODEC, Machine
from propfirm.policy import rule_set_view
from propfirm.service.jsonview import view


def _dumps(data: object) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"))


def account_view(machine: Machine, account_id: str) -> dict[str, Any]:
    sup = machine.supervisor
    engine = sup.engine
    daily_floor, max_floor = sup.floors(account_id)
    daily_limit, max_limit = sup.limits(account_id)
    next_reset, next_daily_floor = sup.next_reset(account_id)
    equity = engine.equity(account_id)
    used = engine.used_margin(account_id)
    return {
        "account_id": account_id,
        "rsv_id": sup.rule_set(account_id).rsv_id,
        "status": sup.status(account_id).value,
        "locked": engine.is_locked(account_id),
        "balance_cents": engine.balance(account_id),
        "equity_cents": equity,
        "used_margin_cents": used,
        "free_margin_cents": equity - used,
        "initial_balance_cents": sup.initial_balance(account_id),
        "daily_floor_cents": daily_floor,
        "max_floor_cents": max_floor,
        "daily_loss_limit_cents": daily_limit,
        "max_loss_limit_cents": max_limit,
        # before the 17:00 New York reset: the floor from then if equity stays
        "next_reset_ts": next_reset,
        "next_daily_floor_cents": next_daily_floor,
        "consistency_ok": sup.consistency_ok(account_id),
        "target_balance_cents": sup.target(account_id),  # None: no target (funded)
        "rules": rule_set_view(sup.rule_set(account_id)),  # this account's own version
        "trading_days": sup.trading_days(account_id),
        "trading_day_ids": list(sup.trading_day_ids(account_id)),
        "day_pnl": [[day, cents] for day, cents in sup.day_pnl(account_id)],
        # the last payout's day and that day's P&L before it (D06): None
        # before the first payout
        "payout_day_pnl": list(last) if (last := sup.last_payout(account_id)) else None,
        "positions": _positions(machine, account_id),
        "pending_orders": view(engine.pending_orders(account_id)),
        "trailing_orders": _trailing(machine, account_id),
        "engine_ts": engine.now,
        "journal_seq": machine.seq,
    }


def _positions(machine: Machine, account_id: str) -> list[dict[str, Any]]:
    """Open positions with the price each would close at now and its P&L."""
    engine = machine.supervisor.engine
    floating = {pid: (price, pnl) for pid, price, pnl in engine.floating(account_id)}
    out = []
    for position in engine.positions(account_id):
        data = view(position)
        assert isinstance(data, dict)
        price, pnl = floating[position.position_id]
        out.append({**data, "current_price": price, "pnl_cents": pnl})
    return out


def _trailing(machine: Machine, account_id: str) -> list[dict[str, Any]]:
    """Working trailing orders, in placement order: each with its current
    level and the engine time and price update id of its last move (or of
    its placement, `moved_at` equal to `placed_at`)."""
    out = []
    for order, placed_at in machine.supervisor.engine.trailing_orders(account_id):
        data = view(order)
        assert isinstance(data, dict)
        out.append({**data, "placed_at": placed_at})
    return out


def news_view(machine: Machine) -> list[dict[str, Any]]:
    """Restricted events not over yet: no trade opens or closes on the
    listed symbols inside the window (M13)."""
    engine = machine.supervisor.engine
    return [
        {
            "event_id": event_id,
            "start_ts": window.start_ts,
            "end_ts": window.end_ts,
            "symbols": sorted(window.symbols),
        }
        for event_id, window in engine.calendar()
        if window.end_ts > engine.now
    ]


def quote_views(machine: Machine) -> dict[str, dict[str, Any]]:
    engine = machine.supervisor.engine
    out: dict[str, dict[str, Any]] = {}
    for symbol in sorted(engine.symbols):
        quote = engine.quote(symbol)
        out[symbol] = {
            "symbol": symbol,
            "bid": quote.bid if quote else None,
            "ask": quote.ask if quote else None,
            "mid": quote.mid if quote else None,
            "seq": quote.seq if quote else None,
            "source_ts": quote.source_ts if quote else None,
            "receive_ts": quote.receive_ts if quote else None,
            "digits": engine.symbol_specs[symbol].digits,
            "frozen": engine.is_frozen(symbol),
            "open": engine.is_open(symbol),  # inside its trading hours
            "blocked": engine.is_blocked(symbol),
        }
    return out


def conditions_view(machine: Machine) -> dict[str, Any]:
    """The trading conditions the engine applies now: public values only."""
    engine = machine.supervisor.engine
    return {
        "config_version": engine.config_version,
        "symbols": {name: described(i) for name, i in sorted(engine.instruments.items())},
    }


def hours_view(machine: Machine) -> str:
    """The weekly sessions and closures in force, per symbol (the synthetic
    development feeder follows them, not the file's)."""
    instruments = machine.supervisor.engine.instruments
    return CODEC.encode({n: i.hours for n, i in instruments.items() if i.hours is not None})


# the sweep: every account is written at least once every this many
# publishes (with publish_ms 250: every 5 s), so a view that changes with the
# clock alone is never older than that (D-15.95)
SWEEP_TICKS = 20
# account views written per publish at most (D-15.95): bounds how long one
# publish holds the engine; the rest wait in order for the next publishes
MAX_ACCOUNTS = 400


class LivePublisher:
    def __init__(self, client: avalkey.Valkey, prefix: str) -> None:
        self._client = client
        self._prefix = prefix
        self._swept = False  # the first publishes write every account
        self._cursor = 0
        self._pending: dict[str, None] = {}  # account ids waiting, oldest first

    async def publish(self, machine: Machine, *, full: bool = False) -> None:
        """Publish the head, the quotes, the hours and the news, and at most
        `MAX_ACCOUNTS` account views: first those that may have changed since
        they were last written (oldest first), then the next slice of the
        sweep, so every account is refreshed at least every `SWEEP_TICKS`
        publishes when the queue is empty (D-15.95). `full`: every account.
        Before D-15.95 every account was written on each publish, which held
        the engine for some 700 ms at 5,000 accounts (acceptance test 6)."""
        p = self._prefix
        touched, every = machine.take_touched()
        accounts = machine.supervisor.accounts()
        if every or not self._swept:
            self._pending.update(dict.fromkeys(accounts))
            self._swept = True
        self._pending.update(dict.fromkeys(sorted(touched)))
        if accounts and len(self._pending) < MAX_ACCOUNTS:
            step = -(-len(accounts) // SWEEP_TICKS)
            start = self._cursor % len(accounts)
            self._pending.update(dict.fromkeys(accounts[start : start + step]))
            self._cursor = start + step
        if full:
            chosen: list[str] = list(accounts)
            self._pending.clear()
        else:
            chosen = list(self._pending)[:MAX_ACCOUNTS]
            for account_id in chosen:
                del self._pending[account_id]
        known = set(accounts)
        chosen = [a for a in chosen if a in known]
        pipe = self._client.pipeline(transaction=True)
        head = {
            "seq": machine.seq,
            "hash": machine.head,
            "engine_ts": machine.supervisor.engine.now,
            "conditions": conditions_view(machine),  # rule AC03
        }
        pipe.set(f"{p}:head", _dumps(head))
        pipe.set(f"{p}:hours", hours_view(machine))
        for account_id in chosen:
            pipe.set(f"{p}:account:{account_id}", _dumps(account_view(machine, account_id)))
        quotes = {symbol: _dumps(q) for symbol, q in quote_views(machine).items()}
        pipe.hset(f"{p}:quotes", mapping=quotes)
        pipe.set(f"{p}:news", json.dumps(news_view(machine), sort_keys=True, separators=(",", ":")))
        await pipe.execute()

    async def flush(self) -> int:
        """Delete everything published (licensed-data purge); return keys deleted."""
        deleted = 0
        async for key in self._client.scan_iter(match=f"{self._prefix}:*"):
            deleted += int(await self._client.delete(key))
        return deleted


class LiveReader:
    def __init__(self, client: avalkey.Valkey, prefix: str) -> None:
        self._client = client
        self._prefix = prefix

    async def head(self) -> dict[str, Any] | None:
        return _loads(await self._client.get(f"{self._prefix}:head"))

    async def account(self, account_id: str) -> dict[str, Any] | None:
        return _loads(await self._client.get(f"{self._prefix}:account:{account_id}"))

    async def news(self) -> list[dict[str, Any]]:
        raw = await self._client.get(f"{self._prefix}:news")
        if raw is None:
            return []
        data = json.loads(raw.decode() if isinstance(raw, bytes) else str(raw))
        return data if isinstance(data, list) else []

    async def quotes(self) -> dict[str, dict[str, Any]]:
        key = f"{self._prefix}:quotes"
        raw: dict[Any, Any] = await self._client.hgetall(key)  # type: ignore[misc]
        out: dict[str, dict[str, Any]] = {}
        for symbol, value in raw.items():
            loaded = _loads(value)
            if loaded is not None:
                out[symbol.decode() if isinstance(symbol, bytes) else str(symbol)] = loaded
        return out


def _loads(raw: object) -> dict[str, Any] | None:
    if raw is None:
        return None
    text = raw.decode() if isinstance(raw, bytes) else str(raw)
    data = json.loads(text)
    return data if isinstance(data, dict) else None
