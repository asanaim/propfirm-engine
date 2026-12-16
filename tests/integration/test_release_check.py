"""The release gate (D-15.117): the candidate's code replays a copy of the
live journal, with the live engine still running, and leaves nothing."""

import asyncio

import asyncpg
import pytest

from propfirm.journal.machine import JournalIntegrityError
from propfirm.journal.postgres import PostgresJournal
from propfirm.service.release_check import check
from tests.integration.test_journal_services import journal_live

pytestmark = pytest.mark.integration


async def _schemas(database_url: str, name: str) -> int:
    conn = await asyncpg.connect(database_url)
    try:
        return int(
            await conn.fetchval("SELECT count(*) FROM pg_namespace WHERE nspname = $1", name)
        )
    finally:
        await conn.close()


def test_a_copy_of_the_live_journal_replays_identically(database_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        await journal_live(database_url, pg_schema)
        live = await PostgresJournal.connect(database_url, pg_schema)  # the engine runs
        try:
            before = [r.record.hash async for r in live.records()]
            target = f"{pg_schema}_rc"
            result = await check(database_url, pg_schema, target)
            assert result["replay"] == "identical" and result["chain"] == "intact"
            assert result["records"] == len(before) and result["head"] == before[-1]
            assert result["copied"]["journal"] == len(before)
            assert result["copied"]["prices"] > 0
            assert await _schemas(database_url, target) == 0  # dropped
            assert [r.record.hash async for r in live.records()] == before  # untouched
        finally:
            await live.close()

    asyncio.run(scenario())


def test_a_journal_that_does_not_replay_refuses_the_release(
    database_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        await journal_live(database_url, pg_schema)
        conn = await asyncpg.connect(database_url)
        try:  # a decision recorded that the code would not make
            await conn.execute(f"ALTER TABLE {pg_schema}.journal DISABLE TRIGGER USER")
            await conn.execute(
                f"UPDATE {pg_schema}.journal SET events = events || ' ' "
                f"WHERE seq = (SELECT max(seq) FROM {pg_schema}.journal)"
            )
        finally:
            await conn.close()
        target = f"{pg_schema}_rc"
        with pytest.raises(JournalIntegrityError):
            await check(database_url, pg_schema, target)
        assert await _schemas(database_url, target) == 0  # dropped all the same

    asyncio.run(scenario())
