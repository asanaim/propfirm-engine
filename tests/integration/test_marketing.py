"""Marketing messages end to end (plan section 11, line 3; rule AC25;
D-15.54): two people decide; an approved message is shown on the portal and
written to the outbox as a push row for traders who turned push on and
have a browser on; notice and push are off until a trader turns them on
(D-15.55); each choice is a record with the wording version; email is never
written while the operator's switch is off."""

import asyncio
import os
from dataclasses import replace

import asyncpg
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from propfirm.customers.marketing import WORDING_VERSION
from propfirm.customers.webpush import Subscription, b64u_encode, point_bytes
from propfirm.policy import MarketingPolicy, load_policy
from tests.integration.test_customers import ADULT, platform

pytestmark = pytest.mark.integration

ADMIN = ("admin",)
MESSAGE = {
    "title": "Two new account sizes",
    "body": "The 1-Step now comes in two new sizes. See them in the shop.",
    "link": "/shop",
}


def _browser(endpoint: str) -> Subscription:
    key = ec.generate_private_key(ec.SECP256R1())
    return Subscription(
        endpoint, b64u_encode(point_bytes(key.public_key())), b64u_encode(os.urandom(16))
    )


def test_marketing_messages_follow_each_traders_choice(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema) as p:
            assert p.push is not None
            cifs = {}
            for user in ("u1", "u2", "u3"):
                made = await p.call("POST", "/me", user, ADULT)
                assert made.status_code == 201, made.text
                cifs[user] = made.json()["cif"]
            for user in ("u1", "u2"):  # u3 has no browser turned on
                endpoint = f"https://fcm.googleapis.com/fcm/send/{user}"
                await p.push.store.subscribe(cifs[user], _browser(endpoint), p.clock())

            # opt in (D-15.55): notice and push off until the trader turns them
            # on; email not offered
            mine = (await p.call("GET", "/me/marketing", "u2")).json()
            assert mine["choices"] == {"notice": False, "push": False, "email": False}
            assert mine["email_offered"] is False and mine["version"] == WORDING_VERSION
            notice = {"channel": "notice", "on": True, "version": WORDING_VERSION}
            push = {"channel": "push", "on": True, "version": WORDING_VERSION}
            for user, change in (("u1", notice), ("u1", push), ("u2", notice), ("u3", push)):
                done = await p.call("PUT", "/me/marketing", user, change)
                assert done.json()["choices"][change["channel"]] is True, done.text
            stale = await p.call("PUT", "/me/marketing", "u2", {**push, "version": "0" * 12})
            assert stale.json()["detail"]["code"] == "wording"
            email = {"channel": "email", "on": True, "version": WORDING_VERSION}
            refused = await p.call("PUT", "/me/marketing", "u1", email)
            assert refused.json()["detail"]["code"] == "email_off"

            # two people decide; nothing is shown before approval
            outside = {**MESSAGE, "link": "https://example.com"}
            bad = await p.call("POST", "/staff/marketing", "admin-1", outside, ADMIN)
            assert bad.json()["detail"]["code"] == "link"
            proposed = await p.call("POST", "/staff/marketing", "admin-1", MESSAGE, ADMIN)
            assert proposed.status_code == 201, proposed.text
            mid = proposed.json()["id"]
            assert (await p.call("GET", "/me/messages", "u1")).json() == []
            url = f"/staff/marketing/{mid}/decision"
            own = await p.call("POST", url, "admin-1", {"decision": "approve"}, ADMIN)
            assert own.json()["detail"]["code"] == "same_person"
            ok = await p.call("POST", url, "admin-2", {"decision": "approve"}, ADMIN)
            assert ok.json() == {"id": mid, "state": "approved", "pushed": 1, "emailed": 0}
            again = await p.call("POST", url, "admin-2", {"decision": "reject"}, ADMIN)
            assert again.status_code == 409

            shown = (await p.call("GET", "/me/messages", "u1")).json()
            assert [(m["id"], m["title"], m["link"]) for m in shown] == [
                (mid, "Two new account sizes", "/shop")
            ]
            assert [m["id"] for m in (await p.call("GET", "/me/messages", "u2")).json()] == [mid]
            assert (await p.call("GET", "/me/messages", "u3")).json() == []  # never turned on
            desk = (await p.call("GET", "/staff/marketing", "admin-2", None, ADMIN)).json()
            assert desk["email"] is False and "/shop" in desk["links"]
            (row,) = desk["messages"]
            assert (row["state"], row["pushed"], row["emailed"]) == ("approved", 1, 0)

            conn = await asyncpg.connect(database_url)
            try:
                s = f"{pg_schema}_c"
                rows = await conn.fetch(
                    f"SELECT cif, kind, subject FROM {s}.notifications "
                    f"WHERE kind LIKE 'marketing%' ORDER BY ntf"
                )
                choices = await conn.fetch(
                    f"SELECT cif, channel, wanted, wording_version FROM {s}.marketing_choices "
                    f"ORDER BY id"
                )
                with pytest.raises(asyncpg.RaiseError):
                    await conn.execute(f"DELETE FROM {s}.marketing_choices")
            finally:
                await conn.close()
            # only u1: push on and a browser on (u2 never turned push on, u3 has
            # no browser)
            assert [(r["cif"], r["kind"], r["subject"]) for r in rows] == [
                (cifs["u1"], "marketing", "Two new account sizes")
            ]
            assert [(r["cif"], r["channel"], r["wanted"]) for r in choices] == [
                (cifs["u1"], "notice", True),
                (cifs["u1"], "push", True),
                (cifs["u2"], "notice", True),
                (cifs["u3"], "push", True),
            ]
            assert {r["wording_version"] for r in choices} == {WORDING_VERSION}
            # the push row is never emailed
            assert p.notifications is None or all(
                n.kind != "marketing" for n in await p.notifications.store.pending()
            )

    asyncio.run(scenario())


def test_email_rows_only_while_the_operator_switch_is_on(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    policy = load_policy()
    policy = replace(policy, marketing=MarketingPolicy(email=True))

    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, policy) as p:
            for user in ("u1", "u2"):
                await p.call("POST", "/me", user, ADULT)
            mine = (await p.call("GET", "/me/marketing", "u1")).json()
            assert mine["email_offered"] is True and mine["choices"]["email"] is False
            email = {"channel": "email", "on": True, "version": WORDING_VERSION}
            assert (await p.call("PUT", "/me/marketing", "u1", email)).status_code == 200
            made = await p.call("POST", "/staff/marketing", "admin-1", MESSAGE, ADMIN)
            url = f"/staff/marketing/{made.json()['id']}/decision"
            ok = await p.call("POST", url, "admin-2", {"decision": "approve"}, ADMIN)
            assert ok.json()["emailed"] == 1 and ok.json()["pushed"] == 0  # no browser on
            conn = await asyncpg.connect(database_url)
            try:
                body = await conn.fetchval(
                    f"SELECT body FROM {pg_schema}_c.notifications WHERE kind = 'marketing_email'"
                )
            finally:
                await conn.close()
            assert body.startswith("The 1-Step now comes in two new sizes.")
            assert "https://pipridge.test/profile" in body

    asyncio.run(scenario())
