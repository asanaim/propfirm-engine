"""Request rate through the API (D-14.31): above the day's limit order
requests are refused with 429; the second throttled day in 30 days raises
an alert, which opens a case."""

import asyncio
import json
from dataclasses import replace

import asyncpg
import pytest

from propfirm.policy import load_policy
from propfirm.service.feeder import now_ms
from tests.integration.test_customers import ADULT, LITE_10K, eventually, platform

pytestmark = pytest.mark.integration

DAY = 86_400_000


def test_request_rate(database_url: str, valkey_url: str, pg_schema: str) -> None:
    base = load_policy()
    policy = replace(base, detectors=replace(base.detectors, rate_orders_per_day=2))
    offset = [0]

    def clock() -> int:
        return now_ms() + offset[0]

    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, policy, clock=clock) as p:
            await p.call("POST", "/me", "u1", ADULT)
            order = (await p.call("POST", "/orders", "u1", LITE_10K)).json()
            await p.call("POST", order["pay_url"], "u1")
            acc = "ACC00000001"
            await eventually(lambda: p.live.account(acc))

            async def cancel() -> int:
                r = await p.call("DELETE", f"/accounts/{acc}/orders/NOPE", "u1")
                return r.status_code

            async def alerts(conn: asyncpg.Connection) -> list[asyncpg.Record]:
                return await conn.fetch(
                    f"SELECT severity, kind, detail::text AS detail FROM "
                    f"{p.config.customer_schema}.alerts WHERE source = 'detector'"
                )

            assert 429 not in (await cancel(), await cancel())
            refused = await p.call("DELETE", f"/accounts/{acc}/orders/NOPE", "u1")
            assert refused.status_code == 429
            assert refused.json()["detail"]["code"] == "request_rate"
            assert await cancel() == 429  # the rest of the day too
            # other routes are not counted
            assert (await p.call("GET", f"/accounts/{acc}", "u1")).status_code == 200

            conn = await asyncpg.connect(database_url)
            try:
                days = await conn.fetch(
                    f"SELECT acc, requests FROM {p.config.customer_schema}.rate_days"
                )
                assert [(d["acc"], d["requests"]) for d in days] == [(acc, 3)]
                assert await alerts(conn) == []  # once is not a case

                offset[0] = DAY  # the next trading day: counted afresh
                assert 429 not in (await cancel(), await cancel())
                assert await cancel() == 429
                (alert,) = await alerts(conn)
                assert (alert["severity"], alert["kind"]) == ("medium", "integrity")
                detail = json.loads(alert["detail"])
                assert detail["detector"] == "request_rate" and len(detail["days"]) == 2
            finally:
                await conn.close()

    asyncio.run(scenario())


def test_the_count_is_shared_by_every_api_process(valkey_url: str, pg_schema: str) -> None:
    """D-15.115: two processes (two counters on one Valkey) count together,
    a restart keeps the day's count, and the key expires after two days."""
    import valkey.asyncio as avalkey

    from propfirm.customers.request_rate import SharedCounter

    async def scenario() -> None:
        client = avalkey.Valkey.from_url(valkey_url)
        try:
            now = now_ms()
            one, two = SharedCounter(client, pg_schema), SharedCounter(client, pg_schema)
            day, n = await one.add("ACC00000001", now)
            assert n == 1
            assert (await two.add("ACC00000001", now))[1] == 2  # the other process
            assert (await SharedCounter(client, pg_schema).add("ACC00000001", now))[1] == 3
            assert (await one.add("ACC00000002", now))[1] == 1  # per account
            assert (await SharedCounter(client, f"{pg_schema}x").add("ACC00000001", now))[1] == 1
            key = f"{pg_schema}:rate:ACC00000001:{day}"
            ttl = await client.pttl(key)
            assert 0 < ttl <= SharedCounter.KEEP_MS
            await client.delete(key, f"{pg_schema}:rate:ACC00000002:{day}")
            await client.delete(f"{pg_schema}x:rate:ACC00000001:{day}")
        finally:
            await client.aclose()

    asyncio.run(scenario())
