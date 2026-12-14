"""What the buyer agreed to, kept with each order (D-15.80): the policy
pages in force and whether the two checkout boxes were ticked, written in
the order's own transaction and never changed."""

import asyncio
from fractions import Fraction

import asyncpg
import pytest

from propfirm.customers.sources import OrderConsent
from tests.integration.test_customers import ADULT, LITE_10K, platform

pytestmark = pytest.mark.integration


def test_each_order_keeps_what_the_buyer_agreed_to(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, start_engine=False) as p:
            await p.call("POST", "/me", body=ADULT)
            in_force = [
                (page["slug"], page["version"])
                for page in (await p.call("GET", "/policies")).json()
            ]

            # from the portal: the boxes ticked, the pages in force kept
            ticked = await p.call("POST", "/orders", body={**LITE_10K, "consent": True})
            assert ticked.status_code == 201, ticked.text
            ord_id = ticked.json()["ord"]
            assert await p.store.consent_of(ord_id) == OrderConsent(tuple(in_force), True)
            shown = (await p.call("GET", f"/orders/{ord_id}")).json()["consent"]
            assert shown == {
                "pages": [{"slug": s, "version": v} for s, v in in_force],
                "ticked": True,
            }

            # from a client that sends no boxes: kept as not ticked
            plain = await p.call("POST", "/orders", body=LITE_10K)
            assert plain.status_code == 201, plain.text
            agreed = await p.store.consent_of(plain.json()["ord"])
            assert agreed is not None and agreed.ticked is False
            assert (
                await p.call("POST", "/orders", body={**LITE_10K, "consent": "yes"})
            ).status_code == 422

            # the pages round-trip in order, and an older order has none
            me = await p.store.cif_by_subject("u1")
            assert me is not None
            pages = (("terms", 3), ("refunds", 1))
            kept = await p.store.create_order(
                cif=me.cif,
                product_id="lite",
                size_cents=1_000_000,
                list_price_cents=8_900,
                discount_kind="none",
                discount=Fraction(0),
                discount_code=None,
                price_cents=8_900,
                rsv_id="lite-s1-v2",
                provider="sandbox",
                ts=p.clock(),
                consent=OrderConsent(pages, True),
            )
            assert await p.store.consent_of(kept.ord) == OrderConsent(pages, True)
            older = await p.store.create_order(
                cif=me.cif,
                product_id="lite",
                size_cents=1_000_000,
                list_price_cents=8_900,
                discount_kind="none",
                discount=Fraction(0),
                discount_code=None,
                price_cents=8_900,
                rsv_id="lite-s1-v2",
                provider="sandbox",
                ts=p.clock(),
            )
            assert await p.store.consent_of(older.ord) is None
            assert (await p.call("GET", f"/orders/{older.ord}")).json()["consent"] is None

            # kept as written
            conn = await asyncpg.connect(database_url)
            try:
                with pytest.raises(asyncpg.PostgresError):
                    await conn.execute(
                        f"UPDATE {pg_schema}_c.order_consents SET ticked = false WHERE ord = $1",
                        ord_id,
                    )
            finally:
                await conn.close()

    asyncio.run(scenario())
