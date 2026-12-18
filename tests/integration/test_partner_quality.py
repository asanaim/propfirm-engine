"""The partner quality report and the switch that stops a partner's
commission (build plan section 11, line 6; D-15.62), through the API and
real records."""

import asyncio
from typing import Any

import asyncpg
import pytest

from propfirm.customers.cases_store import CaseStore
from tests.integration.test_customers import ADULT, LITE_10K, Platform, eventually, platform
from tests.integration.test_partner_commission import quick
from tests.integration.test_payouts import USDT

pytestmark = pytest.mark.integration

ADMIN = ("admin",)


async def staff(p: Platform, method: str, path: str, who: str, body: Any = None) -> Any:
    return await p.call(method, path, who, body, ADMIN)


async def bought(p: Platform, user: str, code: str) -> dict[str, Any]:
    """`user` registers with the partner's code and pays one Lite 10K."""
    made = await p.call("POST", "/me", user, {**ADULT, "full_name": user, "ref": code})
    assert made.json()["referral"]["accepted"] is True
    order: dict[str, Any] = (await p.call("POST", "/orders", user, LITE_10K)).json()
    await p.call("POST", order["pay_url"], user)
    return order


def test_the_report_and_the_stop_switch(database_url: str, valkey_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, quick()) as p:
            assert p.referrals is not None
            s = p.config.customer_schema
            await p.call("POST", "/me", "ref", {**ADULT, "full_name": "Partner One"})
            code = (await p.call("GET", "/me/referrals", "ref")).json()["code"]
            partner = await p.store.cif_by_subject("ref")
            assert partner is not None

            # nothing referred yet: no line
            empty = await staff(p, "GET", "/staff/partners/quality", "admin-1")
            assert empty.status_code == 200 and empty.json() == {"rows": []}

            first = await bought(p, "u1", code)
            second = await bought(p, "u2", code)
            assert await p.referrals.accrue(p.clock(), every_ms=0) == 2
            price = int(first["price_cents"])

            # u1's order refunded in part (two people), u2's charged back and lost
            asked = await staff(
                p,
                "POST",
                f"/staff/orders/{first['ord']}/refunds",
                "admin-1",
                {"amount_cents": 1_000, "reason": "goodwill"},
            )
            assert asked.status_code == 201, asked.text
            done = await staff(
                p,
                "POST",
                f"/staff/refunds/{asked.json()['rfd']}/decision",
                "admin-2",
                {"approve": True, "reason": "ok"},
            )
            assert done.json()["status"] == "approved", done.text
            body = {
                "amount_cents": price,
                "fee_cents": 1_500,
                "provider_case": "dispute-9",
                "reason": "cardholder dispute",
                "received_at": p.clock(),
            }
            cbk = (
                await staff(
                    p, "POST", f"/staff/orders/{second['ord']}/chargebacks", "admin-1", body
                )
            ).json()
            lost = await staff(
                p,
                "POST",
                f"/staff/chargebacks/{cbk['cbk']}/decision",
                "admin-2",
                {"outcome": "lost", "reason": "no evidence"},
            )
            assert lost.json()["status"] == "lost", lost.text
            # the chargeback's commission clawback, decided by a second person
            # (audit M18, D-15.121)
            taken = await staff(
                p,
                "POST",
                f"/staff/referrals/{second['ord']}/clawback/decision",
                "admin-2",
                {"approve": True, "reason": "charged back"},
            )
            assert taken.status_code == 200, taken.text

            # a detector hit and a paid payout on u1, as the records hold them
            u1 = await p.store.cif_by_subject("u1")
            assert u1 is not None
            acc = await eventually(lambda: _acc(p, first["ord"]))
            pool = await asyncpg.create_pool(database_url, min_size=1, max_size=1)
            try:
                cases = CaseStore(pool, s, p.config.schema)
                await cases.raise_alert(
                    u1.cif, acc, "detector", "integrity", "medium", {"key": "t"}, 0, p.clock()
                )
                await cases.raise_alert(
                    u1.cif, acc, "news_rule", "integrity", "low", {"key": "n"}, 0, p.clock()
                )
                now = p.clock()
                await pool.execute(
                    f"INSERT INTO {s}.wallets (wal, cif, network, address, added_at, added_by, "
                    f"detail) VALUES ('WAL99999999', $1, 'TRC20', $2, $3, 'u1', '{{}}')",
                    u1.cif,
                    USDT,
                    now,
                )
                await pool.execute(
                    f"INSERT INTO {s}.payouts (po, acc, cif, ord, wal, requested_at, "
                    f"trader_amount_cents, debit_cents, status) "
                    f"VALUES ('PO99999999', $1, $2, $3, 'WAL99999999', $4, 3000, 3750, 'paid')",
                    acc,
                    u1.cif,
                    first["ord"],
                    now,
                )
            finally:
                await pool.close()

            (row,) = (await staff(p, "GET", "/staff/partners/quality", "admin-1")).json()["rows"]
            assert (row["cif"], row["name"], row["code"]) == (partner.cif, "Partner One", code)
            assert (row["referred"], row["buyers"], row["orders"]) == (2, 2, 2)
            assert row["sales_cents"] == 2 * price
            assert (row["refunds"], row["refunded_cents"]) == (1, 1_000)
            assert (row["chargebacks"], row["chargeback_cents"]) == (1, price)
            assert (row["chargebacks_lost"], row["lost_cents"]) == (1, price)
            assert row["detector_hits"] == 1  # the news rule's alert is not a detector's
            assert (row["payouts"], row["payouts_cents"]) == (1, 3_000)
            net = 2 * price - 1_000 - price
            assert row["net_sales_cents"] == net
            assert row["payout_ratio_bp"] == 3_000 * 10_000 // net
            # the chargeback's clawback, once a second person approved it
            assert (row["earned_cents"], row["taken_back_cents"]) == (2 * 550, 550)
            assert row["cohort_alarm"] is False
            assert row["stop"]["stopped"] is False

            # a trader cannot use the report or the switch
            refused = await p.call("GET", "/staff/partners/quality", "u1")
            assert refused.status_code == 403
            why = {"reason": "chargebacks on referred traders"}
            url = f"/staff/partners/{partner.cif}/stop"
            assert (await p.call("POST", url, "u1", why)).status_code == 403
            unknown = await staff(p, "POST", f"/staff/partners/{u1.cif}/stop", "admin-1", why)
            assert unknown.status_code == 404  # u1 referred nobody

            # one person stops it
            stopped = await staff(p, "POST", url, "admin-1", why)
            assert stopped.status_code == 200, stopped.text
            assert (stopped.json()["stopped"], stopped.json()["stopped_by"]) == (True, "admin-1")
            again = await staff(p, "POST", url, "admin-2", why)
            assert (again.status_code, again.json()["detail"]["code"]) == (409, "stopped")
            mine = (await p.call("GET", "/me/referrals", "ref")).json()
            assert mine["stopped"] is True

            # while stopped: nothing spent, and a new buyer never earns
            spend = await p.call("POST", "/orders", "ref", {**LITE_10K, "commission": True})
            assert (spend.status_code, spend.json()["detail"]["code"]) == (
                409,
                "commission_stopped",
            )
            await bought(p, "u3", code)
            assert await p.referrals.accrue(p.clock(), every_ms=0) == 0

            # two people resume it: one asks, another confirms
            resume = f"/staff/partners/{partner.cif}/resume"
            ok = {"reason": "explained by the partner"}
            asked_back = await staff(p, "POST", resume, "admin-1", ok)
            assert asked_back.json()["asked_by"] == "admin-1" and asked_back.json()["stopped"]
            same = await staff(p, "POST", resume, "admin-1", ok)
            assert (same.status_code, same.json()["detail"]["code"]) == (409, "same_person")
            back = await staff(p, "POST", resume, "admin-2", ok)
            assert back.status_code == 200 and back.json()["stopped"] is False, back.text
            late = await staff(p, "POST", resume, "admin-2", ok)
            assert (late.status_code, late.json()["detail"]["code"]) == (409, "not_stopped")

            # u3 paid while the partner was stopped: still nothing; a new buyer earns
            assert await p.referrals.accrue(p.clock(), every_ms=0) == 0
            await bought(p, "u4", code)
            assert await p.referrals.accrue(p.clock(), every_ms=0) == 1
            mine = (await p.call("GET", "/me/referrals", "ref")).json()
            assert mine["stopped"] is False and mine["bought"] == 3

            # the switch is a record: never changed or removed
            pool = await asyncpg.create_pool(database_url, min_size=1, max_size=1)
            try:
                kinds = await pool.fetch(
                    f"SELECT kind, by_login FROM {s}.partner_commission_events ORDER BY id"
                )
                assert [tuple(k) for k in kinds] == [
                    ("stopped", "admin-1"),
                    ("resume_asked", "admin-1"),
                    ("resumed", "admin-2"),
                ]
                for sql in (
                    f"UPDATE {s}.partner_commission_events SET reason = 'x'",
                    f"DELETE FROM {s}.partner_commission_events",
                ):
                    with pytest.raises(asyncpg.RaiseError):
                        await pool.execute(sql)
            finally:
                await pool.close()

    asyncio.run(scenario())


async def _acc(p: Platform, ord_id: str) -> str | None:
    order = await p.store.order(ord_id)
    return None if order is None else order.acc
