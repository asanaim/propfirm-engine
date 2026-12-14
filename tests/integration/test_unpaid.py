"""The unpaid order reminder, end to end (plan section 11, line 5; D-15.61):
an order placed and not paid is shown on the portal's home page with its
payment link; "Not now" sets it aside; paying it, or buying since, ends it;
it stops after the policy's `remind_days`, and the policy can switch it
off."""

import asyncio
from dataclasses import replace

import pytest

from propfirm.customers.unpaid import DAY_MS
from propfirm.policy import UnpaidPolicy, load_policy
from propfirm.service.feeder import now_ms
from tests.integration.test_customers import ADULT, LITE_10K, platform

pytestmark = pytest.mark.integration
NOTHING = {"order": None}


def test_an_unpaid_order_is_shown_until_it_is_set_aside_or_paid(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(
            database_url, valkey_url, pg_schema, wait_s=0.3, start_engine=False
        ) as p:
            await p.call("POST", "/me", body=ADULT)
            assert (await p.call("GET", "/me/unpaid-order")).json() == NOTHING

            first = (await p.call("POST", "/orders", body=LITE_10K)).json()
            assert first["status"] == "pending" and first["pay_url"]
            assert await p.store.pay_link(first["ord"]) == first["pay_url"]  # kept with the invoice
            placed = await p.store.order(first["ord"])
            assert placed is not None
            shown = (await p.call("GET", "/me/unpaid-order")).json()["order"]
            assert shown == {
                "ord": first["ord"],
                "product_id": "lite",
                "size_cents": 1_000_000,
                "price_cents": first["price_cents"],
                "created_at": first["created_at"],
                "provider": placed.provider,
                "pay_url": first["pay_url"],
            }
            assert (await p.call("GET", "/me/unpaid-order", "u2")).status_code == 404

            # someone else's order, or one that is not there
            missing = await p.call("POST", "/me/unpaid-order/ORD99999999/not-now")
            assert (missing.status_code, missing.json()["detail"]["code"]) == (404, "unknown")
            set_aside = await p.call("POST", f"/me/unpaid-order/{first['ord']}/not-now")
            assert set_aside.json() == {"ord": first["ord"], "recorded": True}
            again = await p.call("POST", f"/me/unpaid-order/{first['ord']}/not-now")
            assert again.json() == {"ord": first["ord"], "recorded": False}  # the first stands
            assert (await p.call("GET", "/me/unpaid-order")).json() == NOTHING

            second = (await p.call("POST", "/orders", body=LITE_10K)).json()
            shown = (await p.call("GET", "/me/unpaid-order")).json()["order"]
            assert shown["ord"] == second["ord"]  # a newer order brings a new reminder

            paid = (await p.call("POST", second["pay_url"])).json()
            assert paid["status"] in ("paid", "provisioned")
            assert (await p.call("GET", "/me/unpaid-order")).json() == NOTHING
            late = await p.call("POST", f"/me/unpaid-order/{second['ord']}/not-now")
            assert (late.status_code, late.json()["detail"]["code"]) == (409, "not_pending")

            # the first order is still pending, but the trader has bought since
            record = await p.store.order(first["ord"])
            assert record is not None and record.status == "pending"
            assert (await p.call("GET", "/me/unpaid-order")).json() == NOTHING

    asyncio.run(scenario())


def test_the_reminder_ends_after_remind_days(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    offset = {"ms": 0}

    def clock() -> int:
        return now_ms() + offset["ms"]

    async def scenario() -> None:
        async with platform(
            database_url, valkey_url, pg_schema, start_engine=False, clock=clock
        ) as p:
            await p.call("POST", "/me", body=ADULT)
            order = (await p.call("POST", "/orders", body=LITE_10K)).json()
            offset["ms"] = 6 * DAY_MS  # the trader signs in again six days later
            shown = (await p.call("GET", "/me/unpaid-order")).json()["order"]
            assert shown is not None and shown["ord"] == order["ord"]
            offset["ms"] = 8 * DAY_MS  # past the shipped seven days
            assert (await p.call("GET", "/me/unpaid-order")).json() == NOTHING

    asyncio.run(scenario())


def test_the_policy_can_switch_the_reminder_off(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    off = replace(load_policy(), unpaid=UnpaidPolicy(on=False))

    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, off, start_engine=False) as p:
            await p.call("POST", "/me", body=ADULT)
            order = (await p.call("POST", "/orders", body=LITE_10K)).json()
            assert order["status"] == "pending"
            assert (await p.call("GET", "/me/unpaid-order")).json() == NOTHING
            # "Not now" is still recorded, so switching it back on does not bring it back
            kept = await p.call("POST", f"/me/unpaid-order/{order['ord']}/not-now")
            assert kept.json() == {"ord": order["ord"], "recorded": True}

    asyncio.run(scenario())


def test_the_billing_page_pays_any_unpaid_order_of_mine(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    """D-15.87: the pay button on the billing page, for an order set aside
    or with reminders off; refused for others' orders and for paid ones."""
    off = replace(load_policy(), unpaid=UnpaidPolicy(on=False))

    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, off, start_engine=False) as p:
            await p.call("POST", "/me", body=ADULT)
            order = (await p.call("POST", "/orders", body=LITE_10K)).json()
            await p.call("POST", f"/me/unpaid-order/{order['ord']}/not-now")
            url = f"/me/orders/{order['ord']}/payment"
            found = await p.call("GET", url)
            assert found.status_code == 200, found.text
            assert (found.json()["ord"], found.json()["pay_url"]) == (
                order["ord"],
                order["pay_url"],
            )
            assert found.json()["price_cents"] == order["price_cents"]
            missing = await p.call("GET", "/me/orders/ORD99999999/payment")
            assert (missing.status_code, missing.json()["detail"]["code"]) == (404, "unknown")
            await p.call("POST", "/me", "u2", ADULT)
            assert (await p.call("GET", url, "u2")).status_code == 404  # not theirs
            await p.call("POST", order["pay_url"])  # the sandbox pays it
            paid = await p.call("GET", url)
            assert (paid.status_code, paid.json()["detail"]["code"]) == (409, "not_pending")

    asyncio.run(scenario())
