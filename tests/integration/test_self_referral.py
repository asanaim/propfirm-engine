"""Self-referral (D-15.113) through real records: a commission whose partner
and referred customer are in one identity cluster raises one medium fraud
alert on the partner, opens a case, and the case holds the commission."""

import asyncio
import json

import asyncpg
import pytest

from tests.integration.test_corrections import project
from tests.integration.test_customers import ADULT, LITE_10K, platform
from tests.integration.test_partner_commission import earn, quick

pytestmark = pytest.mark.integration


def test_a_partner_referring_themself_is_held(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, quick()) as p:
            jobs = p.detectors
            assert jobs is not None
            await p.call("POST", "/me", "ref", {**ADULT, "full_name": "Ref Partner"})
            await earn(p, database_url, "ref", "alt")
            await project(p, database_url)  # the read schema the other detectors read
            # not linked: nothing to raise, the commission is usable
            assert await jobs.run(p.clock(), every_ms=0) == 0
            mine = (await p.call("GET", "/me/referrals", "ref")).json()
            assert (mine["held"], mine["usable_cents"]) == (False, 550)

            referrer = await p.store.cif_by_subject("ref")
            referred = await p.store.cif_by_subject("alt")
            assert referrer is not None and referred is not None
            a, b = sorted((referrer.cif, referred.cif))
            now = p.clock()
            conn = await asyncpg.connect(database_url)
            try:
                await conn.execute(
                    f"INSERT INTO {p.config.customer_schema}.cluster_links "
                    f"(a_cif, b_cif, reason, evidence, first_seen, last_seen) "
                    f"VALUES ($1, $2, 'trades', '{{}}', $3, $3)",
                    a,
                    b,
                    now,
                )
                assert await jobs.run(now, every_ms=0) == 1
                assert await jobs.run(now, every_ms=0) == 0  # once per order
                rows = await conn.fetch(
                    f"SELECT cif, acc, cas, kind, severity, detail::text AS detail "
                    f"FROM {p.config.customer_schema}.alerts WHERE source = 'detector'"
                )
            finally:
                await conn.close()
            (row,) = rows
            assert (row["cif"], row["acc"], row["kind"], row["severity"]) == (
                referrer.cif,
                None,
                "fraud",
                "medium",
            )
            detail = json.loads(row["detail"])
            assert detail["detector"] == "self_referral"
            assert (detail["referred"], detail["amount_cents"], detail["cluster"]) == (
                referred.cif,
                550,
                a,
            )

            # the open case holds the commission: shown, and refused at use
            mine = (await p.call("GET", "/me/referrals", "ref")).json()
            assert (mine["held"], mine["usable_cents"]) == (True, 550)
            paid_with = {**LITE_10K, "commission": True}
            held = await p.call("POST", "/orders", "ref", paid_with)
            assert held.json()["detail"]["code"] == "commission_held", held.text

    asyncio.run(scenario())
