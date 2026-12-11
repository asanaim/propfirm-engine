"""Early warnings pushed to the browser through the outbox (build plan
section 10, line 7; D-15.50): written once per level, per trading day for
the daily limit, read back after a restart, pushed urgently to the trader's
browser and never emailed."""

import asyncio
from typing import Any

import asyncpg
import pytest

from propfirm.customers.loss_pushes import WATCH_MS, LossPushes, LossPushStore
from propfirm.customers.loss_warnings import level_reached
from propfirm.customers.notifications import NotificationStore
from propfirm.service.feeder import now_ms
from tests.integration.test_customers import ADULT, LITE_10K, eventually, platform
from tests.integration.test_push import FCM, _browser, _pair
from tests.integration.test_settings import OWNERS, two_admins, two_owners

pytestmark = pytest.mark.integration

ACC = "ACC00000001"
DAY_MS = 86_400_000


class Shifted:
    """The engine's live account with its equity moved, as if the trader had
    lost money; every other figure as published."""

    def __init__(self, real: dict[str, Any]) -> None:
        self.real = real
        self.equity = int(real["equity_cents"])
        self.reset = int(real["next_reset_ts"])

    async def account(self, account_id: str) -> dict[str, Any] | None:
        if account_id != ACC:
            return None
        return {**self.real, "equity_cents": self.equity, "next_reset_ts": self.reset}


def test_a_warning_is_pushed_once_per_level_and_never_emailed(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, owners=OWNERS) as p:
            assert p.push is not None and p.push_sender is not None
            public, private = _pair()
            key = {"value": private, "reason": "push key"}
            assert (await two_owners(p, "/admin/extensions/push/secret", key)).status_code == 200
            on = {"enabled": True, "public_id": public, "reason": "alerts"}
            assert (await two_admins(p, "/admin/extensions/push", on)).status_code == 200

            await p.call("POST", "/me", "u1", {**ADULT, "full_name": "Ada Trader"})
            order = (await p.call("POST", "/orders", "u1", LITE_10K)).json()
            await p.call("POST", order["pay_url"], "u1")
            real = await eventually(lambda: p.live.account(ACC))
            assert real is not None and real["status"] == "active"

            pool = await asyncpg.create_pool(database_url, min_size=1, max_size=2)
            try:
                schema = p.config.customer_schema
                store = LossPushStore(pool, schema)
                assert await store.watched() == []  # no browser turned on yet
                assert (await p.call("POST", "/me/push", "u1", _browser(FCM))).status_code == 201
                assert await store.watched() == [(ACC, "CIF00000001")]

                floor = int(real["daily_floor_cents"])
                limit = int(real["daily_loss_limit_cents"])
                live = Shifted(real)
                live.equity = floor + limit - limit * 80 // 100  # 80 % of the day used
                daily = level_reached(live.equity, floor, limit, (50, 75, 90))
                assert daily == 75
                top = int(real["max_floor_cents"]), int(real["max_loss_limit_cents"])
                maximum = level_reached(live.equity, top[0], top[1], (50, 75, 90))
                expected = 1 + (maximum is not None)

                base = now_ms()
                loss = LossPushes(store, p.settings, live, p.push)
                assert await loss.watch(base) == expected
                assert await loss.watch(base + WATCH_MS) == 0  # once per level
                restarted = LossPushes(store, p.settings, live, p.push)
                assert await restarted.watch(base + 2 * WATCH_MS) == 0  # read back

                rows = await pool.fetch(
                    f"SELECT subject, detail FROM {schema}.notifications "
                    f"WHERE kind = 'loss_warning' ORDER BY ntf"
                )
                assert rows[0]["subject"] == f"Account {ACC}: 75% of the daily loss limit used"
                sent = await store.sent("CIF00000001", ACC)
                assert sent[("daily", live.reset)] == 75

                # pushed to the browser turned on; never emailed
                assert await p.push.advance(base + 2 * WATCH_MS) >= expected
                for row in await pool.fetch(
                    f"SELECT ntf FROM {schema}.notifications WHERE kind = 'loss_warning'"
                ):
                    events = await p.push.store.for_notice(str(row["ntf"]))
                    assert [e["kind"] for e in events] == ["sent"]
                pending = await NotificationStore(pool, schema).pending()
                assert all(n.kind != "loss_warning" for n in pending)

                # a higher level the same day, then the same level the next day
                live.equity = floor + limit - limit * 95 // 100
                assert await restarted.watch(base + 3 * WATCH_MS) >= 1
                assert (await store.sent("CIF00000001", ACC))[("daily", live.reset)] == 90
                live.equity = floor + limit - limit * 80 // 100
                live.reset += DAY_MS
                assert await restarted.watch(base + 4 * WATCH_MS) == 1
                assert (await store.sent("CIF00000001", ACC))[("daily", live.reset)] == 75
            finally:
                await pool.close()

    asyncio.run(scenario())
