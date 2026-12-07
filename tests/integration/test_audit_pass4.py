"""Regressions from the fourth external audit pass (Dec 2026) against
PostgreSQL and Valkey: D01 a feed's sequence after Valkey lost it, D10 the
restore check with the restored anchors."""

import asyncio
import uuid
from pathlib import Path

import asyncpg
import pytest
import valkey.asyncio as avalkey

from propfirm.journal.anchor import Anchor, FileAnchorStore
from propfirm.journal.codec import digest
from propfirm.journal.machine import JournalIntegrityError
from propfirm.journal.postgres import PostgresJournal, last_price_seqs
from propfirm.market.router import Candidate
from propfirm.market.sequence import SeqStatus, SequenceTracker
from propfirm.market.twelvedata import SymbolMap
from propfirm.policy import load_policy
from propfirm.service import verify
from propfirm.service.router import RouterService
from propfirm.service.twelvedata import Connector
from tests.integration.test_journal_services import REFERENCE, journal_live
from tests.integration.test_router import EUR, Sink, T, _price

pytestmark = pytest.mark.integration


# --- D01 -------------------------------------------------------------------------------------


def test_the_journal_gives_each_symbols_last_sequence(database_url: str, pg_schema: str) -> None:
    async def scenario() -> tuple[dict[str, int], dict[str, int], dict[str, int]]:
        pool = await asyncpg.create_pool(database_url, min_size=1, max_size=2)
        try:
            before = await last_price_seqs(pool, pg_schema, ["EUR/USD"])  # no table yet
            await journal_live(database_url, pg_schema)
            symbols = [str(r["symbol"]) for r in await pool.fetch(
                f"SELECT DISTINCT symbol FROM {pg_schema}.prices")]  # fmt: skip
            expected = {
                str(r["symbol"]): int(r["seq"])
                for r in await pool.fetch(
                    f"SELECT symbol, max(seq) AS seq FROM {pg_schema}.prices GROUP BY symbol"
                )
            }
            return before, await last_price_seqs(pool, pg_schema, [*symbols, "NONE/XXX"]), expected
        finally:
            await pool.close()

    before, found, expected = asyncio.run(scenario())
    assert before == {}
    assert found == expected and found  # the unknown symbol is simply absent


def test_a_router_on_an_empty_valkey_continues_after_the_journal(valkey_url: str) -> None:
    stream = f"test:inputs:{uuid.uuid4().hex}"

    async def floor() -> dict[str, int]:
        return {EUR: 500}  # the engine's record (journal) reached 500

    async def go() -> int:
        client = avalkey.Valkey.from_url(valkey_url)
        try:
            feeds = load_policy().feeds
            service = RouterService(client, stream, feeds, Sink(), lambda: T, (EUR,), floor=floor)
            await service.load_seq()  # Valkey holds nothing for this stream
            update, _ = service.router.offer(Candidate(feeds.main, EUR, T, T, 110_000))
            assert update is not None
            return update.seq
        finally:
            await client.aclose()

    seq = asyncio.run(go())
    assert seq == 501
    assert SequenceTracker({EUR: 500}).observe(EUR, seq).status is SeqStatus.IN_ORDER


def test_a_connector_on_an_empty_valkey_continues_after_the_journal(valkey_url: str) -> None:
    stream = f"test:inputs:{uuid.uuid4().hex}"

    async def floor() -> dict[str, int]:
        return {EUR: 41}

    async def go() -> int:
        client = avalkey.Valkey.from_url(valkey_url)
        try:

            def never() -> object:
                raise AssertionError("no connection in this test")

            connector = Connector(client, stream, SymbolMap({EUR: EUR}), never, floor=floor)  # type: ignore[arg-type]
            await connector.load_seq()
            converted = connector.convert(_price(), T)
            assert converted is not None and converted.update is not None
            return converted.update.seq
        finally:
            await client.aclose()

    assert asyncio.run(go()) == 42


# --- D10 -------------------------------------------------------------------------------------


def anchored(path: Path, setup: str, seq: int, hash_: str) -> Path:
    asyncio.run(FileAnchorStore(path).publish(Anchor(digest(setup), seq, hash_)))
    return path


async def setup_text(database_url: str, schema: str) -> str:
    store = await PostgresJournal.connect(database_url, schema)
    try:
        text = await store.setup()
        assert text is not None
        return text
    finally:
        await store.close()


def test_the_restore_check_compares_the_restored_anchors(
    database_url: str, pg_schema: str, tmp_path: Path
) -> None:
    asyncio.run(journal_live(database_url, pg_schema))
    setup = asyncio.run(setup_text(database_url, pg_schema))
    last = REFERENCE.rows[-1].record
    good = anchored(tmp_path / "good.jsonl", setup, last.seq, last.hash)
    assert asyncio.run(verify.verify(database_url, pg_schema, good))["anchors"] == "match"
    changed = anchored(tmp_path / "changed.jsonl", setup, last.seq, "e" * 64)
    with pytest.raises(JournalIntegrityError, match="differs from its anchor"):
        asyncio.run(verify.verify(database_url, pg_schema, changed))
    rolled_back = anchored(tmp_path / "ahead.jsonl", setup, last.seq + 5, "e" * 64)
    with pytest.raises(JournalIntegrityError, match="rolled back"):
        asyncio.run(verify.verify(database_url, pg_schema, rolled_back))
