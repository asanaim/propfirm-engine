"""Regressions from the first external audit pass (Dec 2026) against
PostgreSQL: D02 a refund approved after a chargeback, D03 a correction
rejected while it is being approved, D07 formulas in the subscriber CSV, D11
an apprentice proposal approved twice at once, D12 two identity checks
opened at once."""

import asyncio
import json
from typing import Any

import asyncpg
import pytest

from propfirm.customers.corrections import CorrectionRefused, Corrections
from propfirm.service.feeder import now_ms
from propfirm.service.gateway import Outcome
from propfirm.staff.directory import Owner
from propfirm.staff.masking import MASK
from propfirm.staff.model import add_months
from tests.integration.test_customers import ADULT, LITE_10K, eventually, platform
from tests.integration.test_onboarding import funded_review_approved
from tests.integration.test_progression import quick_lite
from tests.integration.test_subscribers import token

pytestmark = pytest.mark.integration

ADMIN = ("admin",)
NONE: tuple[str, ...] = ()
OK = {"reason": "ok"}
OWNERS = (Owner("kc-owner-a", "Owner A"), Owner("kc-owner-b", "Owner B"))


# --- D02 ---------------------------------------------------------------------------------


def test_a_refund_is_not_approved_over_a_later_chargeback(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema) as p:

            async def staff(method: str, path: str, who: str, body: Any = None) -> Any:
                return await p.call(method, path, who, body, ADMIN)

            await p.call("POST", "/me", "u1", ADULT)
            order = (await p.call("POST", "/orders", "u1", LITE_10K)).json()
            await p.call("POST", order["pay_url"], "u1")
            await eventually(lambda: p.live.account("ACC00000001"))
            price = int(order["price_cents"])
            refunds = f"/staff/orders/{order['ord']}/refunds"
            rfd = (
                await staff("POST", refunds, "admin-1", {"amount_cents": price, "reason": "g"})
            ).json()["rfd"]
            body = {
                "amount_cents": price,
                "fee_cents": 0,
                "provider_case": "c1",
                "reason": "bank",
                "received_at": p.clock(),
            }
            made = await staff("POST", f"/staff/orders/{order['ord']}/chargebacks", "admin-1", body)
            assert made.status_code == 201, made.text  # a chargeback is not ours to refuse
            decide = f"/staff/refunds/{rfd}/decision"
            refused = await staff("POST", decide, "admin-2", {"approve": True, "reason": "ok"})
            assert (refused.status_code, refused.json()["detail"]["code"]) == (409, "disputed")
            # rejecting it is still possible
            rejected = await staff("POST", decide, "admin-2", {"approve": False, "reason": "cb"})
            assert rejected.json()["status"] == "rejected"

    asyncio.run(scenario())


# --- D03 ---------------------------------------------------------------------------------


class SlowEngine:
    def __init__(self) -> None:
        self.got: list[str] = []
        self.started = asyncio.Event()

    async def submit(self, item: object, wait_s: float = 5.0) -> Outcome:
        self.started.set()
        await asyncio.sleep(0.1)
        self.got.append(type(item).__name__)
        return Outcome(entry_id="1-0", seq=1, events=({"type": "BalanceCorrected"},))


async def corrections_table(pool: asyncpg.Pool, s: str) -> None:
    await pool.execute(f"CREATE SCHEMA {s}")
    await pool.execute(
        f"CREATE TABLE {s}.corrections (cor text PRIMARY KEY, symbol text, price_seq bigint, "
        f"bad_price bigint, good_price bigint, price_ts bigint, reason text, items jsonb, "
        f"status text, proposed_by text, proposed_at bigint, decided_by text, "
        f"decided_at bigint, outcome jsonb)"
    )
    # who owns the account (L4, D-15.138)
    await pool.execute(f"CREATE TABLE {s}.cif (cif text PRIMARY KEY, subject text)")
    await pool.execute(f"CREATE TABLE {s}.accounts (acc text PRIMARY KEY, cif text)")
    await pool.execute(f"INSERT INTO {s}.cif VALUES ('CIF00000001', 'admin-own')")
    await pool.execute(f"INSERT INTO {s}.accounts VALUES ('ACC00000001', 'CIF00000001')")
    items = [{"account_id": "ACC00000001", "amount_cents": 50_000, "reinstate": True,
              "fills": 1, "manual": []}]  # fmt: skip
    await pool.execute(
        f"INSERT INTO {s}.corrections VALUES ('COR00000001', 'EUR/USD', 1, 1, 2, 1, 'r', "
        f"$1::jsonb, 'proposed', 'staff-a', 1, NULL, NULL, NULL)",
        json.dumps(items),
    )


@pytest.mark.parametrize("second", ["reject", "approve"])
def test_a_correction_decided_during_its_approval_waits(database_url: str, pg_schema: str,
                                                        second: str) -> None:  # fmt: skip
    async def scenario() -> None:
        pool = await asyncpg.create_pool(database_url, min_size=2, max_size=4)
        try:
            await corrections_table(pool, pg_schema)
            engine = SlowEngine()
            c = Corrections(pool, pg_schema, pg_schema, pg_schema, engine)
            first = asyncio.create_task(c.approve("COR00000001", "admin-b", 2))
            await engine.started.wait()
            with pytest.raises(CorrectionRefused) as exc:
                if second == "reject":
                    await c.reject("COR00000001", "admin-c", 2)
                else:
                    await c.approve("COR00000001", "admin-c", 2)
            assert exc.value.code == "decided"
            done = await first
            assert done["status"] == "applied" and done["decided_by"] == "admin-b"
            assert engine.got == ["CorrectBalance", "ReinstateAccount"]  # once
        finally:
            await pool.close()

    asyncio.run(scenario())


def test_the_proposer_never_approves_even_as_admin(database_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        pool = await asyncpg.create_pool(database_url, min_size=1, max_size=2)
        try:
            await corrections_table(pool, pg_schema)
            engine = SlowEngine()
            c = Corrections(pool, pg_schema, pg_schema, pg_schema, engine)
            with pytest.raises(CorrectionRefused) as exc:
                await c.approve("COR00000001", "staff-a", 2)
            assert exc.value.code == "same_person" and engine.got == []
        finally:
            await pool.close()

    asyncio.run(scenario())


def test_nobody_decides_a_correction_of_their_own_account(
    database_url: str, pg_schema: str
) -> None:
    """L4 (D-15.138): the owner of a corrected account neither approves nor
    rejects it, even as an admin."""

    async def scenario() -> None:
        pool = await asyncpg.create_pool(database_url, min_size=1, max_size=2)
        try:
            await corrections_table(pool, pg_schema)
            engine = SlowEngine()
            c = Corrections(pool, pg_schema, pg_schema, pg_schema, engine)
            for decide in (c.approve, c.reject):
                with pytest.raises(CorrectionRefused) as exc:
                    await decide("COR00000001", "admin-own", 2)
                assert exc.value.code == "own_account"
            assert engine.got == []
        finally:
            await pool.close()

    asyncio.run(scenario())


# --- D07 ---------------------------------------------------------------------------------


def test_the_subscriber_csv_neutralises_formulas(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema) as p:
            assert p.mailer is not None
            shown = (await p.api.get("/subscribe")).json()
            email = '=hyperlink("//x.io")@evil.io'
            body = {"email": email, "source": "footer", "version": shown["version"]}
            asked = await p.api.post("/subscribers", json=body, headers={"X-Country": "=1+2"})
            assert asked.status_code == 202, asked.text
            _, _, text = p.mailer.sent[-1]
            confirm = {"token": token(text, "/subscribe/confirm")}
            assert (await p.api.post("/subscribers/confirm", json=confirm)).json() == {
                "confirmed": True
            }
            csv = await p.call("GET", "/staff/subscribers.csv", "admin-1", None, ADMIN)
            row = csv.text.strip().splitlines()[1]
            assert row.startswith("'=hyperlink(") or row.startswith("\"'=hyperlink("), row
            assert row.endswith(",")  # a country header that is no country is dropped (pass 3, D05)

    asyncio.run(scenario())


# --- D11 ---------------------------------------------------------------------------------


async def ok(p: Any, who: str, method: str, url: str, body: object = None,
             roles: tuple[str, ...] = NONE) -> Any:  # fmt: skip
    response = await p.call(method, url, who, body, roles)
    assert response.status_code in (200, 201), response.text
    return response.json()


@pytest.mark.parametrize("second", ["approve", "reject"])
def test_an_apprentice_proposal_is_carried_out_once(
    database_url: str, valkey_url: str, pg_schema: str, second: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, start_engine=False,
                            owners=OWNERS) as p:  # fmt: skip
            # an integrity lead (trained), who mentors an apprentice in integrity
            body: dict[str, Any] = {"subject": "kc-lead", "name": "Lead", "kind": "staff",
                    "sections": {"integrity": 3}, "reason": "hired"}  # fmt: skip
            lead = await ok(p, "kc-owner-a", "POST", "/staff/members", body)
            await ok(p, "kc-owner-a", "POST", f"/staff/members/{lead['sid']}/training",
                     {"section": "integrity", "note": "passed"})  # fmt: skip
            await ok(p, "kc-owner-b", "POST", f"/staff/grants/{lead['grants'][0]['grt']}/approve",
                     OK)  # fmt: skip
            term = add_months(p.clock(), 4)
            body = {"subject": "kc-app", "name": "Learner", "kind": "apprentice",
                    "mentor": lead["sid"], "sections": {"integrity": 0}, "ends_at": term,
                    "reason": "intake"}  # fmt: skip
            # a lead does not propose sections [decided 6 Nov 2026]: an owner
            # (or an admin) joins the apprentice to integrity; the other owner approves
            refused = await p.call("POST", "/staff/members", "kc-lead", body, NONE)
            assert refused.status_code == 403
            app = await ok(p, "kc-owner-a", "POST", "/staff/members", body)
            for g in app["grants"]:
                await ok(p, "kc-owner-b", "POST", f"/staff/grants/{g['grt']}/approve", OK)
            me = await ok(p, "kc-app", "GET", "/staff/me")
            assert me["access"]["sections"] == {"integrity": "T0"}

            # a customer and a case about them
            await ok(p, "u1", "POST", "/me", ADULT, ("trader",))
            alert = {"cif": "CIF00000001", "kind": "fraud", "severity": "high", "reason": "ip"}
            case = await ok(p, "kc-lead", "POST", "/staff/cases", alert)
            cas = case["cas"]

            # masked reads: the same record, personal data hidden
            event = {"event_id": "2026-11-20-test", "title": "Test", "scope": "currency",
                     "currency": "USD", "ts": p.clock() + 86_400_000,
                     "reason": "example"}  # fmt: skip
            await p.call(
                "POST", "/staff/news/events", "kc-owner-a", event, NONE
            )  # sent, maybe pending
            full = await ok(p, "kc-lead", "GET", "/staff/news")
            masked = await ok(p, "kc-app", "GET", "/staff/news")
            assert full["actions"][0]["author_email"] == "kc-owner-a@example.com"
            assert masked["actions"][0]["author_email"] == MASK
            assert masked["actions"][0]["event_id"] == full["actions"][0]["event_id"]
            assert (
                await p.call("GET", f"/staff/cases/{cas}", "kc-app", None, NONE)
            ).status_code == 200

            # never act directly: propose, the mentor decides
            note = await p.call("POST", f"/staff/cases/{cas}/notes", "kc-app", {"text": "x"}, NONE)
            assert note.status_code == 403
            prop = await ok(p, "kc-app", "POST", "/staff/apprentice/proposals", {
                "action": "case.note", "target": cas,
                "body": {"text": "Same device as CIF00000002."}})  # fmt: skip
            url = f"/staff/apprentice/proposals/{prop['id']}"
            r1, r2 = await asyncio.gather(
                p.call("POST", f"{url}/approve", "kc-lead", OK, NONE),
                p.call("POST", f"{url}/{second}", "kc-lead", OK, NONE),
            )
            assert sorted([r1.status_code, r2.status_code]) == [200, 409]
            record = await ok(p, "kc-lead", "GET", f"/staff/cases/{cas}")
            notes = [h for h in record["history"] if h["kind"] == "note"]
            decided = (await ok(p, "kc-app", "GET", "/staff/apprentice/proposals"))[0]
            # carried out exactly when approved
            assert len(notes) == (1 if decided["status"] == "approved" else 0)

    asyncio.run(scenario())


# --- D12 ---------------------------------------------------------------------------------


def test_two_requests_at_once_open_one_identity_check(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, quick_lite(), funded=True) as p:
            assert p.onboarding is not None
            await funded_review_approved(p)
            await p.onboarding.advance(now_ms())
            url = "/me/onboardings/ONB00000001/verification"
            a, b = await asyncio.gather(p.call("POST", url), p.call("POST", url))
            assert a.json()["verification_url"] == b.json()["verification_url"]
            mine = (await p.call("GET", "/me/onboardings/ONB00000001")).json()
            assert mine["kyc_attempts"] == 1

    asyncio.run(scenario())
