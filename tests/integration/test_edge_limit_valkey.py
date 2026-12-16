"""D-15.116 on a real Valkey: two API processes share one count."""

import asyncio

import pytest
import valkey.asyncio as avalkey

from propfirm.api.edge_limit import MINUTE_MS, EdgeLimit

pytestmark = pytest.mark.integration


def test_two_processes_share_the_count_and_keys_expire(valkey_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        client = avalkey.Valkey.from_url(valkey_url)
        try:
            now = 7 * MINUTE_MS
            one = EdgeLimit(client, pg_schema, per_min=3, write_per_min=1)
            two = EdgeLimit(client, pg_schema, per_min=3, write_per_min=1)
            got = [await e.check("198.51.100.7", "GET", "/me", now) for e in (one, two, one, two)]
            assert [v.allowed for v in got] == [True, True, True, False]
            assert (
                await one.check("198.51.100.7", "POST", "/subscribers", now + 1)
            ).allowed is False
            await one.wrote("198.51.100.8", "POST", "/subscribers", False, now)
            refused = await two.check("198.51.100.8", "POST", "/subscribers", now)
            assert (refused.allowed, refused.kind) == (False, "write")
            key = f"{pg_schema}:edge:all:198.51.100.7:7"
            assert 0 < await client.pttl(key) <= 2 * MINUTE_MS
            await client.delete(
                key,
                f"{pg_schema}:edge:all:198.51.100.8:7",
                f"{pg_schema}:edge:write:198.51.100.8:7",
            )
        finally:
            await client.aclose()

    asyncio.run(scenario())
