"""The demo seed against real stores and a stand-in Keycloak and API
(propfirm.demo.seed): the staff directory it builds, run twice; the
Keycloak import; traders registered and paid once; the demo case."""

import asyncio
import json
import uuid
from collections.abc import Iterator
from typing import Any

import asyncpg
import httpx
import pytest

from propfirm.demo import seed as demo
from propfirm.service.config import ServiceConfig
from propfirm.staff.model import ROLES

pytestmark = pytest.mark.integration


@pytest.fixture
def config(database_url: str, valkey_url: str) -> Iterator[ServiceConfig]:
    prefix = f"t_{uuid.uuid4().hex[:12]}"
    yield ServiceConfig.from_env({
        "DATABASE_URL": database_url, "VALKEY_URL": valkey_url, "PROPFIRM_SANDBOX": "1",
        "PROPFIRM_SCHEMA": prefix, "PROPFIRM_SETTINGS_SCHEMA": f"{prefix}_s",
        "PROPFIRM_STAFF_SCHEMA": f"{prefix}_st", "PROPFIRM_CUSTOMER_SCHEMA": f"{prefix}_c",
        "PROPFIRM_READ_SCHEMA": f"{prefix}_r", "PROPFIRM_AUDIT_SCHEMA": f"{prefix}_au",
    })  # fmt: skip

    async def drop() -> None:
        conn = await asyncpg.connect(database_url)
        try:
            for row in await conn.fetch(
                "SELECT nspname FROM pg_namespace WHERE nspname LIKE $1", f"{prefix}%"
            ):
                await conn.execute(f"DROP SCHEMA IF EXISTS {row['nspname']} CASCADE")
        finally:
            await conn.close()

    asyncio.run(drop())


def test_the_staff_directory_is_built_once_screened_and_staffed(
    config: ServiceConfig, database_url: str
) -> None:
    async def scenario() -> tuple[dict[str, str], dict[str, str], list[Any], list[Any]]:
        pool = await asyncpg.create_pool(database_url, min_size=1, max_size=2)
        try:
            first = await demo.directory(config, pool, 1_796_000_000_000)
            again = await demo.directory(config, pool, 1_796_000_100_000)  # a rerun
            s = config.staff_schema
            screened = await pool.fetch(
                f"SELECT DISTINCT sid FROM {s}.screening_decisions WHERE decision = 'approved'"
            )
            pending = await pool.fetch(f"SELECT grt FROM {s}.grants WHERE status = 'requested'")
            return first, again, screened, pending
        finally:
            await pool.close()

    first, again, screened, pending = asyncio.run(scenario())
    assert first == again  # the same people, not added twice
    assert len(first) == 2 + 4 * len(ROLES)  # two admins; four levels per section
    assert {e for e in first if e.endswith("-apprentice@example.com")} == {
        f"{r}-apprentice@example.com" for r in ROLES}  # fmt: skip
    assert first["admin-a@example.com"].startswith("STF")
    assert first["kyc-apprentice@example.com"].startswith("APP")
    assert len(screened) >= len(first)  # nobody works unscreened
    assert len(pending) == 1  # the KYC associate's request waits for an owner


def answer(routes: dict[tuple[str, str], Any], seen: list[httpx.Request]) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        key = (request.method, request.url.path)
        found = routes.get(key)
        if found is None:
            return httpx.Response(404, json={"detail": "not found"})
        status, body = found(request) if callable(found) else found
        return httpx.Response(status, json=body)

    return httpx.MockTransport(handle)


def test_keycloak_logins_are_imported_by_their_fixed_ids() -> None:
    seen: list[httpx.Request] = []
    routes = {
        ("POST", "/realms/master/protocol/openid-connect/token"): (200, {"access_token": "adm"}),
        ("POST", "/admin/realms/propfirm/partialImport"): (200, {"added": 3, "overwritten": 38}),
    }

    async def go() -> int:
        async with httpx.AsyncClient(transport=answer(routes, seen)) as http:
            return await demo.keycloak_users(http, "http://kc", "secret")

    assert asyncio.run(go()) == 41
    body = json.loads(seen[1].content)
    assert body["ifResourceExists"] == "OVERWRITE"  # only these logins are replaced
    assert [u["id"] for u in body["users"]] == [demo.demo_id(u.email) for u in demo.logins()]
    assert seen[1].headers["authorization"] == "Bearer adm"


def fake_platform(state: dict[str, Any]) -> dict[tuple[str, str], Any]:
    """The API and Keycloak as the seed meets them; `state` records calls."""

    def me(request: httpx.Request) -> tuple[int, Any]:
        user = request.headers["authorization"].split()[-1]
        state.setdefault("registered", set()).add(user)
        return 201, {}

    def who(request: httpx.Request) -> tuple[int, Any]:
        user = request.headers["authorization"].split()[-1]
        paid = user in state.get("paid", set())
        return 200, {"cif": f"CIF-{user}", "accounts": [{"acc": "ACC1"}] if paid else []}

    def pay(request: httpx.Request) -> tuple[int, Any]:
        state.setdefault("paid", set()).add(request.headers["authorization"].split()[-1])
        return 200, {"acc": "ACC1"}

    def token(request: httpx.Request) -> tuple[int, Any]:
        form = dict(x.split("=", 1) for x in request.content.decode().split("&"))
        state.setdefault("tokens", []).append((form["username"], "totp" in form))
        return 200, {"access_token": form["username"].replace("%40", "@")}

    def case(request: httpx.Request) -> tuple[int, Any]:
        state["case"] = json.loads(request.content)
        return 201, {"cas": "CAS00000001"}

    return {
        ("POST", "/realms/propfirm/protocol/openid-connect/token"): token,
        ("POST", "/me"): me,
        ("GET", "/me"): who,
        ("GET", "/catalogue"): (200, [{"id": "lite", "sizes": [{"size_cents": 1_000_000}]},
                                      {"id": "classic", "sizes": [{"size_cents": 2_500_000}]}]),
        ("POST", "/orders"): (201, {"ord": "ORD00000001"}),
        ("POST", "/dev/payments/ORD00000001/complete"): pay,
        ("GET", "/staff/cases"): lambda r: (200, state.get("cases", [])),
        ("POST", "/staff/cases"): case,
        ("POST", "/staff/cases/CAS00000001/assign"): (200, {}),
        ("POST", "/staff/apprentice/proposals"): (201, {}),
    }  # fmt: skip


def test_traders_are_registered_and_paid_once_and_the_case_opened_once() -> None:
    state: dict[str, Any] = {}
    seen: list[httpx.Request] = []

    async def go() -> tuple[dict[str, str], dict[str, str]]:
        async with httpx.AsyncClient(transport=answer(fake_platform(state), seen)) as http:
            api = demo.Api(http, "http://api/", "http://kc/")
            first = await demo.traders(api)
            again = await demo.traders(api)  # a rerun buys nothing more
            await demo.casework(api, first["trader-a@example.com"])
            state["cases"] = [{"cas": "CAS00000001"}]
            await demo.casework(api, first["trader-a@example.com"])  # already there
            return first, again

    first, again = asyncio.run(go())
    assert first == again and len(first) == 5
    assert first["trader-a@example.com"] == "CIF-trader-a@example.com"
    orders = [r for r in seen if r.url.path == "/orders"]
    assert len(orders) == 5  # one each, the first run only
    assert {json.loads(o.content)["product_id"] for o in orders} == {"lite", "classic"}
    assert state["case"]["severity"] == "high" and state["case"]["cif"].startswith("CIF-")
    staff_tokens = [(u, otp) for u, otp in state["tokens"] if not u.startswith("trader")]
    assert staff_tokens and all(otp for _, otp in staff_tokens)  # staff sign in with a code


def test_a_refusal_stops_the_seed_with_what_failed() -> None:
    state: dict[str, Any] = {}
    routes = fake_platform(state) | {("POST", "/orders"): (409, {"detail": "sold out"})}

    async def go() -> None:
        async with httpx.AsyncClient(transport=answer(routes, [])) as http:
            await demo.traders(demo.Api(http, "http://api", "http://kc"))

    with pytest.raises(RuntimeError, match=r"trader-a@example\.com: order 409"):
        asyncio.run(go())
