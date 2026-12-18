"""The purge boundary (audit H4, D-15.122): after the licensed prices are
purged the engine still starts, from a licence-free resume point.

Before, the purge deleted every price and every snapshot, so every start
replayed from record 1 and stopped at the first price
(PricesUnavailableError): the engine could never start again.
"""

import asyncio
from dataclasses import replace

import pytest

from propfirm.journal.codec import digest
from propfirm.journal.inputs import (
    ClosePosition,
    InputRejected,
    InputRejectReason,
    PurgeBoundary,
    StateCheckpointed,
)
from propfirm.journal.machine import (
    CODEC,
    JournalIntegrityError,
    Machine,
    MachineState,
    PricesUnavailableError,
    StoredRecord,
    checkpoint_digest,
)
from propfirm.journal.runner import rebuild, verify_chain
from propfirm.market.guards import FreezeReason
from propfirm.trading.events import (
    DuplicateUpdate,
    OrderRejected,
    PositionOpened,
    SymbolFrozen,
    SymbolResumed,
)
from tests.journal_rig import (
    ACCOUNTS,
    T0,
    Item,
    MemoryJournal,
    MemoryStream,
    boundary_order,
    boundary_price,
    boundary_session,
    observe,
    start,
)

SYM = "EUR/USD"


async def run(items: list[Item]) -> tuple[MemoryJournal, MemoryStream, Machine]:
    store, stream = MemoryJournal(), MemoryStream()
    stream.publish(items)
    runner = await start(store, stream.reader())
    await runner.drain()
    return store, stream, runner.machine


def journaled() -> tuple[MemoryJournal, MemoryStream, dict[str, object]]:
    store, stream, machine = asyncio.run(run(boundary_session()))
    return store, stream, observe(machine)


def decoded(row: StoredRecord) -> tuple[object, ...]:
    events = CODEC.decode(row.record.events)
    assert isinstance(events, tuple)
    return events


def events_of(store: MemoryJournal, kind: str) -> list[tuple[object, ...]]:
    return [decoded(r) for r in store.rows if r.record.kind == kind]


def test_the_boundary_is_refused_while_a_position_or_an_order_needs_a_price() -> None:
    store, _, _ = journaled()
    refused, refused_again, accepted = events_of(store, "PurgeBoundary")
    [first], [second] = refused, refused_again
    assert isinstance(first, InputRejected) and isinstance(second, InputRejected)
    assert first.reason is InputRejectReason.POSITIONS_OPEN
    assert second.reason is InputRejectReason.ORDERS_WORKING
    *frozen, checkpointed = accepted
    assert isinstance(checkpointed, StateCheckpointed)
    assert frozen == [SymbolFrozen(checkpointed.ts, SYM, FreezeReason.NO_PRICE)]
    assert [s.boundary for s in store.snapshots] == [True, False]  # the boundary, a checkpoint


def test_the_boundary_state_holds_nothing_taken_from_a_price() -> None:
    store, _, _ = journaled()
    boundary = next(s for s in store.snapshots if s.boundary)
    record = asyncio.run(store.record(boundary.seq))
    assert record is not None
    assert digest(boundary.state) == checkpoint_digest(record)  # pinned by the chain
    state = CODEC.decode(boundary.state)
    assert isinstance(state, MachineState)
    engine = state.engine
    assert engine.quotes == () and engine.held == () and engine.sequences == ()
    assert engine.positions == () and engine.orders == ()
    assert all(s.changes == () and s.last is None for _, s in engine.spreads)
    assert engine.guards.last_fresh == ()
    assert all(reason is FreezeReason.NO_PRICE for _, reason in engine.guards.reasons)
    assert engine.accounts == tuple((a, size) for a, (_, size) in ACCOUNTS.items())


def test_after_the_purge_the_engine_starts_from_the_boundary() -> None:
    store, stream, live = journaled()
    store.purge_licensed(check=True)
    with pytest.raises(PricesUnavailableError):
        asyncio.run(rebuild(store, full=True))  # the prices before the boundary are gone
    assert asyncio.run(verify_chain(store)) == (live["seq"], live["head"])

    async def restart() -> dict[str, object]:
        runner = await start(store, stream.reader())  # before the fix: PricesUnavailableError
        return observe(runner.machine)

    assert asyncio.run(restart()) == live
    assert observe(asyncio.run(rebuild(store, from_boundary=True))) == live


def test_without_a_boundary_after_the_last_price_the_purge_is_refused() -> None:
    items = boundary_session()
    store, _, _ = asyncio.run(run([*items, boundary_price(6, T0 + 261_000)]))
    with pytest.raises(RuntimeError, match="no purge boundary"):
        store.purge_licensed(check=True)
    store, _, _ = asyncio.run(run([i for i in items if not isinstance(i, PurgeBoundary)]))
    with pytest.raises(RuntimeError, match="no purge boundary"):
        store.purge_licensed(check=True)


def test_after_the_purge_the_new_source_starts_at_sequence_one_and_trades() -> None:
    store, stream, _ = journaled()
    store.purge_licensed(check=True)
    t = T0 + 270_000
    stream.publish(
        [boundary_price(1, t), boundary_price(2, t + 1_000), boundary_order("o3", t + 1_100)]
    )

    async def resume() -> None:
        runner = await start(store, stream.reader())
        await runner.drain()

    asyncio.run(resume())
    after = [decoded(r) for r in store.rows[-3:]]
    assert any(isinstance(e, SymbolResumed) for e in after[0])
    assert not any(isinstance(e, DuplicateUpdate) for events in after for e in events)
    assert any(isinstance(e, PositionOpened) for e in after[2])
    assert not any(isinstance(e, OrderRejected) for e in after[2])
    machine = asyncio.run(rebuild(store, from_boundary=True))
    assert machine.seq == store.rows[-1].record.seq  # the new prices replay too


def test_a_boundary_snapshot_changed_after_the_fact_is_refused() -> None:
    store, _, _ = journaled()
    store.purge_licensed(check=True)
    store.snapshots = [
        replace(s, state=s.state.replace("500000", "900000")) for s in store.snapshots
    ]
    with pytest.raises(JournalIntegrityError, match="does not match its record"):
        asyncio.run(rebuild(store))


def test_the_engine_refuses_to_forget_prices_under_a_position() -> None:
    items = boundary_session()
    cut = next(n for n, i in enumerate(items) if isinstance(i, ClosePosition))
    _, _, machine = asyncio.run(run(items[:cut]))
    with pytest.raises(RuntimeError, match="no position or order"):
        machine.supervisor.engine.forget_prices()
