"""The read-only trader API, end to end (plan section 10, line 6; D-15.65):
a trader makes a personal token on the portal, a program reads the
trader's own accounts, objectives, closed trades and payouts with it, and
the token stops working once revoked, expired, its trader blocked, or the
API switched off."""

import asyncio
from dataclasses import replace
from typing import Any

import httpx
import pytest

from propfirm.customers.api_tokens import DAY_MS, SHAPE, digest
from propfirm.policy import TraderApiPolicy, load_policy
from propfirm.service.feeder import now_ms
from tests.integration.test_corrections import project
from tests.integration.test_customers import ADULT, LITE_10K, Platform, eventually, platform
from tests.integration.test_progression import Market

pytestmark = pytest.mark.integration


async def read(p: Platform, url: str, token: str) -> httpx.Response:
    return await p.api.get(url, headers={"Authorization": f"Bearer {token}"})


async def make(p: Platform, name: str = "my bot", user: str = "u1") -> Any:
    made = await p.call("POST", "/me/api-tokens", user, body={"name": name})
    assert made.status_code == 201, made.text
    return made.json()


def test_a_token_reads_the_traders_own_records_until_revoked(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema) as p:
            market = Market(p)
            await market.price(110_000)
            await p.call("POST", "/me", body=ADULT)
            order = (await p.call("POST", "/orders", body=LITE_10K)).json()
            acc = (await p.call("POST", order["pay_url"])).json()["acc"]
            await eventually(lambda: p.live.account(acc))

            listed = (await p.call("GET", "/me/api-tokens")).json()
            assert listed == {
                "on": True,
                "max_tokens": 5,
                "days": 90,
                "per_minute": 60,
                "tokens": [],
            }
            made = await make(p, "  my   bot ")
            token = made.pop("token")
            assert SHAPE.fullmatch(token)
            assert made["name"] == "my bot" and made["hint"] == token[:8]
            assert made["state"] == "active" and made["revoked_at"] is None
            assert made["expires_at"] - made["created_at"] == 90 * DAY_MS
            shown = (await p.call("GET", "/me/api-tokens")).json()["tokens"]
            assert shown == [made]  # the token itself is never shown again
            assert token not in str(shown) and digest(token) not in str(shown)

            # a trade opened and closed, then read with the token
            trade = {"symbol": "EUR/USD", "side": "buy", "type": "market", "volume": 10}
            opened = (await p.call("POST", f"/accounts/{acc}/orders", body=trade)).json()
            (position,) = [
                e["position_id"] for e in opened["events"] if e["type"] == "PositionOpened"
            ]
            await market.ramp(100)
            closed = await p.call("POST", f"/accounts/{acc}/positions/{position}/close", body={})
            assert closed.status_code == 200, closed.text

            accounts = await read(p, "/v1/accounts", token)
            assert accounts.status_code == 200 and accounts.headers["cache-control"] == "no-store"
            (row,) = accounts.json()["accounts"]
            assert (row["acc"], row["product_id"], row["size_cents"]) == (acc, "lite", 1_000_000)
            assert row["status"] == "active"

            one = (await read(p, f"/v1/accounts/{acc}", token)).json()
            objectives = one["objectives"]
            assert objectives["acc"] == acc and objectives["rsv_id"] == "lite-s1-v3"
            assert objectives["initial_balance_cents"] == 1_000_000
            assert objectives["daily_loss"]["room_cents"] == (
                objectives["equity_cents"] - objectives["daily_loss"]["floor_cents"]
            )
            assert "positions" not in str(one) and "price" not in str(one)

            async def closed_trades() -> Any:
                await project(p, database_url)  # the projector writes the history
                got = (await read(p, f"/v1/accounts/{acc}/trades", token)).json()
                return got if got["trades"] else None

            trades = await eventually(closed_trades)
            (line,) = trades["trades"]
            assert trades["next_offset"] is None
            assert (line["position_id"], line["symbol"], line["volume"]) == (
                position,
                "EUR/USD",
                10,
            )
            assert set(line) == {
                "position_id",
                "symbol",
                "opened_at",
                "closed_at",
                "volume",
                "result_cents",
                "reason",
            }
            later = await read(p, f"/v1/accounts/{acc}/trades?since={line['closed_at'] + 1}", token)
            assert later.json() == {"trades": [], "next_offset": None}
            payouts = await read(p, f"/v1/accounts/{acc}/payouts", token)
            assert payouts.json() == {"payouts": []}

            # another trader's account is not there for this token
            await p.call("POST", "/me", "u2", body=ADULT)
            assert (await read(p, "/v1/accounts/ACC99999999", token)).status_code == 404
            other = await make(p, "theirs", "u2")
            assert (await read(p, "/v1/accounts", other["token"])).json() == {"accounts": []}
            assert (await read(p, f"/v1/accounts/{acc}", other["token"])).status_code == 404
            assert (await read(p, f"/v1/accounts/{acc}/trades", other["token"])).status_code == 404
            refused = await p.call("POST", f"/me/api-tokens/{made['tok']}/revoke", "u2")
            assert (refused.status_code, refused.json()["detail"]["code"]) == (404, "unknown")

            # the day's first use is on record
            today = now_ms() - now_ms() % DAY_MS
            used = (await p.call("GET", "/me/api-tokens")).json()["tokens"][0]
            assert used["last_used_day"] in (today, today - DAY_MS)

            # no token, a portal token, a made-up token: refused
            assert (await p.api.get("/v1/accounts")).status_code == 401
            portal = await p.call("GET", "/v1/accounts")
            assert (portal.status_code, portal.json()["detail"]["code"]) == (401, "bad_token")
            bad = await read(p, "/v1/accounts", "pip_" + "A" * 43)
            assert bad.status_code == 401 and "invalid_token" in bad.headers["www-authenticate"]

            revoked = await p.call("POST", f"/me/api-tokens/{made['tok']}/revoke")
            assert (revoked.json()["state"], revoked.json()["revoked"]) == ("revoked", True)
            again = await p.call("POST", f"/me/api-tokens/{made['tok']}/revoke")
            assert again.json()["revoked"] is False  # the first revocation stands
            assert (await read(p, "/v1/accounts", token)).status_code == 401

    asyncio.run(scenario())


def test_limits_expiry_blocking_and_the_switch(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    base, offset = now_ms(), {"ms": 0}  # the clock stands still unless moved
    tight = replace(
        load_policy(), trader_api=TraderApiPolicy(on=True, max_tokens=2, days=1, per_minute=3)
    )

    async def scenario() -> None:
        async with platform(
            database_url,
            valkey_url,
            pg_schema,
            tight,
            start_engine=False,
            clock=lambda: base + offset["ms"],
        ) as p:
            await p.call("POST", "/me", body=ADULT)
            first = await make(p, "one")
            await make(p, "two")
            third = await p.call("POST", "/me/api-tokens", body={"name": "three"})
            assert (third.status_code, third.json()["detail"]["code"]) == (409, "too_many")
            await p.call("POST", f"/me/api-tokens/{first['tok']}/revoke")
            fresh = await make(p, "three")  # a revoked token makes room

            blank = await p.call("POST", "/me/api-tokens", body={"name": "   "})
            assert blank.status_code == 422

            # three requests a minute, then wait for the next minute
            codes = [(await read(p, "/v1/accounts", fresh["token"])).status_code for _ in range(3)]
            assert codes == [200, 200, 200]
            fourth = await read(p, "/v1/accounts", fresh["token"])
            assert fourth.status_code == 429
            assert int(fourth.headers["retry-after"]) == -(-(60_000 - base % 60_000) // 1000)

            # a day later every token has expired, and a new one can be made
            offset["ms"] = DAY_MS + 1
            assert (await read(p, "/v1/accounts", fresh["token"])).status_code == 401
            states = {
                t["name"]: t["state"]
                for t in (await p.call("GET", "/me/api-tokens")).json()["tokens"]
            }
            assert states == {"one": "revoked", "two": "expired", "three": "expired"}
            newer = await make(p, "four")
            assert (await read(p, "/v1/accounts", newer["token"])).status_code == 200

            # a blocked customer's tokens stop
            await p.store.block("CIF00000001", "u1", base, {"why": "test"})
            assert (await read(p, "/v1/accounts", newer["token"])).status_code == 401

    asyncio.run(scenario())


def test_the_policy_switches_the_api_off(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    off = replace(load_policy(), trader_api=TraderApiPolicy(on=False))

    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, off, start_engine=False) as p:
            await p.call("POST", "/me", body=ADULT)
            new = await p.call("POST", "/me/api-tokens", body={"name": "x"})
            assert (new.status_code, new.json()["detail"]["code"]) == (409, "api_off")
            # a token made while it was on stops while it is off
            assert p.api_tokens is not None
            _, token = await p.api_tokens.create("CIF00000001", "earlier", now_ms(), 90, 5)
            listed = (await p.call("GET", "/me/api-tokens")).json()
            assert listed["on"] is False and len(listed["tokens"]) == 1
            refused = await read(p, "/v1/accounts", token)
            assert (refused.status_code, refused.json()["detail"]["code"]) == (403, "api_off")

    asyncio.run(scenario())
