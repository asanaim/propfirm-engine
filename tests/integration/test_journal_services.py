"""Acceptance tests 1 and 4 against PostgreSQL and Valkey.

- Replay: a session journaled to PostgreSQL rebuilds, from a new
  connection, into the state of the live engine, and the stored records
  equal the in-memory reference bit for bit.
- The record cannot be changed through SQL: append-only triggers, and the
  hash chain and replay for whatever gets past them.
- Crash and restart: simulated crashes at every point, then real SIGKILLs
  of an engine process, give the reference journal with nothing pending.
"""

import asyncio
import subprocess
import sys
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import asyncpg
import pytest
import valkey.asyncio as avalkey

from propfirm.journal.machine import (
    JournalIntegrityError,
    PricesUnavailableError,
    StoredRecord,
    source_key,
)
from propfirm.journal.postgres import (
    SCHEMA_VERSION,
    JournalLockedError,
    JournalSchemaError,
    PostgresJournal,
    PurgeRefusedError,
)
from propfirm.journal.runner import rebuild, verify_chain
from propfirm.journal.stream import InputStreamReader, InputStreamWriter
from tests.journal_rig import (
    CONSUMER,
    Crash,
    Fault,
    FaultySource,
    FaultyStore,
    MemoryStream,
    Raw,
    boundary_session,
    observe,
    publish_valkey,
    run_memory,
    session,
    start,
)
from tests.journal_worker import GROUP

pytestmark = pytest.mark.integration

ITEMS = session(0, seconds=120)
REFERENCE, _stream, _runner, _crashes = asyncio.run(run_memory(ITEMS))
REFERENCE_STATE = observe(_runner.machine)
ROOT = Path(__file__).resolve().parents[2]


async def stored_rows(database_url: str, schema: str) -> list[object]:
    """Every record read back through a second connection."""
    reader = await PostgresJournal.connect(database_url, schema)
    try:
        return [r async for r in reader.records()]
    finally:
        await reader.close()


async def journal_live(database_url: str, schema: str) -> dict[str, object]:
    store = await PostgresJournal.connect(database_url, schema)
    try:
        stream = MemoryStream()
        stream.publish(ITEMS)
        runner = await start(store, stream.reader())
        await runner.drain(200)
        return observe(runner.machine)
    finally:
        await store.close()


@asynccontextmanager
async def sql(database_url: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(database_url)
    try:
        yield conn
    finally:
        await conn.close()


# --- acceptance test 1 --------------------------------------------------------------


def test_postgres_journal_rebuilds_the_live_state(database_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        live = await journal_live(database_url, pg_schema)
        assert live == REFERENCE_STATE
        assert await stored_rows(database_url, pg_schema) == REFERENCE.rows
        store = await PostgresJournal.connect(database_url, pg_schema)
        try:
            assert observe(await rebuild(store)) == live
        finally:
            await store.close()

    asyncio.run(scenario())


def test_ledger_is_queryable_and_balances(database_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        live = await journal_live(database_url, pg_schema)
        async with sql(database_url) as conn:
            rows = await conn.fetch(
                f"SELECT account, sum(amount)::bigint AS balance "
                f"FROM {pg_schema}.ledger_postings GROUP BY account"
            )
            unbalanced = await conn.fetchval(
                f"SELECT count(*) FROM (SELECT entry_id FROM {pg_schema}.ledger_postings "
                f"GROUP BY entry_id HAVING sum(amount) <> 0) AS x"
            )
        assert {r["account"]: r["balance"] for r in rows} == live["balances"]
        assert unbalanced == 0

    asyncio.run(scenario())


@pytest.mark.parametrize("table", ["setup", "journal", "ledger_entries", "ledger_postings"])
@pytest.mark.parametrize(
    "statement",
    ["UPDATE {t} SET {c} = {c}", "DELETE FROM {t}", "TRUNCATE {t} CASCADE"],
)
def test_record_tables_are_append_only(
    database_url: str, pg_schema: str, table: str, statement: str
) -> None:
    column = {"setup": "body", "journal": "events", "ledger_entries": "kind"}.get(table, "amount")

    async def scenario() -> None:
        await journal_live(database_url, pg_schema)
        async with sql(database_url) as conn:
            text = statement.format(t=f"{pg_schema}.{table}", c=column)
            with pytest.raises(asyncpg.PostgresError, match="append-only"):
                await conn.execute(text)

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("table", "update"),
    [
        (
            "ledger_postings",
            "UPDATE {s}.ledger_postings SET amount = amount * 2 WHERE entry_id = "
            "(SELECT entry_id FROM {s}.ledger_entries WHERE kind = 'trade_pnl' "
            "ORDER BY journal_seq LIMIT 1)",
        ),
        (
            "journal",
            "UPDATE {s}.journal SET events = '[]' WHERE seq = "
            "(SELECT min(seq) FROM {s}.journal WHERE events LIKE '%PositionOpened%')",
        ),
    ],
)
def test_tampering_behind_disabled_triggers_is_detected(
    database_url: str, pg_schema: str, table: str, update: str
) -> None:
    async def scenario() -> None:
        await journal_live(database_url, pg_schema)
        async with sql(database_url) as conn:
            await conn.execute(f"ALTER TABLE {pg_schema}.{table} DISABLE TRIGGER USER")
            assert await conn.execute(update.format(s=pg_schema)) != "UPDATE 0"
        store = await PostgresJournal.connect(database_url, pg_schema)
        try:
            with pytest.raises(JournalIntegrityError, match="hash does not match"):
                await rebuild(store, full=True)  # the audit replays every record
            with pytest.raises(JournalIntegrityError, match="hash does not match"):
                await verify_chain(store)
        finally:
            await store.close()

    asyncio.run(scenario())


def test_one_writer_per_journal(database_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        first = await PostgresJournal.connect(database_url, pg_schema)
        with pytest.raises(JournalLockedError):
            await PostgresJournal.connect(database_url, pg_schema)
        await first.close()
        second = await PostgresJournal.connect(database_url, pg_schema)
        await second.close()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE {s}.prices SET price = price + 1",
        "UPDATE {s}.price_keys SET secret = secret",
        "UPDATE {s}.snapshots SET state = state",
        "TRUNCATE {s}.snapshots",
    ],
)
def test_licensed_tables_take_no_updates(database_url: str, pg_schema: str, statement: str) -> None:
    async def scenario() -> None:
        await journal_live(database_url, pg_schema)
        async with sql(database_url) as conn:
            with pytest.raises(asyncpg.PostgresError, match="append-only"):
                await conn.execute(statement.format(s=pg_schema))

    asyncio.run(scenario())


def test_start_resumes_from_the_postgres_snapshot(database_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        live = await journal_live(database_url, pg_schema)
        store = await PostgresJournal.connect(database_url, pg_schema)
        try:
            snapshot = await store.latest_snapshot()
            assert snapshot == REFERENCE.snapshots[-1]
            assert observe(await rebuild(store)) == live
            assert observe(await rebuild(store, full=True)) == live
        finally:
            await store.close()

    asyncio.run(scenario())


def test_the_purge_is_refused_without_a_boundary_after_the_last_price(
    database_url: str, pg_schema: str
) -> None:
    """Purging every price and snapshot with no boundary would leave an
    engine that can never start again (audit H4): refused, nothing deleted."""

    async def scenario() -> None:
        live = await journal_live(database_url, pg_schema)
        store = await PostgresJournal.connect(database_url, pg_schema)
        try:
            with pytest.raises(PurgeRefusedError, match="no purge boundary"):
                await store.purge_licensed()
            assert [r async for r in store.records()] == REFERENCE.rows  # prices kept
            assert observe(await rebuild(store)) == live
        finally:
            await store.close()

    asyncio.run(scenario())


def test_purging_licensed_data_keeps_the_journal_and_the_engine_starts(
    database_url: str, pg_schema: str
) -> None:
    """After a purge boundary the purge deletes every price, price key and
    checkpoint snapshot; the boundary stays, and the engine starts from it
    (D-15.122). A full replay still stops at the first purged price."""
    items = boundary_session()

    async def scenario() -> None:
        stream = MemoryStream()
        stream.publish(items)
        store = await PostgresJournal.connect(database_url, pg_schema)
        try:
            runner = await start(store, stream.reader())
            await runner.drain(200)
            live = observe(runner.machine)
            boundary = await store.latest_boundary()
            assert boundary is not None and boundary.boundary
            purged = await store.purge_licensed()
            assert purged == {"prices": 5, "price_keys": 1, "snapshots": 1}
            assert await store.latest_snapshot() == boundary
            with pytest.raises(PricesUnavailableError):
                await rebuild(store, full=True)
            assert observe(await rebuild(store)) == live
            rows = [r async for r in store.records()]
            assert all(r.price is None for r in rows)
            assert await verify_chain(store) == (len(rows), rows[-1].record.hash)
        finally:
            await store.close()
        restarted = await PostgresJournal.connect(database_url, pg_schema)
        try:
            runner = await start(restarted, stream.reader())  # before: PricesUnavailableError
            assert observe(runner.machine) == live
        finally:
            await restarted.close()

    asyncio.run(scenario())


# --- acceptance test 4 --------------------------------------------------------------


async def valkey_session(valkey_url: str) -> tuple[avalkey.Valkey, str]:
    client = avalkey.Valkey.from_url(valkey_url)
    stream = f"test:inputs:{uuid.uuid4().hex}"
    await publish_valkey(client, stream, ITEMS)
    return client, stream


async def finish(
    database_url: str, schema: str, client: avalkey.Valkey, stream: str
) -> dict[str, object]:
    """Restart once more without faults, drain, and check the outcome."""
    store = await connect_retrying(database_url, schema)
    try:
        reader = InputStreamReader(client, stream, GROUP, CONSUMER)
        runner = await start(store, reader)
        await runner.drain(100)
        state = observe(runner.machine)
    finally:
        await store.close()
    assert await stored_rows(database_url, schema) == REFERENCE.rows
    pending = await client.xpending(stream, GROUP)
    assert pending["pending"] == 0
    return state


async def connect_retrying(database_url: str, schema: str) -> PostgresJournal:
    """After a kill, PostgreSQL releases the dead session's lock shortly."""
    deadline = time.monotonic() + 10
    while True:
        try:
            return await PostgresJournal.connect(database_url, schema)
        except JournalLockedError:
            if time.monotonic() > deadline:
                raise
            await asyncio.sleep(0.05)


def test_crash_points_against_valkey_and_postgres(
    valkey_url: str, database_url: str, pg_schema: str
) -> None:
    plan = [
        (Fault.AFTER_READ, 2),
        (Fault.BEFORE_COMMIT, 2),
        (Fault.AFTER_COMMIT, 3),
        (Fault.BEFORE_ACK, 2),
        (Fault.AFTER_ACK, 4),
        (Fault.AFTER_COMMIT, 1),
    ]

    async def scenario() -> None:
        client, stream = await valkey_session(valkey_url)
        try:
            await InputStreamReader(client, stream, GROUP, CONSUMER).ensure_group()
            for fault, at in plan:
                store = await PostgresJournal.connect(database_url, pg_schema)
                try:
                    reader = InputStreamReader(client, stream, GROUP, CONSUMER)
                    runner = await start(
                        FaultyStore(store, fault, at), FaultySource(reader, fault, at)
                    )
                    with pytest.raises(Crash):
                        await runner.drain(25)
                finally:
                    await store.close()  # the process is gone: its session ends
            assert await finish(database_url, pg_schema, client, stream) == REFERENCE_STATE
        finally:
            await client.delete(stream)
            await client.aclose()

    asyncio.run(scenario())


def test_killed_engine_process_recovers(valkey_url: str, database_url: str, pg_schema: str) -> None:
    async def count(conn: asyncpg.Connection) -> int:
        try:
            return int(await conn.fetchval(f"SELECT count(*) FROM {pg_schema}.journal"))
        except asyncpg.UndefinedTableError:
            return 0

    async def run_until(conn: asyncpg.Connection, stream: str, records: int) -> None:
        args = [database_url, pg_schema, valkey_url, stream]
        worker = subprocess.Popen([sys.executable, "-m", "tests.journal_worker", *args], cwd=ROOT)
        try:
            await wait_for(lambda: count(conn), records, worker)
        finally:
            worker.kill()  # SIGKILL: no cleanup, no final commit or ack
            worker.wait()

    async def scenario() -> None:
        client, stream = await valkey_session(valkey_url)
        try:
            async with sql(database_url) as conn:
                total = len(ITEMS)
                for target in (total * k // 10 for k in (1, 2, 3, 4, 5, 6)):
                    await run_until(conn, stream, target)
                killed_at = await count(conn)
                assert total * 6 // 10 <= killed_at < total
            assert await finish(database_url, pg_schema, client, stream) == REFERENCE_STATE
        finally:
            await client.delete(stream)
            await client.aclose()

    asyncio.run(scenario())


async def wait_for(
    value: Callable[[], Awaitable[int]], target: int, worker: subprocess.Popen[bytes]
) -> None:
    deadline = time.monotonic() + 60
    while await value() < target:
        if worker.poll() is not None:
            raise AssertionError(f"worker exited early with {worker.returncode}")
        if time.monotonic() > deadline:
            raise AssertionError("worker made no progress")
        await asyncio.sleep(0.002)


def test_the_price_store_keeps_the_sources_bid_and_ask(database_url: str, pg_schema: str) -> None:
    """D-13.10: bid and ask go into the licensed price store; older rows and
    one-price sources read back with neither; an older schema gains the
    columns on connect."""

    async def scenario() -> None:
        await journal_live(database_url, pg_schema)
        async with sql(database_url) as conn:  # the schema as it was before 13 Nov
            await conn.execute(f"ALTER TABLE {pg_schema}.prices DROP COLUMN bid, DROP COLUMN ask")
        store = await PostgresJournal.connect(database_url, pg_schema)
        try:
            rows = [r async for r in store.records()]
            priced = [r for r in rows if r.price is not None]
            assert priced and all(r.price.bid is None and r.price.ask is None for r in priced)  # type: ignore[union-attr]
            last = rows[-1].record
            template = priced[-1]
            assert template.price is not None
            quoted = replace(
                template.price, bid=template.price.price - 3, ask=template.price.price + 4
            )
            record = replace(
                template.record, seq=last.seq + 1, source_id="9999999999999-0", hash="f" * 64
            )
            await store.append([StoredRecord(record, quoted)])
            back = [r async for r in store.records(after=last.seq)]
            assert [r.price for r in back] == [quoted]
        finally:
            await store.close()

    asyncio.run(scenario())


def test_the_restore_check_reports_an_intact_chain_and_an_identical_replay(
    database_url: str, pg_schema: str
) -> None:
    """`python -m propfirm.service.verify`, the last step of a restore
    (D-15.31): the chain and a full replay; after a purge, the chain and a
    replay from the purge boundary (D-15.122)."""
    from propfirm.service import verify

    async def scenario() -> tuple[dict[str, object], dict[str, object], int]:
        stream = MemoryStream()
        stream.publish(boundary_session())
        store = await PostgresJournal.connect(database_url, pg_schema)
        try:
            runner = await start(store, stream.reader())
            await runner.drain(200)
        finally:
            await store.close()
        before = await verify.verify(database_url, pg_schema)
        store = await PostgresJournal.connect(database_url, pg_schema)
        try:
            boundary = await store.latest_boundary()
            assert boundary is not None
            await store.purge_licensed()
        finally:
            await store.close()
        return before, await verify.verify(database_url, pg_schema), boundary.seq

    before, after, boundary = asyncio.run(scenario())
    assert before["chain"] == "intact" and before["replay"] == "identical"
    assert after == {**before, "replay": f"{verify.FROM_BOUNDARY} {boundary}"}


def test_the_restore_check_fails_on_a_broken_chain(database_url: str, pg_schema: str) -> None:
    from propfirm.service import verify

    async def scenario() -> None:
        await journal_live(database_url, pg_schema)
        async with sql(database_url) as conn:
            # what an attacker with the owner's rights could do: lift the guard
            await conn.execute(f"ALTER TABLE {pg_schema}.journal DISABLE TRIGGER USER")
            await conn.execute(f"UPDATE {pg_schema}.journal SET events = '[]' WHERE seq = 3")
        with pytest.raises(JournalIntegrityError):
            await verify.verify(database_url, pg_schema)

    asyncio.run(scenario())


def test_the_restore_check_command(
    database_url: str,
    pg_schema: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from propfirm.service import verify

    asyncio.run(journal_live(database_url, pg_schema))
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("PROPFIRM_SCHEMA", pg_schema)
    assert verify.main() == 0
    assert '"replay": "identical"' in capsys.readouterr().out
    monkeypatch.setenv("PROPFIRM_SCHEMA", "Not-A-Schema")
    assert verify.main() == 1  # refused before anything is created
    assert '"FAILED"' in capsys.readouterr().out
    monkeypatch.delenv("DATABASE_URL")
    assert verify.main() == 2


def test_the_stream_id_moves_past_the_journal_head_on_start(
    valkey_url: str, database_url: str, pg_schema: str
) -> None:
    """Audit L9 (D-15.140): a stream that lost its state gets its last id
    moved up to the journal head, so new entries come after it; the store
    finds journaled entry ids."""

    async def scenario() -> None:
        client = avalkey.Valkey.from_url(valkey_url)
        stream = f"test:inputs:{uuid.uuid4().hex}"
        try:
            reader = InputStreamReader(client, stream, GROUP, CONSUMER)
            await reader.ensure_group()
            head = "99999999999999-7"  # a head far ahead of Valkey's clock
            await reader.start_after(head)
            await reader.start_after("1-0")  # never moves it back
            first = ITEMS[0]
            assert not isinstance(first, Raw)
            entry = await InputStreamWriter(client, stream).publish(first)
            assert source_key(entry) > source_key(head)
            store = await PostgresJournal.connect(database_url, pg_schema)
            try:
                runner = await start(store, InputStreamReader(client, stream, GROUP, CONSUMER))
                await runner.drain(10)
                assert await store.has_source(entry) and not await store.has_source("1-0")
            finally:
                await store.close()
        finally:
            await client.delete(stream)
            await client.aclose()

    asyncio.run(scenario())


def test_an_engine_refuses_a_journal_schema_newer_than_it_knows(
    database_url: str, pg_schema: str
) -> None:
    """Audit L26 (D-15.140): the schema keeps the version it was brought to;
    an older engine does not write to a schema a newer one changed."""

    async def scenario() -> None:
        store = await PostgresJournal.connect(database_url, pg_schema)
        await store.close()
        conn = await asyncpg.connect(database_url)
        try:
            stored = await conn.fetchval(f"SELECT version FROM {pg_schema}.schema_version")
            assert stored == SCHEMA_VERSION
            await conn.execute(
                f"UPDATE {pg_schema}.schema_version SET version = $1", SCHEMA_VERSION + 1
            )
        finally:
            await conn.close()
        with pytest.raises(JournalSchemaError, match="schema version"):
            await PostgresJournal.connect(database_url, pg_schema)

    asyncio.run(scenario())


def test_the_input_stream_keeps_only_what_a_group_still_needs(valkey_url: str) -> None:
    """Acknowledged entries leave Valkey; pending and unread ones stay, for
    every group (audit M9, D-15.130)."""

    async def scenario() -> None:
        client = avalkey.Valkey.from_url(valkey_url)
        stream = f"test:inputs:{uuid.uuid4().hex}"
        try:
            await publish_valkey(client, stream, ITEMS[:10])
            reader = InputStreamReader(client, stream, GROUP, CONSUMER)
            await reader.ensure_group()
            first = await reader.read(4)
            await reader.ack([m.entry_id for m in first])
            assert await client.xlen(stream) == 6
            held = await reader.read(3)  # read, not yet acknowledged
            assert await reader.trim() == 0
            assert await client.xlen(stream) == 6
            again = InputStreamReader(client, stream, GROUP, CONSUMER)  # a restart
            assert [m.entry_id for m in await again.read(3)] == [m.entry_id for m in held]
            await again.ack([m.entry_id for m in held])
            assert await client.xlen(stream) == 3
            await client.xgroup_create(stream, "late", id="0")  # has read nothing
            await again.ack([m.entry_id for m in await again.read(3)])
            assert await client.xlen(stream) == 3
            await client.xgroup_destroy(stream, "late")
            assert await again.trim() == 3
            assert await client.xlen(stream) == 0
        finally:
            await client.delete(stream)
            await client.aclose()

    asyncio.run(scenario())
