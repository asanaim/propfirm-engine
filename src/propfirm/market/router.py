"""Main and backup price providers (rule AC24, D-15.15).

Each provider's connector writes its prices as candidates; the router alone
writes the engine's price input. Per symbol it forwards the active
provider's prices with its own contiguous sequence numbers, so the engine
sees one feed and its guards (delay, gap, quote age, sanity) work as
before.

- Failover: the main provider is active. When it has sent nothing for a
  symbol for `failover_ms` while the backup is fresh, the backup becomes
  active for that symbol.
- Restore: the main provider is active again once it has sent prices
  without a silence of `failover_ms` for `recover_ms` (so a flapping
  provider does not switch back and forth), or at once when the backup
  itself falls silent.
- Divergence: while both are fresh, each main price is compared with the
  backup's latest price at most `divergence_age_ms` older. After
  `divergence_updates` comparisons in a row apart by more than the
  symbol's `divergence_bp` basis points, the symbol is halted: nothing is
  forwarded, so the engine refuses market orders on it once its last price
  is older than the quote age limit and triggers no stop or limit. As many
  comparisons in a row within the limit resume it. A halt also ends when
  the backup falls silent (nothing to compare with).

Both quiet (a closed market) switches nothing. Time comes from the caller:
the receive times of the candidates and the `now` of each tick.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from propfirm._checks import require_int
from propfirm.market.types import PriceUpdate

PROVIDERS = ("twelve_data", "oanda")
NONE = "none"  # no backup provider


class FeedEventKind(StrEnum):
    FAILOVER = "failover"  # the backup became active
    RESTORED = "restored"  # the main became active again
    HALTED = "halted"  # the providers disagree: nothing forwarded
    RESUMED = "resumed"  # they agree again, or the backup fell silent
    SWITCHED = "switched"  # the providers chosen changed (every symbol)


@dataclass(frozen=True, slots=True)
class FeedEvent:
    symbol: str  # "*" for every symbol
    kind: FeedEventKind
    active: str  # the provider active after it
    at: int  # ms UTC
    detail: str


@dataclass(frozen=True, slots=True)
class RouterConfig:
    failover_ms: int = 10_000
    recover_ms: int = 30_000
    divergence_bp: int = 50
    divergence_bp_by_symbol: Mapping[str, int] = field(default_factory=dict)
    divergence_updates: int = 3
    divergence_age_ms: int = 2_000

    def __post_init__(self) -> None:
        require_int("failover_ms", self.failover_ms, minimum=1)
        require_int("recover_ms", self.recover_ms, minimum=0)
        require_int("divergence_bp", self.divergence_bp, minimum=1)
        require_int("divergence_updates", self.divergence_updates, minimum=1)
        require_int("divergence_age_ms", self.divergence_age_ms, minimum=0)
        for name, bp in self.divergence_bp_by_symbol.items():
            require_int(f"divergence_bp for {name}", bp, minimum=1)

    def limit_bp(self, symbol: str) -> int:
        return self.divergence_bp_by_symbol.get(symbol, self.divergence_bp)


@dataclass(frozen=True, slots=True)
class Candidate:
    """One provider's price for one symbol, before the router."""

    provider: str
    symbol: str
    source_ts: int
    receive_ts: int
    price: int  # points
    bid: int | None = None
    ask: int | None = None

    def __post_init__(self) -> None:
        if self.provider not in PROVIDERS:
            raise ValueError(f"unknown provider {self.provider!r}")
        require_int("price", self.price, minimum=1)
        if (self.bid is None) != (self.ask is None):
            raise ValueError("bid and ask come together")


def mid_points(bid: int, ask: int) -> int:
    """The middle of a bid and an ask in points, rounded down (toward the
    bid) when it falls between two points. Named rounding (CLAUDE.md)."""
    return (bid + ask) // 2


def encode_candidate(c: Candidate) -> dict[str, str]:
    row = [c.provider, c.symbol, c.source_ts, c.receive_ts, c.price, c.bid, c.ask]
    return {"c": json.dumps(row)}


def decode_candidate(fields: Mapping[Any, Any]) -> Candidate:
    """From a stream entry (keys and values as bytes or text)."""
    raw = fields.get(b"c", fields.get("c"))
    if raw is None:
        raise ValueError("not a candidate")
    provider, symbol, source_ts, receive_ts, price, bid, ask = json.loads(raw)
    return Candidate(provider, symbol, source_ts, receive_ts, price, bid, ask)


def diverges(main: int, backup: int, limit_bp: int) -> bool:
    """Whether two prices in points are more than `limit_bp` basis points
    apart, measured on the backup's price (exact integers)."""
    return abs(main - backup) * 10_000 > limit_bp * backup


@dataclass(slots=True)
class _Symbol:
    active: str
    seen: dict[str, Candidate] = field(default_factory=dict)
    main_since: int | None = None  # the main's current run without a silence began
    halted: bool = False
    apart: int = 0  # comparisons in a row beyond the limit
    together: int = 0  # comparisons in a row within it


class Router:
    def __init__(
        self,
        main: str,
        backup: str,
        config: RouterConfig,
        seq: Mapping[str, int] | None = None,
        started: int = 0,
    ) -> None:
        self._check(main, backup)
        self.main, self.backup = main, backup
        self.config = config
        self._seq: dict[str, int] = dict(seq or {})
        self._symbols: dict[str, _Symbol] = {}
        self._started = started

    @staticmethod
    def _check(main: str, backup: str) -> None:
        if main not in PROVIDERS:
            raise ValueError(f"unknown main provider {main!r}")
        if backup != NONE and backup not in PROVIDERS:
            raise ValueError(f"unknown backup provider {backup!r}")
        if backup == main:
            raise ValueError("the backup is another provider than the main")

    def resume(self, seq: Mapping[str, int]) -> None:
        """Continue numbering from `seq`, the engine's input as stored. Exactly
        from it: a standby numbered the prices it did not write, so its own
        count runs ahead, and a number skipped is a gap the engine refuses."""
        self._seq = dict(seq)

    def _state(self, symbol: str) -> _Symbol:
        state = self._symbols.get(symbol)
        if state is None:
            state = self._symbols[symbol] = _Symbol(self.main)
        return state

    def choose(self, main: str, backup: str, now: int) -> list[FeedEvent]:
        """Another pair of providers (an approved change): the main is
        active on every symbol and halts end."""
        self._check(main, backup)
        if (main, backup) == (self.main, self.backup):
            return []
        self.main, self.backup = main, backup
        for state in self._symbols.values():
            state.active, state.halted, state.apart, state.together = main, False, 0, 0
            state.main_since = None
        detail = f"main {main}, backup {backup}"
        return [FeedEvent("*", FeedEventKind.SWITCHED, main, now, detail)]

    def offer(self, c: Candidate) -> tuple[PriceUpdate | None, list[FeedEvent]]:
        """The update to forward to the engine (None: none) and what changed."""
        if c.provider not in (self.main, self.backup):
            return None, []
        state = self._state(c.symbol)
        events: list[FeedEvent] = []
        if c.provider == self.main:
            before = state.seen.get(self.main)
            gap = before is None or c.receive_ts - before.receive_ts > self.config.failover_ms
            if state.main_since is None or gap:
                state.main_since = c.receive_ts
        state.seen[c.provider] = c
        if c.provider == self.main:
            events.extend(self._compare(c, state))
        if c.provider != state.active or state.halted:
            return None, events
        seq = self._seq.get(c.symbol, 0) + 1
        self._seq[c.symbol] = seq
        update = PriceUpdate(c.symbol, seq, c.source_ts, c.receive_ts, c.price, c.bid, c.ask)
        return update, events

    def _compare(self, main: Candidate, state: _Symbol) -> list[FeedEvent]:
        other = state.seen.get(self.backup)
        if other is None or main.receive_ts - other.receive_ts > self.config.divergence_age_ms:
            return []
        limit = self.config.limit_bp(main.symbol)
        need = self.config.divergence_updates
        if diverges(main.price, other.price, limit):
            state.apart, state.together = state.apart + 1, 0
        else:
            state.apart, state.together = 0, state.together + 1
        at = main.receive_ts
        if not state.halted and state.apart >= need:
            state.halted = True
            # no prices in the detail: events are kept, prices are licensed
            detail = f"apart by more than {limit} bp for {need} prices in a row"
            return [FeedEvent(main.symbol, FeedEventKind.HALTED, state.active, at, detail)]
        if state.halted and state.together >= need:
            state.halted = False
            detail = f"within {limit} bp for {need} prices"
            return [FeedEvent(main.symbol, FeedEventKind.RESUMED, state.active, at, detail)]
        return []

    def _fresh(self, state: _Symbol, provider: str, now: int) -> bool:
        seen = state.seen.get(provider)
        return seen is not None and now - seen.receive_ts <= self.config.failover_ms

    def tick(self, now: int, symbols: tuple[str, ...] = ()) -> list[FeedEvent]:
        """Failovers, restores and halts that end, at `now`; `symbols`: those
        expected (so a main that never sent one fails over too)."""
        for name in symbols:
            self._state(name)
        events: list[FeedEvent] = []
        silence = self.config.failover_ms
        for name, state in sorted(self._symbols.items()):
            main_fresh = self._fresh(state, self.main, now)
            backup_fresh = self.backup != NONE and self._fresh(state, self.backup, now)
            if state.halted and not backup_fresh:
                state.halted, state.apart, state.together = False, 0, 0
                detail = f"{self.backup} silent: nothing to compare with"
                events.append(FeedEvent(name, FeedEventKind.RESUMED, state.active, now, detail))
            if state.active == self.main:
                main_silent = not main_fresh and now - self._started > silence
                if main_silent and backup_fresh:
                    state.active, state.main_since = self.backup, None
                    detail = f"{self.main} silent for more than {silence} ms"
                    events.append(FeedEvent(name, FeedEventKind.FAILOVER, self.backup, now, detail))
                continue
            since = state.main_since
            steady = main_fresh and since is not None and now - since >= self.config.recover_ms
            if steady or (main_fresh and not backup_fresh):
                state.active = self.main
                detail = (
                    f"{self.main} steady for {self.config.recover_ms} ms"
                    if steady
                    else f"{self.backup} silent"
                )
                events.append(FeedEvent(name, FeedEventKind.RESTORED, self.main, now, detail))
        return events

    def view(self) -> dict[str, dict[str, object]]:
        """Per symbol: the active provider, whether halted, and each
        provider's last receive time."""
        return {
            name: {
                "active": state.active,
                "halted": state.halted,
                "seen": {p: c.receive_ts for p, c in sorted(state.seen.items())},
            }
            for name, state in sorted(self._symbols.items())
        }
