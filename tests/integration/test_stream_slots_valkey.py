"""D-15.134 on a real Valkey: two API processes share one login's slots."""

import asyncio

import pytest
import valkey.asyncio as avalkey

from propfirm.api.stream_slots import MARGIN_MS, StreamSlots

pytestmark = pytest.mark.integration


def test_two_processes_share_the_slots_and_the_key_expires(valkey_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        client = avalkey.Valkey.from_url(valkey_url)
        try:
            now, life = 1_766_000_000_000, 300_000
            one = StreamSlots(client, pg_schema, per_subject=2)
            two = StreamSlots(client, pg_schema, per_subject=2)
            got = [await s.take("sub-1", f"s{i}", now, life) for i, s in enumerate((one, two, one))]
            assert got == [True, True, False]
            key = f"{pg_schema}:streams:sub-1"
            assert await client.zcard(key) == 2
            assert 0 < await client.pttl(key) <= life + MARGIN_MS
            await two.give_back("sub-1", "s0")
            assert await one.take("sub-1", "s3", now, life)
            assert await one.take("sub-1", "s4", now + life + MARGIN_MS + 1, life)  # lapsed
            assert {m.decode() for m in await client.zrange(key, 0, -1)} == {"s4"}
            await client.delete(key)
        finally:
            await client.aclose()

    asyncio.run(scenario())
