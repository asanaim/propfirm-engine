"""Claims on the public site through the API (rule AC09; D-15.6)."""

import asyncio

import pytest

from tests.integration.test_cases import funded_instant
from tests.integration.test_customers import ADULT, platform
from tests.integration.test_settings import ADMIN, two_admins

pytestmark = pytest.mark.integration


def test_claims(database_url: str, valkey_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, funded=True) as p:
            consent = (await p.api.get("/testimonials/consent")).json()
            assert "withdraw" in consent["wording"]
            words = "Clear rules and fast support; the dashboard shows every limit."
            mine = {"quote": words, "consent": consent["version"]}

            # only a customer with an account writes one
            assert (await p.call("POST", "/me", "u2", ADULT)).status_code == 201
            early = await p.call("POST", "/me/testimonials", "u2", mine)
            assert early.json()["detail"]["code"] == "customer"

            await funded_instant(p)  # u1 (CIF00000002): a funded Instant account
            stale = await p.call("POST", "/me/testimonials", body=mine | {"consent": "0" * 12})
            assert stale.json()["detail"]["code"] == "consent"
            boast = mine | {"quote": "I made $5,000 in my first month, easy money here."}
            figures = await p.call("POST", "/me/testimonials", body=boast)
            assert figures.json()["detail"]["code"] == "figures"
            made = await p.call("POST", "/me/testimonials", body=mine)
            assert made.status_code == 201, made.text
            tid = made.json()["id"]
            again = await p.call("POST", "/me/testimonials", body=mine)
            assert again.status_code == 409

            # live figures: no evidence needed; typed ones need theirs
            live = {
                "fields": {"heading": "In numbers"},
                "items": [
                    {"label": "Traders", "value": "{traders}", "evidence": ""},
                    {"label": "Paid out", "value": "{paid_out}", "evidence": ""},
                ],
                "reason": "live counters",
            }
            assert (await two_admins(p, "/admin/site/stats", live)).status_code == 200
            typed = live | {"items": [{"label": "Paid", "value": "$1M+", "evidence": ""}]}
            bare = await p.call("PUT", "/admin/site/stats", "admin-1", typed, ADMIN)
            assert bare.status_code == 422

            chosen = {
                "fields": {"heading": "Traders say"},
                "items": [{"testimonial": str(tid)}],
                "reason": "first testimonial",
            }
            unknown = chosen | {"items": [{"testimonial": "999"}]}
            refused = await p.call("PUT", "/admin/site/testimonials", "admin-1", unknown, ADMIN)
            assert refused.status_code == 422
            assert (await two_admins(p, "/admin/site/testimonials", chosen)).status_code == 200
            partners = {
                "fields": {"heading": "Partners"},
                "items": [
                    {
                        "name": "Example Broker",
                        "logo": "/partners/example.svg",
                        "permission": "signed letter kept in the legal folder",
                        "permission_date": "2026-11-20",
                    }
                ],
                "reason": "partner logo with permission",
            }
            assert (await two_admins(p, "/admin/site/partners", partners)).status_code == 200

            site = (await p.api.get("/site")).json()
            # two registered traders; no payout paid yet, so that figure is left out
            assert site["stats"]["items"] == [{"label": "Traders", "value": "2"}]
            assert site["testimonials"]["items"] == [
                {
                    "id": tid,
                    "quote": words,
                    "name": "Ada T.",
                    "country": "DE",
                    "verified": "Verified: funded trader",
                }
            ]
            assert site["partners"]["items"] == [
                {"name": "Example Broker", "logo": "/partners/example.svg"}
            ]
            listed = (await p.call("GET", "/admin/testimonials", "admin-1", None, ADMIN)).json()
            assert listed[0]["cif"] == "CIF00000002" and listed[0]["withdrawn_at"] is None

            # withdrawing consent takes it off the site at once
            other = await p.call("POST", f"/me/testimonials/{tid}/withdraw", "u2")
            assert other.status_code == 404
            gone = await p.call("POST", f"/me/testimonials/{tid}/withdraw")
            assert gone.status_code == 200
            assert (await p.api.get("/site")).json()["testimonials"]["items"] == []
            stale_choice = await p.call("PUT", "/admin/site/testimonials", "admin-1", chosen, ADMIN)
            assert stale_choice.status_code == 422
            mine_now = (await p.call("GET", "/me/testimonials")).json()
            assert mine_now[0]["withdrawn_at"] is not None
            # a new one may be written after withdrawing
            assert (await p.call("POST", "/me/testimonials", body=mine)).status_code == 201

    asyncio.run(scenario())
