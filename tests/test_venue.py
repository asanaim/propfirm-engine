"""The venue interface (build plan step 9, line 1; D-15.66).

The rules supervisor must reach the venue only through `Venue`: a run
through a wrapper that exposes nothing else gives the same events and ledger
as a run on the engine itself, so a buyer's adapter that keeps the interface
plugs in where `OwnVenue` sits.
"""

import random
from typing import cast, get_protocol_members

import pytest

from propfirm.ledger import Entry, Ledger
from propfirm.market.guards import GuardConfig
from propfirm.market.symbols import SYMBOLS
from propfirm.market.synthetic import SyntheticConfig, generate
from propfirm.rules.events import AccountStatus
from propfirm.rules.news import EventScope, RestrictedEvent, trade_blocks
from propfirm.rules.supervisor import Event, RuleSupervisor
from propfirm.trading.engine import OwnVenue, TradingEngine
from propfirm.trading.instruments import default_instruments
from propfirm.trading.venue import OWN, Venue
from tests.test_rules_replay import ACCOUNTS, SYMS, T0, command

MEMBERS = frozenset(get_protocol_members(Venue))


class OnlyTheInterface:
    """Forwards the `Venue` members to a venue and refuses every other
    attribute, counting the calls, so a run shows what the caller needs."""

    def __init__(self, inner: OwnVenue) -> None:
        self._inner = inner
        self.used: set[str] = set()

    def __getattr__(self, name: str) -> object:
        if name not in MEMBERS:
            raise AttributeError(f"{name!r} is not part of the venue interface")
        self.used.add(name)
        return getattr(self._inner, name)


def _venue(ledger: Ledger) -> OwnVenue:
    specs = {s: spec for s, spec in default_instruments().items() if s in SYMS}
    news = [RestrictedEvent("usd", T0 + 60_000, EventScope.CURRENCY, "USD")]
    return OwnVenue(
        specs,
        ledger,
        config_version="rsv-venue",
        guard_config=GuardConfig(default_gap_threshold_ms=5_000),
        trade_blocks=trade_blocks(news, {s: SYMBOLS[s] for s in SYMS}),
    )


def _session(seed: int, wrap: bool) -> tuple[list[Event], tuple[Entry, ...], set[str]]:
    rng = random.Random(seed)
    ledger = Ledger()
    own = _venue(ledger)
    venue: Venue = own
    wrapper = OnlyTheInterface(own)
    if wrap:
        venue = cast(Venue, wrapper)
    sup = RuleSupervisor(venue)
    events: list[Event] = []
    for account, (rules, size) in ACCOUNTS.items():
        events += sup.open_account(account, rules, size, T0)
    feed = SyntheticConfig(seed=f"venue-{seed}", symbols=SYMS, jump_per_mille=30)
    n = 0
    for update in generate(feed, T0, T0 + 240_000):
        events += sup.on_price(update)
        if rng.randrange(3) == 0:
            n += 1
            events += command(sup, rng, n, update.receive_ts)
    if sup.status("C") is AccountStatus.ACTIVE:  # the close-all and lock hooks
        events += sup.void_account("C", "case-1", T0 + 240_001)
    ledger.verify()
    return events, ledger.entries(), wrapper.used


def test_the_engine_is_the_own_venue() -> None:
    assert TradingEngine is OwnVenue  # the earlier name still works
    assert _venue(Ledger()).venue_kind == OWN == "own"


def test_own_venue_has_every_interface_member() -> None:
    missing = sorted(m for m in MEMBERS if not hasattr(OwnVenue, m))
    assert missing == []


def test_every_public_member_of_the_engine_is_in_the_interface() -> None:
    """A new public engine member is either added to `Venue` (a buyer's
    adapter must provide it) or made private: the boundary stays explicit."""
    public = {name for name in vars(OwnVenue) if not name.startswith("_") and name not in MEMBERS}
    assert public == set()


@pytest.mark.parametrize("seed", [0, 1, 2, 3])
def test_the_supervisor_needs_nothing_beyond_the_interface(seed: int) -> None:
    plain_events, plain_ledger, _ = _session(seed, wrap=False)
    events, ledger, used = _session(seed, wrap=True)
    assert events == plain_events
    assert ledger == plain_ledger
    assert {"open_account", "on_price", "place_order", "close_all", "lock_account"} <= used
    assert used <= MEMBERS


def test_the_wrapper_refuses_what_the_interface_does_not_offer() -> None:
    wrapper = OnlyTheInterface(_venue(Ledger()))
    with pytest.raises(AttributeError):
        _ = wrapper._ledger
