"""The review request after a paid payout or an account that ended in a
breach, end to end (plan section 11, line 4; D-15.56, D-15.57): nothing
while the firm has set no review page or before the payout is paid; then
the portal gets the request with the page; the trader's first answer is
recorded and the request goes away; a trader who turns requests off is not
asked."""

import asyncio
from dataclasses import replace

import asyncpg
import pytest

from propfirm.customers.providers import PayoutOrder, PayoutStatus
from propfirm.policy import ReviewsPolicy, load_policy
from propfirm.service.feeder import now_ms
from tests.integration.test_customers import ADULT, platform
from tests.integration.test_payouts import instant_without_consistency, ready_to_pay
from tests.integration.test_support import breach

pytestmark = pytest.mark.integration
PAGE = "https://www.trustpilot.com/evaluate/pipridge.com"


class PaysAtOnce:
    """Sends and confirms each payout on the next check."""

    name = "at-once"

    async def send(self, order: PayoutOrder) -> str:
        return f"at-once-{order.payout}"

    async def status(self, ref: str) -> PayoutStatus:
        return PayoutStatus("paid", {"tx": "t1"})


def test_a_paid_payout_brings_one_review_request(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    offset = {"ms": 0}

    def clock() -> int:
        return now_ms() + offset["ms"]

    policy = replace(instant_without_consistency(), reviews=ReviewsPolicy(url=PAGE))

    async def scenario() -> None:
        async with platform(
            database_url,
            valkey_url,
            pg_schema,
            policy,
            funded=True,
            clock=clock,
            payout_provider=PaysAtOnce(),
        ) as p:
            assert p.payouts is not None
            acc, po, ts = await ready_to_pay(p, offset, clock)
            nothing = {"request": None}
            assert (await p.call("GET", "/me/review-request")).json() == nothing  # not paid yet
            early = await p.call("POST", f"/me/review-request/{po}", body={"answer": "opened"})
            assert early.json()["detail"]["code"] == "not_paid"
            live = await p.call("POST", f"/me/review-request/{acc}", body={"answer": "opened"})
            assert (live.status_code, live.json()["detail"]["code"]) == (409, "not_ended")

            for step in range(5):
                await p.payouts.advance(ts + step * 1_000)
            record = await p.payouts.store.payout(po)
            assert record is not None and record.status == "paid" and record.paid_at is not None
            offset["ms"] += 10 * 60_000  # the portal is opened after the payout was paid

            shown = (await p.call("GET", "/me/review-request")).json()["request"]
            assert shown == {
                "kind": "payout",
                "ref": po,
                "at": record.paid_at,
                "amount_cents": record.trader_amount_cents,
                "url": PAGE,
            }
            unknown = await p.call(
                "POST", "/me/review-request/PO99999999", body={"answer": "opened"}
            )
            assert unknown.status_code == 404
            bad = await p.call("POST", f"/me/review-request/{po}", body={"answer": "reward"})
            assert bad.status_code == 422

            first = await p.call("POST", f"/me/review-request/{po}", body={"answer": "dismissed"})
            assert first.json() == {"ref": po, "answer": "dismissed", "recorded": True}
            again = await p.call("POST", f"/me/review-request/{po}", body={"answer": "opened"})
            assert again.json()["recorded"] is False  # the first answer stands
            assert (await p.call("GET", "/me/review-request")).json() == nothing

            conn = await asyncpg.connect(database_url)
            try:
                s = f"{pg_schema}_c"
                rows = await conn.fetch(f"SELECT po, acc, answer FROM {s}.review_answers")
                with pytest.raises(asyncpg.RaiseError):
                    await conn.execute(f"DELETE FROM {s}.review_answers")
            finally:
                await conn.close()
            assert [(r["po"], r["acc"], r["answer"]) for r in rows] == [(po, None, "dismissed")]

    asyncio.run(scenario())


def test_no_review_page_asks_nobody(database_url: str, valkey_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema) as p:
            made = await p.call("POST", "/me", "u1", ADULT)
            assert made.status_code == 201, made.text
            assert (await p.call("GET", "/me/review-request", "u1")).json() == {"request": None}
            choice = await p.call("GET", "/me/review-choice", "u1")
            assert choice.json() == {"offered": False, "wanted": True}

    asyncio.run(scenario())


def test_an_account_that_ended_brings_a_request_and_the_trader_can_say_no(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    policy = replace(load_policy(), reviews=ReviewsPolicy(url=PAGE))

    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, policy) as p:
            assert (await p.call("POST", "/me", body=ADULT)).status_code == 201
            assert (await p.call("GET", "/me/review-choice")).json() == {
                "offered": True,
                "wanted": True,
            }
            acc = await breach(p)
            await p.lifecycle.poll(now_ms())

            shown = (await p.call("GET", "/me/review-request")).json()["request"]
            assert shown is not None
            assert (shown["kind"], shown["ref"], shown["amount_cents"], shown["url"]) == (
                "account",
                acc,
                None,
                PAGE,
            )
            assert (await p.call("POST", "/me", "u2", ADULT)).status_code == 201
            other = await p.call("POST", f"/me/review-request/{acc}", "u2", {"answer": "opened"})
            assert other.status_code == 404  # not their account
            bad_ref = await p.call(
                "POST", "/me/review-request/ORD00000001", body={"answer": "opened"}
            )
            assert bad_ref.status_code == 422

            # the trader turns requests off: nothing shown, and back on
            off = await p.call("PUT", "/me/review-choice", body={"wanted": False})
            assert off.json() == {"wanted": False}
            assert (await p.call("GET", "/me/review-request")).json() == {"request": None}
            again = await p.call("PUT", "/me/review-choice", body={"wanted": False})
            assert again.json() == {"wanted": False}
            on = await p.call("PUT", "/me/review-choice", body={"wanted": True})
            assert on.json() == {"wanted": True}
            assert (await p.call("GET", "/me/review-request")).json()["request"] == shown

            opened = await p.call("POST", f"/me/review-request/{acc}", body={"answer": "opened"})
            assert opened.json() == {"ref": acc, "answer": "opened", "recorded": True}
            assert (await p.call("GET", "/me/review-request")).json() == {"request": None}

            conn = await asyncpg.connect(database_url)
            try:
                s = f"{pg_schema}_c"
                choices = await conn.fetch(f"SELECT wanted FROM {s}.review_choices ORDER BY id")
                with pytest.raises(asyncpg.RaiseError):
                    await conn.execute(f"DELETE FROM {s}.review_choices")
            finally:
                await conn.close()
            assert [r["wanted"] for r in choices] == [False, True]  # the repeat wrote nothing

    asyncio.run(scenario())
