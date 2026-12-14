"""The portal's notification bell (plan section 9, part C; D-15.89): the
notices written for the trader, newest first, those since the bell was last
opened counted as new; opening it is recorded and clears the count."""

import asyncio

import asyncpg
import pytest

from propfirm.customers.notifications import Notice, insert_notice, pass_notice, purchase_notice
from tests.integration.test_customers import ADULT, platform

pytestmark = pytest.mark.integration
CIF = "CIF00000001"


def test_the_bell_lists_notices_and_counts_the_new(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, start_engine=False) as p:
            assert (await p.call("GET", "/me/notices")).status_code == 404  # no profile yet
            await p.call("POST", "/me", body=ADULT)
            empty = (await p.call("GET", "/me/notices")).json()
            assert empty == {"notices": [], "unread": 0, "seen_at": 0}
            schema = p.config.customer_schema
            pool = await asyncpg.create_pool(database_url, min_size=1, max_size=2)
            assert pool is not None
            try:

                async def write(notice: Notice, ts: int) -> str:
                    async with pool.acquire() as conn:
                        return await insert_notice(conn, schema, CIF, notice, ts, {})

                now = p.clock()
                first = await write(
                    purchase_notice(
                        "a@x.org", "Ada", "ORD00000001", "lite", 1_000_000, 5_500, now - 3_000
                    ),
                    now - 3_000,
                )
                second = await write(
                    pass_notice("a@x.org", "Ada", "ACC00000001", "s1", None, now - 2_000),
                    now - 2_000,
                )
                await write(
                    pass_notice("a@x.org", "Ada", "ACC00000001", "s2", None, now + 600_000),
                    now + 600_000,
                )  # from the future: not shown
                got = (await p.call("GET", "/me/notices")).json()
                assert [n["ntf"] for n in got["notices"]] == [second, first]
                assert [n["kind"] for n in got["notices"]] == ["stage_passed", "purchase_paid"]
                assert all(n["new"] and n["subject"] for n in got["notices"])
                assert got["unread"] == 2

                seen = (await p.call("POST", "/me/notices/seen")).json()["seen_at"]
                after = (await p.call("GET", "/me/notices")).json()
                assert (after["unread"], after["seen_at"]) == (0, seen)
                assert not any(n["new"] for n in after["notices"])
                assert (await p.call("GET", "/me/notices", "u2")).status_code == 404

                with pytest.raises(asyncpg.PostgresError):  # kept as written
                    await pool.execute(f"UPDATE {schema}.notice_reads SET at = 0")
            finally:
                await pool.close()

    asyncio.run(scenario())
