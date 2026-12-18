"""Refunds and chargebacks (D-14.22) through real records: a part refund
leaves the account, a full one ends it; a chargeback ends the account,
opens a case, proposes taking back the commission (held until a second
person decides, D-15.121) and holds purchases until it is won; every
step needs a second person; the books post each once, and the transaction
log shows every movement with the cash view's totals."""

import asyncio
from typing import Any

import pytest

from propfirm.customers.books import month_of
from tests.integration.test_customers import ADULT, LITE_10K, eventually, platform

pytestmark = pytest.mark.integration

ADMIN = ("admin",)


def test_refunds_and_chargebacks(database_url: str, valkey_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema) as p:
            assert p.books is not None and p.referrals is not None

            async def staff(method: str, path: str, who: str, body: Any = None) -> Any:
                return await p.call(method, path, who, body, ADMIN)

            async def status(acc: str) -> Any:
                view = await p.live.account(acc)
                return None if view is None else view.get("status")

            # u1: a part refund, then the rest
            await p.call("POST", "/me", "u1", ADULT)
            first = (await p.call("POST", "/orders", "u1", LITE_10K)).json()
            await p.call("POST", first["pay_url"], "u1")
            acc = "ACC00000001"
            await eventually(lambda: p.live.account(acc))
            price = int(first["price_cents"])
            url = f"/staff/orders/{first['ord']}/refunds"
            started = p.clock()
            # a proposal turned down moves no money
            asked = await staff("POST", url, "admin-1", {"amount_cents": 500, "reason": "twice"})
            assert asked.status_code == 201, asked.text
            turned_down = (
                await staff(
                    "POST",
                    f"/staff/refunds/{asked.json()['rfd']}/decision",
                    "admin-2",
                    {"approve": False, "reason": "already refunded"},
                )
            ).json()
            assert turned_down["status"] == "rejected"
            part = await staff(
                "POST", url, "admin-1", {"amount_cents": 1_000, "reason": "goodwill"}
            )
            assert part.status_code == 201, part.text
            rfd = part.json()["rfd"]
            decide = f"/staff/refunds/{rfd}/decision"
            same = await staff("POST", decide, "admin-1", {"approve": True, "reason": "ok"})
            assert (same.status_code, same.json()["detail"]["code"]) == (403, "same_person")
            done = (
                await staff("POST", decide, "admin-2", {"approve": True, "reason": "ok"})
            ).json()
            assert (done["status"], done["ended_acc"]) == ("approved", None)
            assert await status(acc) == "active"  # a part refund leaves the account
            over = await staff("POST", url, "admin-1", {"amount_cents": price, "reason": "x"})
            assert (over.status_code, over.json()["detail"]["code"]) == (409, "too_much")
            rest = (
                await staff(
                    "POST", url, "admin-1", {"amount_cents": price - 1_000, "reason": "all"}
                )
            ).json()
            ended = (
                await staff(
                    "POST",
                    f"/staff/refunds/{rest['rfd']}/decision",
                    "admin-2",
                    {"approve": True, "reason": "ok"},
                )
            ).json()
            assert ended["ended_acc"] == acc
            assert await status(acc) == "expired"

            # u2, referred by u1: a chargeback
            code = (await p.call("GET", "/me/referrals", "u1")).json()["code"]
            await p.call("POST", "/me", "u2", {**ADULT, "full_name": "Second", "ref": code})
            order = (await p.call("POST", "/orders", "u2", LITE_10K)).json()
            await p.call("POST", order["pay_url"], "u2")
            acc2 = "ACC00000002"
            await eventually(lambda: p.live.account(acc2))
            assert await p.referrals.accrue(p.clock(), every_ms=0) == 1
            body = {
                "amount_cents": price,
                "fee_cents": 1_500,
                "provider_case": "dispute-42",
                "reason": "cardholder dispute",
                "received_at": p.clock(),
            }
            refused = await p.call(
                "POST", f"/staff/orders/{order['ord']}/chargebacks", "staff-1", body, ("staff",)
            )
            assert refused.status_code == 403
            made = await staff("POST", f"/staff/orders/{order['ord']}/chargebacks", "admin-1", body)
            assert made.status_code == 201, made.text
            cbk = made.json()
            assert (cbk["status"], cbk["ended_acc"]) == ("open", acc2)
            assert cbk["cas"] is not None and cbk["cas"].startswith("CAS")
            assert await status(acc2) == "expired"
            # the commission is not taken back by the admin who recorded the
            # chargeback: it is proposed, held, and a second person decides
            # (audit M18, D-15.121)
            kinds = [e["kind"] for e in await p.referrals.entries()]
            assert kinds == ["accrued"]
            waiting = (await staff("GET", "/staff/referrals/clawbacks", "admin-2")).json()
            assert [(c["ord"], c["proposed_by"]) for c in waiting] == [(order["ord"], "admin-1")]
            statement = await p.referrals.statement("CIF00000001", p.clock() + 365 * 86_400_000)
            assert (statement.available_cents, statement.taken_back_cents) == (0, 0)
            assert statement.held_cents == statement.earned_cents > 0
            assert p.commission is not None  # nothing to spend or cash out meanwhile
            usable = await p.commission.usable("CIF00000001", p.clock() + 365 * 86_400_000)
            assert usable.usable_cents == 0
            decision = f"/staff/referrals/{order['ord']}/clawback/decision"
            own = await staff("POST", decision, "admin-1", {"approve": True, "reason": "cbk"})
            assert (own.status_code, own.json()["detail"]["code"]) == (403, "same_person")
            taken = await staff("POST", decision, "admin-2", {"approve": True, "reason": "cbk"})
            assert taken.status_code == 200, taken.text
            kinds = [e["kind"] for e in await p.referrals.entries()]
            assert sorted(kinds) == ["accrued", "clawback"]
            held = await p.call("POST", "/orders", "u2", LITE_10K)
            assert (held.status_code, held.json()["detail"]["code"]) == (403, "purchases_held")
            disputed = await staff(
                "POST",
                f"/staff/orders/{order['ord']}/refunds",
                "admin-2",
                {"amount_cents": 1, "reason": "x"},
            )
            assert (disputed.status_code, disputed.json()["detail"]["code"]) == (409, "disputed")
            outcome = f"/staff/chargebacks/{cbk['cbk']}/decision"
            mine = await staff("POST", outcome, "admin-1", {"outcome": "won", "reason": "evidence"})
            assert mine.status_code == 403
            won = (
                await staff("POST", outcome, "admin-2", {"outcome": "won", "reason": "evidence"})
            ).json()
            assert won["status"] == "won"
            again = await p.call("POST", "/orders", "u2", LITE_10K)
            assert again.status_code == 201, again.text

            # the books: each record once; the trial balance sums to zero
            await p.books.sync(p.clock(), every_ms=0)
            assert await p.books.sync(p.clock(), every_ms=0) == 0
            entries = (await staff("GET", "/staff/books/entries", "admin-1")).json()
            counted = sorted(e["kind"] for e in entries if e["kind"] != "reserve_sweep")
            assert counted == [
                "chargeback",
                "chargeback_won",
                "commission_accrued",
                "commission_clawback",
                "order_paid",
                "order_paid",
                "order_refunded",
                "order_refunded",
            ]
            tb = (await staff("GET", "/staff/books/trial-balance", "admin-1")).json()
            lines = {x["account"]: x["balance_cents"] for x in tb["lines"]}
            assert tb["total_cents"] == 0
            assert lines["income:refunds:lite"] == price
            assert lines["income:chargebacks:lite"] == 0  # won back
            assert lines["expense:processor_fees"] == 1_500
            listed = (await staff("GET", "/staff/refunds", "admin-1")).json()
            assert [r["status"] for r in listed] == ["approved", "approved", "rejected"]

            # the transaction log (rule AC20, D-15.37): refunds, the
            # chargeback, its fee and its return, counted as the cash view
            log = "/staff/reports/transactions"
            back = (await staff("GET", f"{log}?type=refund", "admin-1")).json()
            refunded = [(r["status"], r["amount_cents"], r["direction"]) for r in back["rows"]]
            assert sorted(refunded) == [
                ("approved", 1_000, "out"),
                ("approved", price - 1_000, "out"),
                ("rejected", 500, "out"),
            ]
            assert back["totals"] == {"count": 3, "in_cents": 0, "out_cents": price}
            assert {(r["cif"], r["acc"]) for r in back["rows"]} == {("CIF00000001", acc)}
            no = next(r for r in back["rows"] if r["status"] == "rejected")
            assert (no["ref"], no["settled_at"]) == (turned_down["rfd"], None)
            assert no["remark"] == f"{first['ord']} twice"
            one = (await staff("GET", f"{log}?ref={rfd}", "admin-1")).json()
            assert [(r["ref"], r["amount_cents"]) for r in one["rows"]] == [(rfd, 1_000)]
            case = (await staff("GET", f"{log}?ref={cbk['cbk']}", "admin-1")).json()
            moves = [
                (r["type"], r["direction"], r["amount_cents"], r["status"]) for r in case["rows"]
            ]
            assert sorted(moves) == [
                ("chargeback", "out", price, "won"),
                ("chargeback_fee", "out", 1_500, "won"),
                ("chargeback_won", "in", price, "won"),
            ]
            assert case["totals"] == {"count": 3, "in_cents": price, "out_cents": price + 1_500}
            assert {(r["cif"], r["acc"]) for r in case["rows"]} == {("CIF00000002", acc2)}
            assert case["rows"][0]["type"] == "chargeback_won"  # decided last: newest
            fee = next(r for r in case["rows"] if r["type"] == "chargeback_fee")
            assert fee["remark"] == f"{order['ord']} case dispute-42 processor fee"
            won_back = (await staff("GET", f"{log}?status=won", "admin-1")).json()
            assert won_back["totals"]["count"] == 3
            # the same money as the income statement's cash view
            months = f"?from={month_of(started)}&to={month_of(p.clock())}&view=cash"
            cash = (await staff("GET", f"/staff/books/income-statement{months}", "admin-1")).json()
            totals = [r for r in cash["rows"] if r["product"] == "all"]
            refunds_paid = sum(r["refunds_paid"] for r in totals)
            charged_back = sum(r["chargebacks"] for r in totals)
            assert (refunds_paid, charged_back) == (price, 1_500)
            assert back["totals"]["out_cents"] == refunds_paid
            assert case["totals"]["out_cents"] - case["totals"]["in_cents"] == charged_back
            bought = (await staff("GET", f"{log}?type=purchase", "admin-1")).json()
            assert bought["totals"]["in_cents"] == sum(r["received"] for r in totals)
            csv_text = (await staff("GET", f"{log}/export?ref={cbk['cbk']}", "admin-1")).text
            assert len(csv_text.strip().split("\r\n")) == 4  # the header and three rows
            assert [
                c["status"] for c in (await staff("GET", "/staff/chargebacks", "admin-1")).json()
            ] == ["won"]

            # the trader's emails (D-14.1): purchase, each refund, the chargeback;
            # the account ended by the full refund is named
            assert p.notifications is not None
            first_mail = await p.notifications.store.for_customer("CIF00000001")
            assert [n["kind"] for n in first_mail] == [
                "purchase_paid",
                "refund_approved",
                "refund_approved",
            ]
            assert f"account {acc} has ended" in first_mail[2]["body"]
            assert acc not in first_mail[1]["body"]  # a part refund ends nothing
            second_mail = await p.notifications.store.for_customer("CIF00000002")
            assert [n["kind"] for n in second_mail] == ["purchase_paid", "chargeback_recorded"]

    asyncio.run(scenario())
