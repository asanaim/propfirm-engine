"""Where each order came from, through real records (build plan section 11,
line 1; D-15.52): kept with the order from the portal's landing, the
partner from the customer's referral, and the sales by source report."""

import asyncio
from fractions import Fraction

import asyncpg
import pytest

from propfirm.customers.books import month_of
from propfirm.customers.sources import OrderSource
from tests.integration.test_customers import ADULT, LITE_10K, platform

pytestmark = pytest.mark.integration

ADMIN = ("admin",)


def test_orders_keep_their_source_and_the_report_counts_them(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema) as p:
            await p.call("POST", "/me", "ref", ADULT)
            code = (await p.call("GET", "/me/referrals", "ref")).json()["code"]
            await p.call("POST", "/me", "u1", {**ADULT, "full_name": "Referred", "ref": code})
            await p.call("POST", "/me", "u2", {**ADULT, "full_name": "Found Us"})

            # a referred customer's orders are the partner's, whatever the link says
            trial = await p.call("POST", "/me/trial", "u1", {"landing": {"source": "google"}})
            assert trial.status_code == 201
            tagged = {"source": "Google", "medium": "cpc", "campaign": "Black Friday"}
            partner = (
                await p.call("POST", "/orders", "u1", {**LITE_10K, "landing": tagged})
            ).json()
            await p.call("POST", partner["pay_url"], "u1")
            assert await p.store.order_source(partner["ord"]) == OrderSource(
                "partner", code, "google", "cpc", "black_friday", None
            )
            kept = await p.store.order_source(trial.json()["ord"])
            assert kept is not None and kept.channel == "partner"

            # a newsletter link, paid
            mail = {"source": "newsletter", "medium": "Email", "campaign": "dec"}
            emailed = (await p.call("POST", "/orders", "u2", {**LITE_10K, "landing": mail})).json()
            await p.call("POST", emailed["pay_url"], "u2")
            kept = await p.store.order_source(emailed["ord"])
            assert kept is not None and kept.channel == "email"

            # a search result, never paid
            found = {"referrer_host": "www.google.co.uk"}
            searched = (
                await p.call("POST", "/orders", "u2", {**LITE_10K, "landing": found})
            ).json()
            assert await p.store.order_source(searched["ord"]) == OrderSource(
                "search", None, None, None, None, "google.co.uk"
            )

            # values that are not tags or hosts are dropped, the order still goes
            junk = {"source": "<script>", "medium": "a" * 256, "referrer_host": "not a host"}
            plain = await p.call("POST", "/orders", "u2", {**LITE_10K, "landing": junk})
            assert plain.status_code == 201
            assert await p.store.order_source(plain.json()["ord"]) == OrderSource(
                "direct", None, None, None, None, None
            )
            too_long = {"campaign": "a" * 257}
            refused = await p.call("POST", "/orders", "u2", {**LITE_10K, "landing": too_long})
            assert refused.status_code == 422
            unknown = await p.call("POST", "/orders", "u2", {**LITE_10K, "landing": {"x": "1"}})
            assert unknown.status_code == 422

            # an order kept before sources were: counted as unrecorded
            u2 = await p.store.cif_by_subject("u2")
            assert u2 is not None
            older = await p.store.create_order(
                cif=u2.cif,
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
            assert await p.store.order_source(older.ord) is None

            # the source is kept as written
            conn = await asyncpg.connect(database_url)
            try:
                with pytest.raises(asyncpg.PostgresError):
                    await conn.execute(
                        f"UPDATE {pg_schema}_c.order_sources SET channel = 'paid' WHERE ord = $1",
                        emailed["ord"],
                    )
            finally:
                await conn.close()

            month = month_of(p.clock())
            url = f"/staff/books/sales-by-source?from={month}&to={month}"
            report = (await p.call("GET", url, "admin-1", None, ADMIN)).json()
            assert report["channels"] == [
                "partner",
                "paid",
                "email",
                "social",
                "search",
                "other",
                "direct",
            ]
            rows = {
                (r["channel"], r["partner"], r["source"], r["campaign"]): r for r in report["rows"]
            }
            # the trial is left out; each paid order counts what was paid
            assert rows[("partner", code, "google", "black_friday")]["placed"] == 1
            assert rows[("partner", code, "google", "black_friday")]["paid"] == 1
            assert (
                rows[("partner", code, "google", "black_friday")]["paid_cents"]
                == (partner["price_cents"])
            )
            assert rows[("email", None, "newsletter", "dec")]["paid"] == 1
            assert rows[("search", None, None, None)]["paid"] == 0
            assert rows[("direct", None, None, None)]["placed"] == 1
            assert rows[("unrecorded", None, None, None)]["placed"] == 1
            assert sum(r["placed"] for r in report["rows"]) == 5
            first = report["rows"][0]
            assert first["paid_cents"] == max(r["paid_cents"] for r in report["rows"])

            backwards = "/staff/books/sales-by-source?from=2026-02&to=2026-01"
            assert (await p.call("GET", backwards, "admin-1", None, ADMIN)).status_code == 422
            assert (await p.call("GET", url, "u1")).status_code == 403

    asyncio.run(scenario())
