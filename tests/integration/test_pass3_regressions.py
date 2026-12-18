"""Regressions from the third external audit pass (Dec 2026) through real
records: D03 a chargeback takes the commission at once; D09 refunds never
return more than the price paid, counting open proposals and lost
chargebacks; D10 the Instant cap holds a place for each order placed and not
yet paid."""

import asyncio
from typing import Any

import pytest

from propfirm.policy import load_policy
from tests.integration.test_customers import ADULT, LITE_10K, eventually, platform
from tests.integration.test_onboarding import INSTANT_5K

pytestmark = pytest.mark.integration

ADMIN = ("admin",)


def test_refunds_count_proposals_and_lost_chargebacks(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema) as p:

            async def staff(method: str, path: str, who: str, body: Any = None) -> Any:
                return await p.call(method, path, who, body, ADMIN)

            async def bought(user: str, acc: str) -> dict[str, Any]:
                await p.call("POST", "/me", user, {**ADULT, "full_name": user})
                order: dict[str, Any] = (await p.call("POST", "/orders", user, LITE_10K)).json()
                await p.call("POST", order["pay_url"], user)
                await eventually(lambda: p.live.account(acc))
                return order

            # two proposals that together would return more than the price
            first = await bought("u1", "ACC00000001")
            price = int(first["price_cents"])
            url = f"/staff/orders/{first['ord']}/refunds"
            one = await staff(
                "POST", url, "admin-1", {"amount_cents": price - 1_000, "reason": "a"}
            )
            assert one.status_code == 201, one.text
            two = await staff("POST", url, "admin-1", {"amount_cents": 2_000, "reason": "b"})
            assert (two.status_code, two.json()["detail"]["code"]) == (409, "too_much")
            fits = await staff("POST", url, "admin-1", {"amount_cents": 1_000, "reason": "c"})
            assert fits.status_code == 201, fits.text

            # a lost chargeback takes its amount out of what may be refunded
            second = await bought("u2", "ACC00000002")
            body = {
                "amount_cents": price - 1_000,
                "fee_cents": 1_500,
                "provider_case": "dispute-7",
                "reason": "cardholder dispute",
                "received_at": p.clock(),
            }
            cbk = (
                await staff("POST", f"/staff/orders/{second['ord']}/chargebacks", "admin-1", body)
            ).json()
            lost = await staff(
                "POST",
                f"/staff/chargebacks/{cbk['cbk']}/decision",
                "admin-2",
                {"outcome": "lost", "reason": "no evidence"},
            )
            assert lost.json()["status"] == "lost", lost.text
            url2 = f"/staff/orders/{second['ord']}/refunds"
            over = await staff("POST", url2, "admin-1", {"amount_cents": 1_001, "reason": "x"})
            assert (over.status_code, over.json()["detail"]["code"]) == (409, "too_much")
            left = await staff("POST", url2, "admin-1", {"amount_cents": 1_000, "reason": "x"})
            assert left.status_code == 201, left.text

    asyncio.run(scenario())


def test_the_instant_cap_holds_a_place_for_unpaid_orders(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema) as p:
            assert p.reserve is not None
            await p.call("POST", "/me", "u1", ADULT)
            placed = await p.call("POST", "/orders", "u1", INSTANT_5K)
            assert placed.status_code == 201, placed.text  # pending: not paid
            now = p.clock()
            hold = load_policy().catalogue.unpaid_hold_hours * 3_600_000
            assert await p.reserve.instant_sold("instant", now) == (0, 0)  # paid only
            assert await p.reserve.instant_sold("instant", now, now - hold) == (1, 0)
            assert await p.reserve.instant_sold("instant", now, now + 1) == (0, 0)  # placed before
            await p.call("POST", placed.json()["pay_url"], "u1")
            assert await p.reserve.instant_sold("instant", p.clock(), p.clock() - hold) == (1, 0)

    asyncio.run(scenario())


def test_a_chargeback_leaves_the_clawback_to_a_second_person(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    """A clawback staff ask for waits for a second person (D03). Since audit
    M18 (D-15.121) a chargeback's clawback waits too: with a proposal open
    already, recording the chargeback takes nothing and adds no second
    proposal; the open one is decided by someone else."""

    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema) as p:
            assert p.referrals is not None

            async def staff(method: str, path: str, who: str, body: Any = None) -> Any:
                return await p.call(method, path, who, body, ADMIN)

            await p.call("POST", "/me", "u1", ADULT)
            code = (await p.call("GET", "/me/referrals", "u1")).json()["code"]
            await p.call("POST", "/me", "u2", {**ADULT, "full_name": "Second", "ref": code})
            order = (await p.call("POST", "/orders", "u2", LITE_10K)).json()
            await p.call("POST", order["pay_url"], "u2")
            await eventually(lambda: p.live.account("ACC00000001"))
            assert await p.referrals.accrue(p.clock(), every_ms=0) == 1
            ord_id = order["ord"]
            asked = await staff(
                "POST", f"/staff/referrals/{ord_id}/clawback", "admin-1", {"reason": "fraud"}
            )
            assert asked.json()["status"] == "proposed", asked.text
            body = {
                "amount_cents": int(order["price_cents"]),
                "fee_cents": 0,
                "provider_case": "dispute-9",
                "reason": "cardholder dispute",
                "received_at": p.clock(),
            }
            made = await staff("POST", f"/staff/orders/{ord_id}/chargebacks", "admin-1", body)
            assert made.status_code == 201, made.text
            kinds = sorted(e["kind"] for e in await p.referrals.entries())
            assert kinds == ["accrued"]
            waiting = await p.referrals.proposals()
            assert [(c["ord"], c["reason"]) for c in waiting] == [(ord_id, "fraud")]
            decided = await staff(
                "POST",
                f"/staff/referrals/{ord_id}/clawback/decision",
                "admin-2",
                {"approve": True, "reason": "ok"},
            )
            assert decided.json()["status"] == "approved", decided.text
            kinds = sorted(e["kind"] for e in await p.referrals.entries())
            assert kinds == ["accrued", "clawback"]
            assert await p.referrals.proposals() == []

    asyncio.run(scenario())
