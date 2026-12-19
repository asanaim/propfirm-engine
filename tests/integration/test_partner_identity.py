"""A partner's own identity check for commission cash out (D-15.148), against
PostgreSQL, Valkey and the sandbox identity provider, through the API: a
partner with no funded account verifies and cashes out; a declined check,
a check of someone else and the attempt limit do not count; an alert is
raised for a check that is not the customer on record."""

import asyncio
from dataclasses import replace

import asyncpg
import pytest

from tests.integration.test_customers import ADULT, Platform, platform
from tests.integration.test_partner_commission import earn, quick
from tests.integration.test_payouts import USDT

pytestmark = pytest.mark.integration

CASHOUT = "/me/commission/cashouts"


async def start(p: Platform, user: str = "ref") -> str:
    started = await p.call("POST", "/me/identity/verification", user)
    assert started.status_code == 200, started.text
    body = started.json()
    assert body["status"] == "pending"
    url: str = body["verification_url"]
    assert url.startswith("/dev/kyc/sandbox-partner-CIF")
    return url


async def finish(p: Platform, url: str, user: str = "ref", **result: str) -> None:
    done = await p.call("POST", url, user, {"result": "approved", **result})
    assert done.status_code == 200, done.text
    assert done.json()["still_waiting"] == []  # no onboarding waits on it


async def state(p: Platform, user: str = "ref") -> dict[str, object]:
    got = await p.call("GET", "/me/identity", user)
    assert got.status_code == 200, got.text
    return dict(got.json())


async def alerts(database_url: str, p: Platform, user: str) -> list[str]:
    cif = await p.store.cif_by_subject(user)
    assert cif is not None
    conn = await asyncpg.connect(database_url)
    try:
        rows = await conn.fetch(
            f"SELECT source FROM {p.config.customer_schema}.alerts WHERE cif = $1 ORDER BY ts",
            cif.cif,
        )
    finally:
        await conn.close()
    return [r["source"] for r in rows]


def test_a_partner_without_a_funded_account_verifies_and_cashes_out(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(
            database_url, valkey_url, pg_schema, quick(cashout=True), funded=True
        ) as p:
            await p.call("POST", "/me", "ref", ADULT)
            await earn(p, database_url, "ref", "new", 10_450)  # $110.00 in all
            await p.call("POST", "/me/wallet", "ref", {"address": USDT})
            assert (await state(p))["status"] == "none"
            refused = await p.call("POST", CASHOUT, "ref", {"amount_cents": 6_000})
            assert refused.json()["detail"]["code"] == "identity_required"

            url = await start(p)
            assert await start(p) == url  # one session at a time: the same link
            assert (await state(p))["status"] == "pending"
            await finish(p, url)
            mine = await state(p)
            assert (mine["status"], mine["attempts_left"], mine["reasons"]) == ("verified", 2, [])
            again = await p.call("POST", "/me/identity/verification", "ref")
            assert again.json()["status"] == "verified"  # nothing more to do

            made = await p.call("POST", CASHOUT, "ref", {"amount_cents": 6_000})
            assert made.status_code == 201, made.text
            assert await alerts(database_url, p, "ref") == []

    asyncio.run(scenario())


def test_only_a_check_of_the_customer_on_record_counts(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(
            database_url, valkey_url, pg_schema, quick(cashout=True), funded=True
        ) as p:
            await p.call("POST", "/me", "ref", ADULT)
            await earn(p, database_url, "ref", "new", 10_450)
            await p.call("POST", "/me/wallet", "ref", {"address": USDT})

            await finish(p, await start(p), result="declined")
            assert (await state(p))["status"] == "declined"
            # someone else's document: approved by the provider, but it does
            # not count, and staff are alerted
            await finish(p, await start(p), full_name="Other Person", date_of_birth="1985-01-02")
            mine = await state(p)
            assert mine["status"] == "not_matching"
            assert mine["reasons"] == ["full_name", "date_of_birth"]
            assert mine["attempts_left"] == 1
            refused = await p.call("POST", CASHOUT, "ref", {"amount_cents": 6_000})
            assert refused.json()["detail"]["code"] == "identity_required"
            assert await alerts(database_url, p, "ref") == ["partner_identity_mismatch"]

            await finish(p, await start(p), result="declined")
            assert (await state(p))["status"] == "attempts_used"
            used = await p.call("POST", "/me/identity/verification", "ref")
            assert (used.status_code, used.json()["detail"]["code"]) == (409, "attempts")

    asyncio.run(scenario())


def test_the_same_person_as_another_customer_is_alerted(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, quick(), funded=True) as p:
            await p.call("POST", "/me", "ref", ADULT)
            await p.call("POST", "/me", "twin", ADULT)
            await finish(p, await start(p, "twin"), "twin")
            await finish(p, await start(p))
            assert (await state(p))["status"] == "verified"
            assert await alerts(database_url, p, "ref") == ["duplicate_identity"]

    asyncio.run(scenario())


def test_without_an_identity_provider_no_check_opens(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, quick()) as p:
            await p.call("POST", "/me", "ref", ADULT)
            got = await p.call("POST", "/me/identity/verification", "ref")
            assert (got.status_code, got.json()["detail"]["code"]) == (503, "unavailable")
            assert (await state(p))["status"] == "none"

    asyncio.run(scenario())


def test_the_partner_program_must_be_open(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        policy = quick()
        closed = replace(policy, referrals=replace(policy.referrals, on=False))
        async with platform(database_url, valkey_url, pg_schema, closed, funded=True) as p:
            await p.call("POST", "/me", "ref", ADULT)
            got = await p.call("POST", "/me/identity/verification", "ref")
            assert (got.status_code, got.json()["detail"]["code"]) == (403, "partner_off")

    asyncio.run(scenario())
