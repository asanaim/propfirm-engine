"""The platform API: customers, checkout, trading and admin settings.

Views: traders by Keycloak realm role (`trader`); employees by permission,
from the staff directory (`propfirm.staff`: tier, roles, grants), or, for a
login with no directory record, from the Keycloak role (`staff` = T2 with
every role, `admin` = T4). Below, "employee" is T1 to T3 and "admin" T4+:
- public: /health; /catalogue (products, sizes, prices, split, discounts,
  and every stage's profit target, daily loss limit, drawdown limit,
  trading days and consistency rule); /access (the minimum age);
- signed in, any role: /quotes (Twelve Data licence: display to logged-in
  users only);
- trader: their own CIF, orders, accounts (an account shows its own
  target and limits, and a funded account its payable profit and payout
  eligibility), progressions and funded onboardings; buying; their
  identity check, contract and signature; their payout wallet and payout
  requests (both need a login with MFA, by policy); trading their own
  accounts, trailing orders included (no new orders while a payout of the
  account is pending, by policy; a trailing stop on an open position is
  not a new order).
  Someone else's account answers 404, so ids cannot be probed;
- employee (role `staff`): reads every account, its history and inputs;
  reviews passed stages that lead to funding, and identity checks whose
  result differs from the customer record (approve or deny, never their
  own); integrity, fraud and compliance cases: raises alerts, takes, notes,
  decides; a decision with actions needs a second employee (never on their
  own customer record), and a void or profit removal is proposed by a T2+
  and authorised by an admin; payouts: a T2+ passes, then an admin
  authorises (never their own), or a T2+ denies; trades none; no settings;
  every approval needs a recent second factor (step-up); the staff
  directory: /staff/me, members and grants under four eyes;
  restricted news events (M13): publishes a month of the calendar files,
  adds a manual window with a reason, marks a no-fixed-time event
  (Bank of Japan) published; the risk desk's action log;
- admin: what an employee reads, and the admin-only settings: the
  country-gating switch and list (view and change); changing each stage's
  profit target, daily loss limit and drawdown limit; the change history;
  cancelling a restricted event before its window starts (it lifts a
  restriction, so not an employee's).
A signed-in request outside its role's view answers 403.
- the KYC provider (Didit): POST /webhooks/didit, checked by its signature;
  it only prompts a fresh read of the outcome from the provider.

Trading: every change is an input submitted to the engine, and the response
carries the events the engine recorded for it. An engine rejection is
HTTP 200 with status "rejected"; 422 is for requests the API itself
refuses; 202 means not journaled yet (fetch /inputs/{entry_id} later).

Prices and levels are integer points, volumes integer hundredths of a lot,
money integer cents, times integer UTC milliseconds; floats are refused.

Layout (build plan step 7.7, D-15.64): this module makes the application;
the routes live in `propfirm.api.routes`, one module per area (public site,
trader, checkout, onboarding, trading, payouts, finance, risk, cases,
records, partners, marketing, support, news, website, settings, staff);
what they share is in `deps` (the services, `Deps`), `bodies` (request
bodies), `views` (answers and refusals) and `common` (who is asking, what
they may do, shared helpers). `GET /v1/openapi.json` publishes the public
and trader part of the description (`propfirm.api.routes.published`).
"""

import json
import logging
import time
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from propfirm.api.bodies import (
    Currency,
    DenialGround,
)
from propfirm.api.body_limit import BodyLimit
from propfirm.api.deps import (
    Deps,
    header_country,
)
from propfirm.api.routes import (
    cases,
    checkout,
    finance,
    incidents,
    marketing,
    news,
    onboarding,
    partners,
    payouts,
    public,
    public_lists,
    published,
    records,
    risk,
    settings,
    staff,
    support,
    trader,
    trader_api,
    trading,
    website,
)
from propfirm.audit.chain import AuditEvent
from propfirm.audit.http import UNMATCHED, audited, clean, client_ip
from propfirm.audit.http import target as audit_target
from propfirm.audit.refusals import SUMMARY
from propfirm.service.metrics import API_METRICS
from propfirm.staff.masking import mask_pii

__all__ = ["Currency", "DenialGround", "Deps", "create_app", "header_country"]

# the route modules (D-15.64), in the order their routes were added when
# they were one file, so a request reaches the same route as before; the
# published description comes last, to see every route
ROUTES = (
    public,
    trader,
    payouts,
    risk,
    finance,
    partners,
    public_lists,
    onboarding,
    checkout,
    trading,
    cases,
    records,
    settings,
    website,
    marketing,
    support,
    news,
    staff,
    trader_api,  # D-15.65, added after the split
    incidents,  # outline M30, D-15.102
    published,
)


def create_app(
    deps: Deps | None = None,
    lifespan: Callable[[FastAPI], AbstractAsyncContextManager[None]] | None = None,
) -> FastAPI:
    """`deps` directly (tests), or set on `app.state.deps` by `lifespan`."""
    # no description or documentation pages at the root: the published
    # description is GET /v1/openapi.json, without staff routes (D-15.64)
    app = FastAPI(
        title="pipridge platform API",
        version="0.2.0",
        lifespan=lifespan,
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
    )
    app.state.deps = deps

    @app.middleware("http")
    async def limited(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Requests per client address (`propfirm.api.edge_limit`, D-15.116)."""
        deps: Deps | None = request.app.state.deps
        if deps is None or deps.edge is None:
            return await call_next(request)
        if deps.client_ip_header and deps.client_ip_header not in request.headers:
            # behind the proxy, a request without its header did not come
            # through it: a service on the platform's own network (the demo
            # seed, the load test), which the limit does not count
            return await call_next(request)
        ip = client_ip(
            request.headers.get(deps.client_ip_header) if deps.client_ip_header else None,
            request.client.host if request.client else None,
        )
        path = request.url.path
        verdict = await deps.edge.check(ip, request.method, path, deps.clock())
        if not verdict.allowed:
            return JSONResponse(
                {
                    "detail": {
                        "code": "too_many_requests",
                        "message": "too many requests; try again shortly",
                    }
                },
                status_code=429,
                headers={"Retry-After": str(verdict.retry_after_s)},
            )
        response = await call_next(request)
        signed_in = getattr(request.state, "subject", None) is not None
        await deps.edge.wrote(ip, request.method, path, signed_in, deps.clock())
        return response

    @app.middleware("http")
    async def masked_for_apprentices(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """An apprentice's read (`_viewer`): personal data masked."""
        response = await call_next(request)
        if not getattr(request.state, "mask_pii", False):
            return response
        body = b"".join([chunk async for chunk in response.body_iterator])  # type: ignore[attr-defined]
        if not response.headers.get("content-type", "").startswith("application/json"):
            return Response(b"", status_code=500)  # never pass an unmasked body on
        return JSONResponse(mask_pii(json.loads(body)), status_code=response.status_code)

    @app.middleware("http")
    async def audit_trail(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Every audited request (`propfirm.audit.http`) is appended to the
        hash-chained audit trail after it is answered; the answer carries
        the record's request id. A failed write is logged, never turned
        into a failed request (the action has happened by then)."""
        deps: Deps | None = request.app.state.deps
        if deps is None or deps.audit is None:
            return await call_next(request)
        request_id = deps.new_id()
        response = await call_next(request)
        response.headers["X-Request-Id"] = request_id
        route = getattr(request.scope.get("route"), "path", UNMATCHED)
        if not audited(request.method, route, response.status_code):
            return response
        try:
            now = deps.clock()
            for summary in deps.refusals.due(now):
                await deps.audit.append(
                    AuditEvent(
                        now,
                        "anonymous",
                        SUMMARY,
                        summary.target,
                        summary.status,
                        summary.ip,
                        deps.new_id(),
                    )
                )
            subject = getattr(request.state, "subject", None)
            action = f"{clean(request.method, 7)} {clean(route, 200)}"
            ip = client_ip(
                request.headers.get(deps.client_ip_header) if deps.client_ip_header else None,
                request.client.host if request.client else None,
            )
            status = response.status_code
            if (
                subject is None
                and status in (401, 403)
                and not deps.refusals.record_in_full(ip, action, status, now)
            ):
                return response  # counted for the minute's summary (D-15.136)
            event = AuditEvent(
                now,
                clean(subject or "anonymous", 200),
                action,
                audit_target(request.path_params),
                status,
                ip,
                request_id,
            )
            await deps.audit.append(event)
        except Exception:  # logged; the response stands
            logging.getLogger(__name__).exception(
                "audit record not written for %s %s", request.method, route
            )
        return response

    @app.middleware("http")
    async def measured(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Counted and timed by route template (`propfirm.service.metrics`):
        never the path itself, which carries ids."""
        began = time.perf_counter()
        response = await call_next(request)
        route = getattr(request.scope.get("route"), "path", UNMATCHED)
        API_METRICS.request(
            request.method, route, response.status_code, time.perf_counter() - began
        )
        return response

    for module in ROUTES:
        module.register(app)
    # outermost: a body over its cap is refused before anything reads it
    app.add_middleware(BodyLimit)
    return app
