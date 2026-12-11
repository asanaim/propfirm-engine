"""Browser notifications through the API and the outbox (rule AC12; D-15.42):
off until the key pair is approved and switched on; a trader turns them on
per browser; each notice goes to the browsers that were on when it was
written, once; a browser gone is ended; a failure is tried again later."""

import asyncio
import os

import asyncpg
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from propfirm.customers.notifications import Notice, insert_notice
from propfirm.customers.push import FRESH_MS, RETRY_MS
from propfirm.customers.webpush import b64u_encode, point_bytes
from propfirm.service.feeder import now_ms
from tests.integration.test_customers import ADULT, platform
from tests.integration.test_settings import ADMIN, OWNERS, two_admins, two_owners

pytestmark = pytest.mark.integration

FCM = "https://fcm.googleapis.com/fcm/send/abc123"
MOZ = "https://updates.push.services.mozilla.com/wpush/v2/xyz"
CIF = "CIF00000001"


def _pair() -> tuple[str, str]:
    """A key pair made for this test only."""
    key = ec.generate_private_key(ec.SECP256R1())
    private = b64u_encode(key.private_numbers().private_value.to_bytes(32, "big"))
    return b64u_encode(point_bytes(key.public_key())), private


def _browser(endpoint: str) -> dict[str, str]:
    key = ec.generate_private_key(ec.SECP256R1())
    return {
        "endpoint": endpoint,
        "p256dh": b64u_encode(point_bytes(key.public_key())),
        "auth": b64u_encode(os.urandom(16)),
    }


def test_push_off_until_the_key_then_each_notice_once(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    offset = [0]
    base = now_ms()

    def clock() -> int:
        return base + offset[0]

    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, owners=OWNERS, clock=clock) as p:
            assert p.push is not None and p.push_sender is not None
            await p.call("POST", "/me", body=ADULT)
            assert (await p.call("GET", "/me/push")).json() == {"key": None, "browsers": 0}
            early = await p.call("POST", "/me/push", body=_browser(FCM))
            assert early.status_code == 409 and early.json()["detail"]["code"] == "push_off"

            public, private = _pair()
            other, _ = _pair()
            slots = (await p.call("GET", "/admin/extensions", "admin-1", None, ADMIN)).json()
            assert slots["push"] == {
                "provider": "webpush",
                "enabled": False,
                "public_id": "",
                "secret": False,
            }
            on = {"enabled": True, "public_id": public, "reason": "browser alerts"}
            first = await p.call("PUT", "/admin/extensions/push", "admin-1", on, ADMIN)
            assert first.json()["detail"]["code"] == "secret_first"
            bad = await p.call(
                "PUT",
                "/admin/extensions/push/secret",
                "owner-a",
                {"value": "not-a-key", "reason": "push key"},
                (),
            )
            assert bad.status_code == 422 and bad.json()["detail"]["code"] == "bad_key"
            secret = {"value": private, "reason": "push key"}
            done = await two_owners(p, "/admin/extensions/push/secret", secret)
            assert done.status_code == 200, done.text
            wrong = {**on, "public_id": other}
            mismatch = await p.call("PUT", "/admin/extensions/push", "admin-1", wrong, ADMIN)
            assert mismatch.status_code == 422
            assert mismatch.json()["detail"]["code"] == "key_mismatch"
            assert (await two_admins(p, "/admin/extensions/push", on)).status_code == 200
            slots = (await p.call("GET", "/admin/extensions", "admin-1", None, ADMIN)).json()
            assert slots["push"]["enabled"] is True and slots["push"]["secret"] is True
            assert private not in str(slots)
            # the public view stays the portal's script slots
            assert "push" not in (await p.api.get("/site/extensions")).json()

            assert (await p.call("GET", "/me/push")).json() == {"key": public, "browsers": 0}
            elsewhere = await p.call("POST", "/me/push", body=_browser("https://evil.test/x"))
            assert elsewhere.status_code == 422
            phone = _browser(FCM)
            made = await p.call("POST", "/me/push", body=phone)
            assert made.status_code == 201 and made.json() == {"on": True, "browsers": 1}
            again = await p.call("POST", "/me/push", body=phone)  # the same browser
            assert again.json()["browsers"] == 1
            laptop = _browser(MOZ)
            assert (await p.call("POST", "/me/push", body=laptop)).json()["browsers"] == 2

            pool = await asyncpg.create_pool(database_url, min_size=1, max_size=2)
            try:
                schema = p.config.customer_schema

                async def notice(kind: str, subject: str, at: int) -> str:
                    async with pool.acquire() as conn:
                        n = Notice(kind, "ada@example.com", subject, "body")
                        return await insert_notice(conn, schema, CIF, n, at, {})

                ntf = await notice("payout_update", "Payout PO1 sent", base + 10)
                await notice("account_statement", "Your week", base + 10)  # email only
                assert await p.push.advance(base + 20) == 2  # both browsers
                assert await p.push.advance(base + 30) == 0  # once
                sent = p.push_sender.sent
                assert sorted(r.endpoint for r in sent) == [FCM, MOZ]
                assert all(r.headers["Authorization"].startswith("vapid t=") for r in sent)
                assert all(r.headers["Urgency"] == "normal" for r in sent)
                assert all(r.headers["Content-Encoding"] == "aes128gcm" for r in sent)
                events = await p.push.store.for_notice(ntf)
                assert [e["kind"] for e in events] == ["sent", "sent"]

                # a failure is tried again after the wait
                p.push_sender.status = 500
                late = await notice("wallet_changed", "Wallet changed", base + 40)
                assert await p.push.advance(base + 50) == 0
                assert await p.push.advance(base + 60) == 0  # waiting
                p.push_sender.status = 201
                assert await p.push.advance(base + 50 + RETRY_MS) == 2
                kinds = [e["kind"] for e in await p.push.store.for_notice(late)]
                assert sorted(kinds) == ["failed", "failed", "sent", "sent"]
                assert p.push_sender.sent[-1].headers["Urgency"] == "high"

                # a notice not pushed within a day is not pushed at all
                p.push_sender.status = 500
                stale = await notice("ticket_answered", "Ticket answered", base + 70)
                assert await p.push.advance(base + 80) == 0
                p.push_sender.status = 201
                assert await p.push.advance(base + 70 + FRESH_MS + 1) == 0
                kinds = [e["kind"] for e in await p.push.store.for_notice(stale)]
                assert kinds == ["failed", "failed"]

                # both browsers withdrew: ended, never tried again
                p.push_sender.status = 410
                gone = await notice("stage_passed", "Stage passed", base + 90)
                assert await p.push.advance(base + 100) == 0
                assert {e["kind"] for e in await p.push.store.for_notice(gone)} == {"gone"}
                assert (await p.call("GET", "/me/push")).json()["browsers"] == 0
                p.push_sender.status = 201

                # a notice written before a browser was turned on is not pushed to it
                offset[0] = 1_000
                fresh = _browser(FCM + "-new")
                assert (await p.call("POST", "/me/push", body=fresh)).status_code == 201
                before = len(p.push_sender.sent)
                assert await p.push.advance(base + 1_010) == 0
                assert len(p.push_sender.sent) == before

                off = await p.call("POST", "/me/push/off", body={"endpoint": fresh["endpoint"]})
                assert off.json() == {"on": False, "browsers": 0}
                row = await pool.fetchrow(
                    f"SELECT reason FROM {schema}.push_subscription_ends e "
                    f"JOIN {schema}.push_subscriptions s USING (psb) WHERE s.endpoint = $1",
                    fresh["endpoint"],
                )
                assert row is not None and row["reason"] == "trader"
                with pytest.raises(asyncpg.RaiseError):
                    await pool.execute(f"UPDATE {schema}.push_events SET kind = 'sent'")
            finally:
                await pool.close()

    asyncio.run(scenario())


def test_a_browser_moves_to_the_trader_signed_in_last(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, owners=OWNERS) as p:
            public, private = _pair()
            key = {"value": private, "reason": "push key"}
            assert (await two_owners(p, "/admin/extensions/push/secret", key)).status_code == 200
            on = {"enabled": True, "public_id": public, "reason": "alerts"}
            assert (await two_admins(p, "/admin/extensions/push", on)).status_code == 200
            await p.call("POST", "/me", "u1", ADULT)
            await p.call("POST", "/me", "u2", ADULT)
            shared = _browser(FCM)
            assert (await p.call("POST", "/me/push", "u1", shared)).status_code == 201
            assert (await p.call("POST", "/me/push", "u2", shared)).status_code == 201
            assert (await p.call("GET", "/me/push", "u1")).json()["browsers"] == 0
            assert (await p.call("GET", "/me/push", "u2")).json()["browsers"] == 1

    asyncio.run(scenario())


def test_staff_notifications_reach_their_logins_browsers(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    """The bell's notifications, pushed to the Office browsers of the
    directory logins they reach (D-15.43)."""
    offset = [0]
    base = now_ms()

    def clock() -> int:
        return base + offset[0]

    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, owners=OWNERS, clock=clock) as p:
            assert p.staff_push is not None and p.push_sender is not None and p.desk is not None
            assert (await p.call("GET", "/staff/push", "owner-a", None, ())).json() == {
                "key": None,
                "browsers": 0,
            }
            early = await p.call("POST", "/staff/push", "owner-a", _browser(FCM), ())
            assert early.status_code == 409 and early.json()["detail"]["code"] == "push_off"

            public, private = _pair()
            key = {"value": private, "reason": "push key"}
            assert (await two_owners(p, "/admin/extensions/push/secret", key)).status_code == 200
            on = {"enabled": True, "public_id": public, "reason": "alerts"}
            assert (await two_admins(p, "/admin/extensions/push", on)).status_code == 200

            mine = await p.call("GET", "/staff/push", "owner-a", None, ())
            assert mine.json() == {"key": public, "browsers": 0}
            # a login known only by its sign-in role is never offered them
            legacy = await p.call("GET", "/staff/push", "staff-1", None, ("staff",))
            assert legacy.json()["key"] is None
            refused = await p.call("POST", "/staff/push", "staff-1", _browser(MOZ), ("staff",))
            assert refused.status_code == 409
            assert refused.json()["detail"]["code"] == "not_in_directory"
            trader = await p.call("GET", "/staff/push", "u1")
            assert trader.status_code == 403

            offset[0] = 5  # after the notifications the key's approvals raised
            office = _browser(FCM + "-office")
            made = await p.call("POST", "/staff/push", "owner-a", office, ())
            assert made.status_code == 201 and made.json() == {"on": True, "browsers": 1}

            first = await p.desk.notify(
                "payout.authorise", "test", "PO00000001", "Authorise", "", base + 10
            )
            assert await p.staff_push.advance(base + 20) == 1
            assert await p.staff_push.advance(base + 30) == 0  # once
            sent = p.push_sender.sent[-1]
            assert sent.endpoint == office["endpoint"] and sent.headers["Urgency"] == "normal"
            events = await p.staff_push.store.for_notification(first)
            assert [e["kind"] for e in events] == ["sent"]

            # acknowledged before it went: not pushed
            p.push_sender.status = 500
            seen = await p.desk.notify(
                "payout.authorise", "test", "PO00000002", "Again", "", base + 40
            )
            assert await p.staff_push.advance(base + 50) == 0  # failed, waits
            ack = await p.call("POST", f"/staff/notifications/{seen}/ack", "owner-a", None, ())
            assert ack.status_code == 200, ack.text
            p.push_sender.status = 201
            assert await p.staff_push.advance(base + 50 + RETRY_MS) == 0
            # an urgent one goes as urgent
            await p.desk.notify(
                "payout.authorise", "test", "PO00000003", "Now", "", base + 60, True
            )
            assert await p.staff_push.advance(base + 70 + RETRY_MS) == 1
            assert p.push_sender.sent[-1].headers["Urgency"] == "high"

            off = await p.call(
                "POST", "/staff/push/off", "owner-a", {"endpoint": office["endpoint"]}, ()
            )
            assert off.json() == {"on": False, "browsers": 0}
            pool = await asyncpg.create_pool(database_url, min_size=1, max_size=1)
            try:
                schema = p.config.staff_schema
                row = await pool.fetchrow(
                    f"SELECT reason FROM {schema}.push_subscription_ends e "
                    f"JOIN {schema}.push_subscriptions s USING (psb) WHERE s.endpoint = $1",
                    office["endpoint"],
                )
                assert row is not None and row["reason"] == "member"
                with pytest.raises(asyncpg.RaiseError):
                    await pool.execute(f"UPDATE {schema}.push_events SET kind = 'sent'")
            finally:
                await pool.close()

    asyncio.run(scenario())
