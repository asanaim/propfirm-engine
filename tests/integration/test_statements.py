"""The weekly account statement through the API and the outbox (D-15.10)."""

import asyncio

import pytest

from propfirm.customers.statements import WEEK_MS, period_end
from propfirm.service.feeder import now_ms
from tests.integration.test_customers import ADULT, LITE_10K, eventually, platform
from tests.integration.test_progression import Market

pytestmark = pytest.mark.integration
HOUR = 3_600_000


def test_one_statement_a_week_and_the_trader_can_stop_it(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema) as p:
            assert p.statements is not None and p.notifications is not None
            market = Market(p)
            await market.price(110_000)
            await p.call("POST", "/me", body=ADULT)
            order = (await p.call("POST", "/orders", body=LITE_10K)).json()
            acc = (await p.call("POST", order["pay_url"])).json()["acc"]
            await eventually(lambda: p.live.account(acc))
            await p.call("POST", "/me", "u2", ADULT)  # no account: no statement

            end = period_end(now_ms() + WEEK_MS)  # the coming Saturday
            assert await p.statements.run(end + 5 * HOUR) == 0  # before 06:00 UTC
            assert await p.statements.run(end + 7 * HOUR) == 1
            assert await p.statements.run(end + 8 * HOUR) == 0  # once a week
            mail = await p.notifications.store.for_customer("CIF00000001")
            (sent,) = [n for n in mail if n["kind"] == "account_statement"]
            assert sent["subject"].startswith("Your week on pipridge, ")
            assert f"{acc}  Lite $10,000, Stage 1" in sent["body"]
            assert "Profit target: $600.00 to go" in sent["body"]  # Lite: 6 %
            assert await p.notifications.store.for_customer("CIF00000002") == []

            assert (await p.call("GET", "/me/statements")).json() == {"wanted": True}
            off = await p.call("PUT", "/me/statements", body={"wanted": False})
            assert off.json() == {"wanted": False}
            assert await p.statements.run(end + WEEK_MS + 7 * HOUR) == 0
            await p.call("PUT", "/me/statements", body={"wanted": True})
            assert await p.statements.run(end + 2 * WEEK_MS + 7 * HOUR) == 1

    asyncio.run(scenario())
