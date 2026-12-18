"""The venue interface: where trades are executed (build plan step 9, line 1).

The rules supervisor, the journal and the services talk to a `Venue`, never
to a concrete engine. Today there is one venue, `OwnVenue` (the simulated
order engine in `propfirm.trading.engine`), and every journal replays on it
unchanged. A licensed buyer who executes on a real market (D-13.11) or on a
platform (cTrader, DXtrade, Match Trader, MT5 through a broker; D-13.12)
adds an adapter that satisfies this interface; none is built until a buyer
commits.

Contract an adapter must keep, because the rules and the journal rely on it:

- Every input carries its own time (`ts`, or the update's times); a venue
  never reads a clock. Venue time (`now`) is the latest input time seen.
- Every call that changes something returns the events it caused, in
  order, as `EngineEvent`s; refusals are `OrderRejected` events, not
  exceptions. Invalid arguments (unknown account, wrong type) raise.
- Money moves through the `Ledger` given to the venue, in integer cents:
  account funding, realised P&L, commission, swaps, payouts, corrections and
  allocations. `balance` and `equity` are read from it and from the
  venue's own unrealised P&L.
- `close_all` and `lock_account` are the rules hooks: they act at once,
  through freezes and news blocks, so a breach always closes the account.
- `state` and `restore` give a snapshot the journal can store and load;
  `EngineState` is the shape today, so an adapter whose state differs
  changes this signature and the journal's snapshot together.
- Same inputs give the same events and ledger (deterministic replay). An
  adapter whose fills come from outside must record them as inputs to the
  journal, so a replay reads them instead of asking the market again.
"""

from collections.abc import Iterable
from fractions import Fraction
from typing import TYPE_CHECKING, Protocol

from propfirm.market.guards import GuardConfig
from propfirm.market.spread import NewsWindow, Quote
from propfirm.market.symbols import SymbolSpec
from propfirm.market.types import PriceUpdate
from propfirm.trading.events import CloseReason, EngineEvent
from propfirm.trading.instruments import InstrumentSpec
from propfirm.trading.orders import OrderRequest, PendingOrder, Position, Side, TrailingOrder
from propfirm.trading.risk import RiskLimits

if TYPE_CHECKING:
    from propfirm.trading.engine import EngineState, OwnVenue

OWN = "own"  # the kind of the simulated venue in this repository


class Venue(Protocol):
    """Everything the rules supervisor, the journal and the services use from
    the place where trades are executed. See the module text for the
    contract."""

    # --- identity -----------------------------------------------------------

    @property
    def venue_kind(self) -> str:
        """`own` for the simulated engine; an adapter names its own."""
        ...

    # --- accounts -----------------------------------------------------------

    def open_account(
        self, account_id: str, initial_balance_cents: int, ts: int
    ) -> list[EngineEvent]: ...

    def set_news_restricted(self, account_id: str, restricted: bool) -> None: ...

    def set_news_strict(self, account_id: str, strict: bool) -> None: ...

    def set_break_bound(self, account_id: str, bound: bool) -> None: ...

    def set_leverage_cap(self, account_id: str, cap: Fraction | None) -> None: ...

    def set_swap_free(self, account_id: str, nights: int) -> None: ...

    def lock_account(self, account_id: str, ts: int) -> list[EngineEvent]: ...

    def unlock_account(self, account_id: str, ts: int) -> list[EngineEvent]: ...

    # --- market and time ----------------------------------------------------

    def on_price(self, update: PriceUpdate) -> list[EngineEvent]: ...

    def advance(self, ts: int) -> list[EngineEvent]: ...

    def rollover(self, reset: int, weekday: int) -> list[EngineEvent]: ...

    def on_outage(self, ts: int) -> list[EngineEvent]: ...

    def schedule_news(self, event_id: str, window: NewsWindow, ts: int) -> list[EngineEvent]: ...

    def cancel_news(self, event_id: str, ts: int) -> list[EngineEvent]: ...

    def check_reconfigure(
        self,
        config_version: str,
        instruments: Iterable[InstrumentSpec],
        *,
        allow_same: bool = False,
    ) -> str | None: ...

    def reconfigure(
        self,
        config_version: str,
        instruments: Iterable[InstrumentSpec],
        guard: GuardConfig | None,
        ts: int,
    ) -> list[EngineEvent]: ...

    def set_risk_limits(self, limits: RiskLimits, ts: int) -> list[EngineEvent]: ...

    # --- orders and positions -----------------------------------------------

    def place_order(self, request: OrderRequest, ts: int) -> list[EngineEvent]: ...

    def cancel_order(self, account_id: str, order_id: str, ts: int) -> list[EngineEvent]: ...

    def place_trailing_entry(
        self,
        order_id: str,
        account_id: str,
        symbol: str,
        side: Side,
        volume: int,
        distance: int,
        step: int,
        ts: int,
    ) -> list[EngineEvent]: ...

    def set_trailing_stop(
        self,
        order_id: str,
        account_id: str,
        position_id: str,
        distance: int,
        step: int,
        ts: int,
    ) -> list[EngineEvent]: ...

    def close_position(
        self, account_id: str, position_id: str, ts: int, volume: int | None = None
    ) -> list[EngineEvent]: ...

    def modify_stops(
        self,
        account_id: str,
        position_id: str,
        stop_loss: int | None,
        take_profit: int | None,
        ts: int,
    ) -> list[EngineEvent]: ...

    def close_all(self, account_id: str, ts: int, reason: CloseReason) -> list[EngineEvent]: ...

    # --- money outside trading ----------------------------------------------

    def debit_payout(self, account_id: str, amount_cents: int, payout: str, ts: int) -> None: ...

    def correct_balance(
        self, account_id: str, amount_cents: int, correction: str, ts: int
    ) -> None: ...

    def add_allocation(self, account_id: str, amount_cents: int, scaling: str, ts: int) -> None: ...

    def has_entry(self, entry_id: str) -> bool: ...

    # --- queries ------------------------------------------------------------

    @property
    def now(self) -> int: ...

    @property
    def config_version(self) -> str: ...

    @property
    def instruments(self) -> dict[str, InstrumentSpec]: ...

    @property
    def guard_config(self) -> GuardConfig: ...

    @property
    def symbols(self) -> frozenset[str]: ...

    @property
    def symbol_specs(self) -> dict[str, SymbolSpec]: ...

    @property
    def risk_limits(self) -> RiskLimits: ...

    def news_event(self, event_id: str) -> NewsWindow | None: ...

    def knows_news(self, event_id: str) -> bool: ...

    def news_events_at(self, symbol: str) -> tuple[str, ...]: ...

    def calendar(self) -> tuple[tuple[str, NewsWindow], ...]: ...

    def quote(self, symbol: str) -> Quote | None: ...

    def is_frozen(self, symbol: str) -> bool: ...

    def is_open(self, symbol: str) -> bool: ...

    def is_blocked(self, symbol: str) -> bool: ...

    def is_blocked_for(self, account_id: str, symbol: str) -> bool: ...

    def next_break(self, symbol: str) -> tuple[int, int, int] | None: ...

    def is_locked(self, account_id: str) -> bool: ...

    def balance(self, account_id: str) -> int: ...

    def unrealized_pnl(self, account_id: str) -> int: ...

    def equity(self, account_id: str) -> int: ...

    def floating(self, account_id: str) -> tuple[tuple[str, int, int], ...]: ...

    def used_margin(self, account_id: str) -> int: ...

    def free_margin(self, account_id: str) -> int: ...

    def accounts_priced_by(self, symbol: str) -> set[str]: ...

    def positions(self, account_id: str) -> tuple[Position, ...]: ...

    def pending_orders(self, account_id: str) -> tuple[PendingOrder, ...]: ...

    def trailing_orders(self, account_id: str) -> tuple[tuple[TrailingOrder, int], ...]: ...

    def has_working_orders(self, account_id: str) -> bool: ...

    # --- snapshot -----------------------------------------------------------

    def state(self) -> EngineState: ...

    def restore(self, state: EngineState) -> None: ...

    def forget_prices(self) -> list[EngineEvent]:
        """Drop every value taken from a price; only with no position or
        working order (purge boundary, D-15.122)."""
        ...


if TYPE_CHECKING:  # the type checker proves OwnVenue keeps the interface

    def _own_is_a_venue(v: OwnVenue) -> Venue:
        return v
