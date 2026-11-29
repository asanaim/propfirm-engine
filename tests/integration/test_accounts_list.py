"""The back office list of trading accounts: owner, stage and live state."""

import asyncio
from typing import Any

import pytest

from tests.integration.test_customers import ADULT, LITE_10K, eventually, platform
from tests.integration.test_progression import STAFF, Market

pytestmark = pytest.mark.integration


def test_staff_list_every_account_with_its_live_state(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema) as p:
            await Market(p).price(110_000)
            for user in ("u1", "u2"):
                await p.call("POST", "/me", user, ADULT)
                order = (await p.call("POST", "/orders", user, LITE_10K)).json()
                acc: str = (await p.call("POST", order["pay_url"], user)).json()["acc"]

                async def opened(a: str = acc) -> Any:
                    return await p.live.account(a)

                await eventually(opened)
            pending = (await p.call("POST", "/orders", "u2", LITE_10K)).json()  # not paid

            async def get(query: str = "") -> Any:
                r = await p.call("GET", f"/staff/accounts{query}", "staff-1", None, STAFF)
                assert r.status_code == 200, r.text
                return r.json()

            listed = await get()
            assert [a["acc"] for a in listed["accounts"]] == ["ACC00000002", "ACC00000001"]
            first = listed["accounts"][1]
            assert (first["cif"], first["stage"], first["status"]) == (
                "CIF00000001",
                "s1",
                "active",
            )
            assert first["balance_cents"] == 1_000_000 and listed["total"] == 2
            assert "full_name" not in first and not listed["capped"]
            assert [a["acc"] for a in (await get("?q=CIF00000002"))["accounts"]] == ["ACC00000002"]
            assert (await get("?stage=funded"))["accounts"] == []
            assert (await get("?status=breached"))["total"] == 0
            assert len((await get("?limit=1&offset=1"))["accounts"]) == 1
            assert pending["acc"] is None  # an unpaid order opens no account to list
            refused = await p.call("GET", "/staff/accounts", "u1")
            assert refused.status_code == 403
            bad = await p.call("GET", "/staff/accounts?q=x%25", "staff-1", None, STAFF)
            assert bad.status_code == 422

    asyncio.run(scenario())
