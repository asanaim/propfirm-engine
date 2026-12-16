"""Every route, asked without a token and with a trader's token (D-15.104,
before the independent penetration test, data room item 9).

- Back-office routes (/staff, /admin): no token 401; a trader never gets an
  answer (2xx) or an error from inside (5xx): 403, or 422/404 when the
  request is malformed before the permission is read.
- A trader's own routes (/me, /accounts, /orders, /inputs and the rest of
  PRIVATE): no token 401.
- Every other route is public by decision and listed in PUBLIC: a new
  route outside these lists fails here until it is placed in one.
"""

import asyncio
import re

import httpx
from fastapi import FastAPI
from fastapi.routing import APIRoute

from propfirm.api.app import Deps, create_app
from propfirm.settings.service import Settings
from tests.auth_rig import FakeCustomers, bearer, verifier
from tests.test_app_binding import CLIENTS
from tests.test_settings import BASE, T0, Engine, MemoryAcceptances, MemoryRecords

OFFICE = ("staff", "admin")
PRIVATE = ("me", "accounts", "orders", "inputs", "quotes", "news", "market", "bars", "dev")
# public by decision: the site, its tools and lists, the published API's
# description, the provider callbacks (each checks its own signature), and
# the read-only trader API (/v1, its own personal tokens, D-15.65)
PUBLIC = frozenset(
    {
        "health",
        "tools",
        "catalogue",
        "access",
        "site",
        "seo",
        "sitemap.xml",
        "robots.txt",
        "policies",
        "payout-networks",
        "leaderboard",
        "verify",
        "webhooks",
        "trial",
        "payment-methods",
        "calendar",
        "trading",
        "subscribe",
        "subscribers",
        "testimonials",
        "v1",
    }
)


def _app() -> FastAPI:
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
    )
    return create_app(deps)


def _sweep() -> list[tuple[str, str, str, int, int]]:
    app = _app()

    async def go() -> list[tuple[str, str, str, int, int]]:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        out: list[tuple[str, str, str, int, int]] = []
        trader = bearer("u1", ("trader",), azp="portal")
        async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
            for route in app.routes:
                if not isinstance(route, APIRoute):
                    continue
                top = route.path.split("/")[1]
                path = re.sub(r"\{[^}]+\}", "X1", route.path)
                for method in sorted((route.methods or set()) - {"HEAD"}):
                    anonymous = await client.request(method, path)
                    as_trader = await client.request(method, path, headers=trader)
                    out.append(
                        (top, method, route.path, anonymous.status_code, as_trader.status_code)
                    )
        return out

    return asyncio.run(go())


SWEEP = _sweep()


def test_every_route_is_placed_as_office_private_or_public() -> None:
    unplaced = {top for top, *_ in SWEEP} - set(OFFICE) - set(PRIVATE) - PUBLIC
    assert not unplaced, f"place these in OFFICE, PRIVATE or PUBLIC: {sorted(unplaced)}"


def test_the_office_answers_no_one_without_a_permission() -> None:
    office = [r for r in SWEEP if r[0] in OFFICE]
    assert len(office) > 150
    for _top, method, path, anonymous, as_trader in office:
        assert anonymous == 401, (method, path, anonymous)
        assert as_trader in (403, 404, 422), (method, path, as_trader)


def test_a_traders_routes_need_a_token() -> None:
    private = [r for r in SWEEP if r[0] in PRIVATE]
    assert len(private) > 70
    for _top, method, path, anonymous, _ in private:
        assert anonymous == 401, (method, path, anonymous)
