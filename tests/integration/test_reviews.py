"""The review request after a paid payout, end to end (plan section 11,
line 4; D-15.56): nothing while the firm has set no review page or before
the payout is paid; then the portal gets the request with the page; the
trader's first answer is recorded and the request goes away."""

import asyncio
from dataclasses import replace

import asyncpg
import pytest

from propfirm.customers.providers import PayoutOrder, PayoutStatus
from propfirm.policy import ReviewsPolicy
from propfirm.service.feeder import now_ms
from tests.integration.test_customers import ADULT, platform
from tests.integration.test_payouts import instant_without_consistency, ready_to_pay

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
            _, po, ts = await ready_to_pay(p, offset, clock)
            nothing = {"request": None}
            assert (await p.call("GET", "/me/review-request")).json() == nothing  # not paid yet
            early = await p.call("POST", f"/me/review-request/{po}", body={"answer": "opened"})
            assert early.json()["detail"]["code"] == "not_paid"

            for step in range(5):
                await p.payouts.advance(ts + step * 1_000)
            record = await p.payouts.store.payout(po)
            assert record is not None and record.status == "paid" and record.paid_at is not None
            offset["ms"] += 10 * 60_000  # the portal is opened after the payout was paid

            shown = (await p.call("GET", "/me/review-request")).json()["request"]
            assert shown == {
                "po": po,
                "paid_at": record.paid_at,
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
            assert first.json() == {"po": po, "answer": "dismissed", "recorded": True}
            again = await p.call("POST", f"/me/review-request/{po}", body={"answer": "opened"})
            assert again.json()["recorded"] is False  # the first answer stands
            assert (await p.call("GET", "/me/review-request")).json() == nothing

            conn = await asyncpg.connect(database_url)
            try:
                s = f"{pg_schema}_c"
                rows = await conn.fetch(f"SELECT po, answer FROM {s}.review_answers")
                with pytest.raises(asyncpg.RaiseError):
                    await conn.execute(f"DELETE FROM {s}.review_answers")
            finally:
                await conn.close()
            assert [(r["po"], r["answer"]) for r in rows] == [(po, "dismissed")]

    asyncio.run(scenario())


def test_no_review_page_asks_nobody(database_url: str, valkey_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema) as p:
            made = await p.call("POST", "/me", "u1", ADULT)
            assert made.status_code == 201, made.text
            assert (await p.call("GET", "/me/review-request", "u1")).json() == {"request": None}

    asyncio.run(scenario())
