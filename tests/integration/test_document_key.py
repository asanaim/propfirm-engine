"""The documents key kept in the customer database (D-15.26)."""

import asyncio

import asyncpg
import pytest

from propfirm.customers.documents import Seal
from propfirm.customers.store import CustomerStore

pytestmark = pytest.mark.integration


def test_the_key_is_made_once_and_never_changes(database_url: str, pg_schema: str) -> None:
    async def go() -> None:
        pool = await asyncpg.create_pool(database_url, min_size=3, max_size=3)
        try:
            await CustomerStore.open(pool, pg_schema)

            async def one() -> Seal:
                async with pool.acquire() as conn:
                    return await Seal.kept(conn, pg_schema, 1)

            first, second, third = await asyncio.gather(one(), one(), one())
            assert first == second == third and len(first.key) == 32
            code = first.code("PO00000001")
            assert (await one()).ref_of(code) == "PO00000001"  # a restart keeps it
            with pytest.raises(asyncpg.RaiseError, match="never changes"):
                await pool.execute(f"UPDATE {pg_schema}.document_key SET key = $1", b"x" * 32)
            with pytest.raises(asyncpg.RaiseError):
                await pool.execute(f"DELETE FROM {pg_schema}.document_key")
        finally:
            await pool.close()

    asyncio.run(go())
