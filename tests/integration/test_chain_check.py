"""Audit L12 (D-15.140): the engine re-reads its journal's hash chain while
it runs, on a read-only connection beside the writer."""

import asyncio
import uuid

import asyncpg
import pytest
import valkey.asyncio as avalkey

from propfirm.journal.machine import JournalIntegrityError
from propfirm.journal.postgres import PostgresJournal
from propfirm.journal.runner import verify_chain
from propfirm.journal.stream import InputStreamReader
from propfirm.service.engine import check_chain
from tests.journal_rig import CONSUMER, publish_valkey, session, start
from tests.journal_worker import GROUP

ITEMS = session(0, seconds=60)


def test_the_chain_is_checked_beside_the_writer_and_a_change_is_found(
    valkey_url: str, database_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        client = avalkey.Valkey.from_url(valkey_url)
        stream = f"test:inputs:{uuid.uuid4().hex}"
        try:
            await publish_valkey(client, stream, ITEMS)
            reader = InputStreamReader(client, stream, GROUP, CONSUMER)
            await reader.ensure_group()
            store = await PostgresJournal.connect(database_url, pg_schema)  # the writer
            try:
                runner = await start(store, reader)
                await runner.drain(100)
                journal = runner.machine.fingerprint
                records, _ = await verify_chain(store)
                assert await check_chain(database_url, pg_schema, journal, None) == records
                view = await PostgresJournal.reader(database_url, pg_schema)
                try:
                    with pytest.raises(asyncpg.ReadOnlySQLTransactionError):
                        await view.init_setup("x")  # read only
                finally:
                    await view.close()
                conn = await asyncpg.connect(database_url)
                try:  # an owner of the table changes one record
                    await conn.execute(f"ALTER TABLE {pg_schema}.journal DISABLE TRIGGER USER")
                    await conn.execute(f"UPDATE {pg_schema}.journal SET ts = ts + 1 WHERE seq = 2")
                    await conn.execute(f"ALTER TABLE {pg_schema}.journal ENABLE TRIGGER USER")
                finally:
                    await conn.close()
                with pytest.raises(JournalIntegrityError):
                    await check_chain(database_url, pg_schema, journal, None)
            finally:
                await store.close()
        finally:
            await client.delete(stream)
            await client.aclose()

    asyncio.run(scenario())
