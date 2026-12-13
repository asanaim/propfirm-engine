"""A trader's preferences (plan section 9, part A, line 9; D-15.75): the
time zone, and which notices reach them by email and by push. A notice
obeys the choice in force when it was written; security and money notices
are always emailed."""

import asyncio

import asyncpg
import pytest

from propfirm.customers.notifications import (
    NOTICE_KINDS,
    NotificationStore,
    insert_notice,
    pass_notice,
    purchase_notice,
)
from propfirm.customers.preferences import OPTIONAL
from propfirm.customers.push import PAGES, PushStore
from propfirm.customers.webpush import Subscription
from tests.integration.test_customers import ADULT, platform
from tests.integration.test_push import FCM, _browser

pytestmark = pytest.mark.integration
CIF = "CIF00000001"


def test_every_kind_offered_is_a_notice_the_portal_pushes() -> None:
    assert set(OPTIONAL) <= set(NOTICE_KINDS)
    assert set(OPTIONAL) <= set(PAGES)
    assert "marketing" not in OPTIONAL  # its own consent (D-15.54)


def test_choices_and_what_they_stop(database_url: str, valkey_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, start_engine=False) as p:
            assert (await p.call("GET", "/me/preferences")).status_code == 404  # no CIF yet
            await p.call("POST", "/me", body=ADULT)
            first = (await p.call("GET", "/me/preferences")).json()
            assert first["time_zone"] is None
            rows = {(n["kind"], n["channel"]): n for n in first["notices"]}
            assert all(n["on"] for n in first["notices"])
            assert rows[("purchase_paid", "email")]["fixed"] is True
            assert rows[("purchase_paid", "push")]["fixed"] is False
            assert rows[("wallet_changed", "push")]["fixed"] is True
            assert ("loss_warning", "email") not in rows  # pushed only

            # time zone: a real one, or back to the browser's
            put = await p.call("PUT", "/me/preferences/time-zone", body={"zone": "Asia/Dhaka"})
            assert put.json() == {"time_zone": "Asia/Dhaka"}
            bad = await p.call("PUT", "/me/preferences/time-zone", body={"zone": "Mars/Base"})
            assert (bad.status_code, bad.json()["detail"]["code"]) == (422, "unknown_zone")
            assert (await p.call("GET", "/me/preferences")).json()["time_zone"] == "Asia/Dhaka"
            await p.call("PUT", "/me/preferences/time-zone", body={"zone": None})
            assert (await p.call("GET", "/me/preferences")).json()["time_zone"] is None

            # a fixed channel and an unknown kind are refused
            fixed = await p.call(
                "PUT",
                "/me/preferences/notices",
                body={"kind": "purchase_paid", "channel": "email", "on": False},
            )
            assert (fixed.status_code, fixed.json()["detail"]["code"]) == (409, "fixed")
            unknown = await p.call(
                "PUT",
                "/me/preferences/notices",
                body={"kind": "nope", "channel": "push", "on": False},
            )
            assert (unknown.status_code, unknown.json()["detail"]["code"]) == (422, "unknown")

            pool = await asyncpg.create_pool(database_url, min_size=1, max_size=2)
            try:
                schema = p.config.customer_schema
                pushes = PushStore(pool, schema)
                await pushes.subscribe(CIF, Subscription(**_browser(FCM)), p.clock() - 1)
                mails = NotificationStore(pool, schema)

                async def write(kind: str, ts: int) -> str:
                    notice = (
                        pass_notice("ada@example.com", "Ada", "ACC00000001", "s1", None, ts)
                        if kind == "stage_passed"
                        else purchase_notice(
                            "ada@example.com", "Ada", "ORD00000001", "lite", 1_000_000, 5_500, ts
                        )
                    )
                    async with pool.acquire() as conn:
                        return await insert_notice(conn, schema, CIF, notice, ts, {})

                now = p.clock()
                before = await write("stage_passed", now)
                off = {"kind": "stage_passed", "channel": "email", "on": False}
                chosen = await p.call("PUT", "/me/preferences/notices", body=off)
                assert {(n["kind"], n["channel"]): n["on"] for n in chosen.json()["notices"]}[
                    ("stage_passed", "email")
                ] is False
                off_push = {"kind": "purchase_paid", "channel": "push", "on": False}
                assert (
                    await p.call("PUT", "/me/preferences/notices", body=off_push)
                ).status_code == 200
                later = p.clock() + 1
                after = await write("stage_passed", later)
                bought = await write("purchase_paid", later)

                emailed = {n.ntf for n in await mails.pending()}
                assert before in emailed  # written while email was on: still sent
                assert after not in emailed  # switched off for email
                assert bought in emailed  # always emailed

                due = {d.ntf for d in await pushes.due(later)}
                assert {before, after} <= due  # push for passes stays on
                assert bought not in due  # its push is off

                # back on: new notices are sent, the one written while off is not
                on = {**off, "on": True}
                await p.call("PUT", "/me/preferences/notices", body=on)
                again = await write("stage_passed", p.clock() + 2)
                emailed = {n.ntf for n in await mails.pending()}
                assert again in emailed and after not in emailed
            finally:
                await pool.close()

    asyncio.run(scenario())
