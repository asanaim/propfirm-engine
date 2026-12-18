"""Requests per client address at the API's edge (D-15.116)."""

import asyncio
from typing import Any

import httpx

from propfirm.api.app import Deps, create_app
from propfirm.api.edge_limit import MINUTE_MS, EdgeLimit
from propfirm.settings.service import Settings
from tests.auth_rig import FakeCustomers, bearer, verifier
from tests.test_app_binding import CLIENTS
from tests.test_settings import BASE, T0, Engine, MemoryAcceptances, MemoryRecords


class FakePipe:
    def __init__(self, data: dict[str, int], fail: bool) -> None:
        self.data, self.fail = data, fail
        self.ops: list[tuple[str, str]] = []

    def incr(self, key: str) -> None:
        self.ops.append(("incr", key))

    def get(self, key: str) -> None:
        self.ops.append(("get", key))

    def pexpire(self, key: str, ms: int) -> None:
        self.ops.append(("expire", key))

    async def execute(self) -> list[Any]:
        if self.fail:
            raise ConnectionError("valkey down")
        out: list[Any] = []
        for op, key in self.ops:
            if op == "incr":
                self.data[key] = self.data.get(key, 0) + 1
                out.append(self.data[key])
            elif op == "get":
                out.append(self.data.get(key))
            else:
                out.append(True)
        return out


class FakeStore:
    def __init__(self, fail: bool = False) -> None:
        self.data: dict[str, int] = {}
        self.fail = fail

    def pipeline(self, transaction: bool = True) -> FakePipe:
        return FakePipe(self.data, self.fail)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def test_every_request_counts_and_the_limit_refuses_until_the_next_minute() -> None:
    edge = EdgeLimit(FakeStore(), "t", per_min=3, write_per_min=0)
    now = 10 * MINUTE_MS + 45_000
    verdicts = [run(edge.check("1.2.3.4", "GET", "/me", now)) for _ in range(4)]
    assert [v.allowed for v in verdicts] == [True, True, True, False]
    assert (verdicts[-1].kind, verdicts[-1].retry_after_s) == ("all", 15)
    assert run(edge.check("5.6.7.8", "GET", "/me", now)).allowed  # per address
    assert run(edge.check("1.2.3.4", "GET", "/me", now + 15_000)).allowed  # next minute


def test_changes_without_a_sign_in_have_their_own_smaller_limit() -> None:
    edge = EdgeLimit(FakeStore(), "t", per_min=100, write_per_min=2)
    ip, now = "1.2.3.4", 5 * MINUTE_MS
    for _ in range(2):
        assert run(edge.check(ip, "POST", "/subscribers", now)).allowed
        run(edge.wrote(ip, "POST", "/subscribers", False, now))
    refused = run(edge.check(ip, "POST", "/subscribers", now))
    assert (refused.allowed, refused.kind) == (False, "write")
    assert run(edge.check(ip, "GET", "/catalogue", now)).allowed  # reads go on
    # signed-in changes are not counted against it
    other = EdgeLimit(FakeStore(), "t", per_min=100, write_per_min=1)
    for _ in range(3):
        assert run(other.check(ip, "POST", "/orders", now)).allowed
        run(other.wrote(ip, "POST", "/orders", True, now))


def test_webhooks_and_health_are_not_counted() -> None:
    edge = EdgeLimit(FakeStore(), "t", per_min=1, write_per_min=1)
    for path in ("/webhooks/payments/nowpayments", "/health"):
        for _ in range(3):
            assert run(edge.check("1.2.3.4", "POST", path, 0)).allowed


def test_signed_in_staff_are_not_counted_but_unsigned_staff_requests_are() -> None:
    """Audit M1 (D-15.123): before, every /staff/ request was exempt, so an
    unsigned flood of the staff API, reachable from the public site, had no
    limit at all."""
    edge = EdgeLimit(FakeStore(), "t", per_min=1, write_per_min=2)
    office, now = "1.2.3.4", 0
    for _ in range(5):  # a whole office polling, signed in
        assert run(edge.check(office, "GET", "/staff/payouts", now)).allowed
        run(edge.wrote(office, "GET", "/staff/payouts", True, now))
    flood = "203.0.113.9"
    for _ in range(2):  # reads too: a staff request without a sign-in
        assert run(edge.check(flood, "GET", "/staff/payouts", now)).allowed
        run(edge.wrote(flood, "GET", "/staff/payouts", False, now))
    refused = run(edge.check(flood, "GET", "/staff/payouts", now))
    assert (refused.allowed, refused.kind) == (False, "write")


def test_valkey_down_lets_requests_through() -> None:
    edge = EdgeLimit(FakeStore(fail=True), "t", per_min=1, write_per_min=1)
    for _ in range(3):
        assert run(edge.check("1.2.3.4", "POST", "/subscribers", 0)).allowed
        run(edge.wrote("1.2.3.4", "POST", "/subscribers", False, 0))


def _client(edge: EdgeLimit) -> httpx.AsyncClient:
    settings = Settings(BASE, MemoryRecords(), Engine(), acceptances=MemoryAcceptances())
    deps = Deps(
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        Engine(),
        verifier(),
        FakeCustomers(),
        policy=settings,
        settings=settings,
        clock=lambda: T0,
        app_clients=CLIENTS,
        client_ip_header="X-Forwarded-For",
        edge=edge,
    )
    transport = httpx.ASGITransport(app=create_app(deps), raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://api")


def test_the_api_answers_429_with_retry_after_by_the_proxy_s_address() -> None:
    async def go() -> None:
        async with _client(EdgeLimit(FakeStore(), "t", per_min=2, write_per_min=1)) as c:
            one = {"X-Forwarded-For": "10.0.0.1, 203.0.113.9"}  # the proxy's own entry is last
            for _ in range(3):  # not counted
                assert (await c.get("/health", headers=one)).status_code != 429
            assert (await c.get("/catalogue", headers=one)).status_code != 429
            assert (await c.get("/catalogue", headers=one)).status_code != 429
            over = await c.get("/catalogue", headers=one)
            assert over.status_code == 429 and int(over.headers["Retry-After"]) >= 1
            assert over.json()["detail"]["code"] == "too_many_requests"
            other = {"X-Forwarded-For": "203.0.113.10"}
            assert (await c.get("/catalogue", headers=other)).status_code != 429
            for _ in range(5):  # inside the platform's network: no proxy header
                assert (await c.get("/catalogue")).status_code != 429

    asyncio.run(go())


def test_a_made_up_token_does_not_escape_the_write_limit() -> None:
    async def go() -> None:
        async with _client(EdgeLimit(FakeStore(), "t", per_min=100, write_per_min=1)) as c:
            fake = {"X-Forwarded-For": "203.0.113.9", "Authorization": "Bearer made-up"}
            first = await c.post("/me", headers=fake, json={})
            assert first.status_code == 401  # the token failed: counted as unsigned
            assert (await c.post("/me", headers=fake, json={})).status_code == 429
            # a real trader's changes are not limited by it
            real = {"X-Forwarded-For": "203.0.113.20", **bearer("u1", ("trader",), azp="portal")}
            for _ in range(3):
                assert (await c.post("/me", headers=real, json={})).status_code != 429

    asyncio.run(go())


def test_an_unsigned_flood_of_the_staff_api_is_refused() -> None:
    async def go() -> None:
        async with _client(EdgeLimit(FakeStore(), "t", per_min=100, write_per_min=2)) as c:
            outside = {"X-Forwarded-For": "203.0.113.9"}
            codes = [(await c.get("/staff/payouts", headers=outside)).status_code for _ in range(3)]
            assert codes[:2] == [401, 401] and codes[2] == 429

    asyncio.run(go())
