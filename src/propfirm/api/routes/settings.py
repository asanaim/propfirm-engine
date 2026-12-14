"""Admin settings: access, limits, payment methods, sign in, proposals, system."""

import os
from dataclasses import asdict
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Path, Query
from fastapi.responses import JSONResponse

from propfirm.api import common  # _engine_conditions through the module: tests replace it
from propfirm.api.auth import Principal
from propfirm.api.bodies import (
    PRODUCT_PATTERN,
    CountryGatingBody,
    DecisionBody,
    ErasureBody,
    ErasureDecisionBody,
    MethodBody,
    PriceFeedsBody,
    SecretBody,
    SignInBody,
    StageLimitsBody,
    StandInBody,
)
from propfirm.api.common import (
    D,
    Employee,
    Me,
    SettingsChanger,
    SettingsReader,
    Viewer,
    _access,
    _engine_version,
    _need,
    _policy,
    _settings,
    _sign_in,
    _staff_access,
    _staff_policy,
    expiry_ms,
    propose_setting,
)
from propfirm.api.deps import Deps
from propfirm.api.views import (
    _settings_refused,
    change_view,
    proposal_view,
)
from propfirm.customers.erasure import ErasureRefused, Erasures
from propfirm.market.router import PROVIDERS
from propfirm.policy import (
    LOCKED_SWITCHES,
    PolicyError,
    parse_countries,
    switch_value,
)
from propfirm.rules.clock import NEW_YORK_17
from propfirm.settings.authority import Refused, check_appointment
from propfirm.settings.methods import (
    ADAPTERS,
    METHOD_ID,
    SECRET_NAME,
    SecretsUnavailable,
    method_from_json,
    method_json,
)
from propfirm.settings.notices import utc_text
from propfirm.settings.overlay import (
    CountryGating,
    StandIn,
    stage_limits,
)
from propfirm.settings.price_feeds import PriceFeeds
from propfirm.settings.service import SettingsError
from propfirm.settings.sign_in import METHODS as SIGN_IN_METHODS
from propfirm.settings.sign_in import SignIn
from propfirm.staff.model import Tier


async def close_proposal(deps: Deps, pid: int, outcome: str) -> None:
    if deps.desk is not None:
        await deps.desk.close(f"setting-proposal:{pid}", outcome, deps.clock())


async def _erasures(deps: Deps, me: Principal) -> Erasures:
    """Erasure is the owners' alone (rule AC27): one proposes, the other
    decides. The owners' stand-in never acts here."""
    if deps.erasures is None:
        raise HTTPException(status_code=503, detail="erasure is not configured")
    if (await _access(deps, me)).tier != Tier.OWNER:
        raise HTTPException(
            status_code=403,
            detail={"code": "owners_only", "message": "only the owners erase personal data"},
        )
    return deps.erasures


def _erasure_refused(exc: ErasureRefused) -> HTTPException:
    status = {"unknown": 404, "not_maker": 403}.get(exc.code, 409)
    return HTTPException(status_code=status, detail={"code": exc.code, "message": str(exc)})


def register(app: FastAPI) -> None:
    """Add these routes to `app` (`propfirm.api.app.create_app`)."""

    @app.get("/admin/general")
    async def admin_general(deps: D, me: SettingsReader) -> list[dict[str, Any]]:
        """The firm-wide basics (rule AC05, General), read only: each with
        what it means and why it is fixed in the deployment rather than a
        console setting."""
        policy = await _policy(deps)
        now = deps.clock()
        reset = NEW_YORK_17.next_boundary(now)
        return [
            {
                "name": "Base currency",
                "value": "US dollar (USD)",
                "explains": "Prices, balances, fees and payouts are kept in US cents.",
                "why_fixed": "Every amount in the records is in US cents; another currency "
                "would need a conversion of every record, not a switch.",
            },
            {
                "name": "Trading day",
                "value": "17:00 to 17:00 New York time (America/New_York)",
                "explains": "Daily loss limits and trading days are counted from this "
                f"reset; the next is at {utc_text(reset)}.",
                "why_fixed": "The forex market's day close. Moving it would move every "
                "running account's daily limit in the middle of a day.",
            },
            {
                "name": "Time in records",
                "value": "UTC, to the millisecond",
                "explains": "Every record carries its time in UTC; screens may show local time.",
                "why_fixed": "Records must replay the same way on any machine.",
            },
            {
                "name": "Trading configuration version",
                "value": (await common._engine_conditions(deps)).get(
                    "config_version", policy.trading.config_version
                ),
                "explains": "The version of the instrument and trading settings in force.",
                "why_fixed": "Set by the policy file; product changes go through Setting "
                "proposals.",
            },
            {
                "name": "Engine version",
                "value": _engine_version(),
                "explains": "The version of the engine serving this console.",
                "why_fixed": "Changes with each release.",
            },
        ]

    @app.get("/admin/security")
    async def admin_security(deps: D, me: SettingsReader) -> list[dict[str, Any]]:
        """The security switches (rule AC16), each with what it does; all are
        locked in the policy file and cannot be changed from the console."""
        policy = await _policy(deps)
        return [
            {
                "name": s.name,
                "value": switch_value(policy, s.name),
                "locked": True,
                "explains": s.explains,
            }
            for s in LOCKED_SWITCHES
        ]

    @app.get("/admin/access")
    async def admin_access(deps: D, me: SettingsReader) -> dict[str, Any]:
        """The country-gating switch and list in force, and the minimum age."""
        gate = (await _policy(deps)).access
        return {
            "country_gating": gate.country_gating,
            "blocked_countries": sorted(gate.blocked_countries),
            "min_age": gate.min_age,
        }

    @app.get("/admin/settings/proposals")
    async def setting_proposals(
        deps: D, me: SettingsReader, open_only: Annotated[bool, Query(alias="open")] = True
    ) -> list[dict[str, Any]]:
        """Setting changes proposed for a second administrator, open ones only by default, with
        when each expires.
        """
        now, expiry = deps.clock(), await expiry_ms(deps)
        return [proposal_view(p, now, expiry) for p in await _settings(deps).proposals(open_only)]

    @app.post("/admin/settings/proposals/{pid}/approve")
    async def approve_setting(
        deps: D, me: Me, pid: Annotated[int, Path(ge=1)], body: DecisionBody
    ) -> JSONResponse:
        """The second person, never the maker (rule AC00): an admin or owner
        for country gating; the other owner, or the owners' stand-in, for a
        product change; the other owner for a stand-in appointment. The
        change takes effect: 200 when in force, 202 while the engine has
        not answered."""
        access = await _need(deps, me, "settings.change")
        try:
            status, rule_set = await _settings(deps).approve(
                pid, me.subject, body.reason, deps.clock(), await expiry_ms(deps), tier=access.tier
            )
        except SettingsError as exc:
            raise _settings_refused(exc) from exc
        await close_proposal(deps, pid, "approved")
        applied = status.applied_at is not None
        out = {"change": change_view(status), "status": "applied" if applied else "pending"}
        if rule_set is not None:
            out["rsv_id"] = rule_set.rsv_id
        return JSONResponse(out, status_code=200 if applied else 202)

    @app.post("/admin/settings/proposals/{pid}/reject")
    async def reject_setting(
        deps: D, me: SettingsChanger, pid: Annotated[int, Path(ge=1)], body: DecisionBody
    ) -> dict[str, Any]:
        """Reject a proposed setting change, with a reason; the setting stays as it is."""
        tier = (await _access(deps, me)).tier
        try:
            found = await _settings(deps).reject(
                pid, me.subject, body.reason, deps.clock(), tier=tier
            )
        except SettingsError as exc:
            raise _settings_refused(exc) from exc
        await close_proposal(deps, pid, "rejected")
        return proposal_view(found, deps.clock(), await expiry_ms(deps))

    @app.post("/admin/settings/proposals/{pid}/withdraw")
    async def withdraw_setting(
        deps: D, me: SettingsChanger, pid: Annotated[int, Path(ge=1)], body: DecisionBody
    ) -> dict[str, Any]:
        """Withdraw my own proposed setting change, with a reason."""
        try:
            found = await _settings(deps).withdraw(pid, me.subject, body.reason, deps.clock())
        except SettingsError as exc:
            raise _settings_refused(exc) from exc
        await close_proposal(deps, pid, "withdrawn")
        return proposal_view(found, deps.clock(), await expiry_ms(deps))

    @app.put("/admin/access/country-gating")
    async def set_country_gating(
        deps: D, me: SettingsChanger, body: CountryGatingBody
    ) -> dict[str, Any]:
        """Switch country gating and set the countries refused. Proposed for a second administrator
        where settings need one; applied at once otherwise.
        """
        settings = _settings(deps)
        try:
            countries = parse_countries(body.blocked_countries, "blocked_countries")
        except PolicyError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        setting = CountryGating(body.country_gating, countries)
        if (await _staff_policy(deps)).settings_need_second_admin:
            return await propose_setting(deps, me, setting, body.reason)
        status = await settings.set_country_gating(
            me.subject, me.email, setting, body.reason, deps.clock()
        )
        return change_view(status)

    @app.put("/admin/products/{product_id}/stages/{stage}/limits")
    async def set_stage_limits(
        deps: D,
        me: SettingsChanger,
        product_id: Annotated[str, Path(pattern=PRODUCT_PATTERN)],
        stage: Literal["s1", "s2", "funded"],
        body: StageLimitsBody,
    ) -> JSONResponse:
        """New limits for one stage: a new rule-set version for new accounts.
        200 when the engine has it (in force), 202 while it waits."""
        settings = _settings(deps)
        try:
            setting = stage_limits(
                product_id,
                stage,
                body.profit_target_percent,
                body.daily_loss_percent,
                body.max_loss_percent,
                body.max_loss_kind,
                body.floor_restarts_after_payout,
                body.floor_locks_at_start,
            )
            if (await _staff_policy(deps)).settings_need_second_admin:
                return JSONResponse(
                    await propose_setting(deps, me, setting, body.reason), status_code=202
                )
            if (await _access(deps, me)).tier != Tier.OWNER:
                raise SettingsError("owners_only", "an owner changes a product (rule AC01)")
            status, rule_set = await settings.set_stage_limits(
                me.subject, me.email, setting, body.reason, deps.clock()
            )
        except PolicyError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except SettingsError as exc:
            raise _settings_refused(exc) from exc
        applied = status.applied_at is not None
        return JSONResponse(
            {
                "change": change_view(status),
                "rsv_id": rule_set.rsv_id,
                "status": "applied" if applied else "pending",
            },
            status_code=200 if applied else 202,
        )

    @app.get("/admin/payment-methods")
    async def admin_payment_methods(deps: D, me: SettingsReader) -> dict[str, Any]:
        """Every method, and which secrets each has set (never their values)."""
        settings = _settings(deps)
        secrets = await settings.secrets()
        return {
            "adapters": list(ADAPTERS),
            "methods": [
                {
                    **method_json(m),
                    "secrets": sorted(name for (mid, name) in secrets if mid == m.method_id),
                }
                for m in sorted((await settings.methods()).values(), key=lambda m: m.method_id)
            ],
        }

    @app.put("/admin/payment-methods/{method_id}")
    async def propose_method(
        deps: D,
        me: SettingsChanger,
        method_id: Annotated[str, Path(pattern=METHOD_ID.pattern)],
        body: MethodBody,
    ) -> dict[str, Any]:
        """Attach or change a method (enable or disable it too): an admin or
        owner proposes, an owner who is not the proposer approves (AC02)."""
        try:
            method = method_from_json(
                {**body.model_dump(exclude={"reason"}), "method_id": method_id}
            )
        except (PolicyError, KeyError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return await propose_setting(deps, me, method, body.reason)

    @app.put("/admin/payment-methods/{method_id}/secrets/{name}")
    async def propose_secret(
        deps: D,
        me: SettingsChanger,
        method_id: Annotated[str, Path(pattern=METHOD_ID.pattern)],
        name: Annotated[str, Path(pattern=SECRET_NAME.pattern)],
        body: SecretBody,
    ) -> dict[str, Any]:
        """Set or replace a secret (AC14): encrypted at once, never shown
        again; it takes effect when an owner approves."""
        if method_id not in await _settings(deps).methods():
            raise HTTPException(status_code=404, detail="unknown method")
        try:
            sealed = deps.vault.seal(method_id, name, body.value, os.urandom(12))
        except SecretsUnavailable as exc:
            raise HTTPException(
                status_code=503, detail={"code": "no_secrets_key", "message": str(exc)}
            ) from exc
        out = await propose_setting(deps, me, sealed, body.reason)
        return out

    @app.get("/admin/erasures")
    async def erasure_list(deps: D, me: SettingsReader) -> list[dict[str, Any]]:
        """Erasures proposed, their decision and what each overwrote (D-15.5)."""
        return [asdict(e) for e in await (await _erasures(deps, me)).erasures()]

    @app.post("/admin/erasures", status_code=201)
    async def erasure_propose(deps: D, me: SettingsChanger, body: ErasureBody) -> dict[str, Any]:
        """Propose erasing a customer's personal data; refused while it must
        be kept (retention, open money, open case). The other owner decides."""
        try:
            eid = await (await _erasures(deps, me)).propose(
                body.cif, me.subject, body.reason, deps.clock()
            )
        except ErasureRefused as exc:
            raise _erasure_refused(exc) from exc
        return {"id": eid, "state": "proposed"}

    @app.post("/admin/erasures/{eid}/decision")
    async def erasure_decide(
        deps: D, me: SettingsChanger, eid: int, body: ErasureDecisionBody
    ) -> dict[str, Any]:
        """Approve (the other owner: the erasure runs at once), reject (the
        other owner) or cancel (its proposer)."""
        kind = {"approve": "approved", "reject": "rejected", "cancel": "cancelled"}[body.decision]
        try:
            erased = await (await _erasures(deps, me)).decide(
                eid, kind, me.subject, body.reason, deps.clock()
            )
        except ErasureRefused as exc:
            raise _erasure_refused(exc) from exc
        return {"id": eid, "state": kind, "erased": erased}

    @app.get("/admin/price-feeds")
    async def price_feeds(deps: D, me: Viewer) -> dict[str, Any]:
        """The price providers in force and the router's state per symbol,
        with its latest failovers and halts (rule AC24)."""
        feeds = (await _policy(deps)).feeds
        limits = feeds.router
        state = None if deps.feeds is None else await deps.feeds.state()
        events = [] if deps.feeds is None else await deps.feeds.events()
        return {
            "providers": list(PROVIDERS),
            "main": feeds.main,
            "backup": feeds.backup,
            "limits": {
                "failover_ms": limits.failover_ms,
                "recover_ms": limits.recover_ms,
                "divergence_bp": limits.divergence_bp,
                "divergence_bp_by_symbol": dict(limits.divergence_bp_by_symbol),
                "divergence_updates": limits.divergence_updates,
                "divergence_age_ms": limits.divergence_age_ms,
            },
            # None: the router is not running (prices go straight to the engine)
            "router": state,
            "events": events,
        }

    @app.put("/admin/price-feeds")
    async def propose_price_feeds(
        deps: D, me: SettingsChanger, body: PriceFeedsBody
    ) -> dict[str, Any]:
        """Choose the main and backup providers: a proposal a second admin or
        owner approves (rules AC00, AC24)."""
        try:
            setting = PriceFeeds(body.main, body.backup)
        except PolicyError as exc:
            raise HTTPException(
                status_code=422, detail={"code": "invalid", "message": str(exc)}
            ) from exc
        return await propose_setting(deps, me, setting, body.reason)

    @app.get("/admin/sign-in")
    async def admin_sign_in(deps: D, me: SettingsReader) -> dict[str, Any]:
        """The ways traders may sign in, each on or off (rule AC26, D-15.44).
        Google and Apple are offered only once their keys are set in
        Keycloak; the Office cannot see that, so it says so."""
        on = (await _sign_in(deps)).on
        return {"methods": [{"id": m, "on": m in on} for m in SIGN_IN_METHODS]}

    @app.put("/admin/sign-in")
    async def propose_sign_in(deps: D, me: SettingsChanger, body: SignInBody) -> dict[str, Any]:
        """Switch email, Google or Apple sign-in on or off: a proposal a
        second admin or owner approves (rule AC00). At least one stays on."""
        if len(set(body.on)) != len(body.on):
            raise HTTPException(status_code=422, detail="a sign-in way is listed twice")
        try:
            setting = SignIn(frozenset(body.on))
        except PolicyError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return await propose_setting(deps, me, setting, body.reason)

    @app.get("/admin/owners/stand-in")
    async def get_stand_in(deps: D, me: SettingsReader) -> dict[str, Any]:
        """The stand-in in force now (null: none) and the longest appointment."""
        found = await _settings(deps).stand_in(deps.clock())
        return {
            "stand_in": None if found is None else {"subject": found.subject, "until": found.until},
            "max_days": (await _staff_policy(deps)).stand_in_max_days,
        }

    @app.put("/admin/owners/stand-in")
    async def propose_stand_in(deps: D, me: SettingsChanger, body: StandInBody) -> dict[str, Any]:
        """One owner proposes appointing (or, with a null subject, ending) the
        stand-in; the other owner approves it. The stand-in must be an admin
        (T4), for at most `stand_in_max_days`."""
        now = deps.clock()
        setting = StandIn(body.subject, body.until if body.subject is not None else 0)
        target = None
        if body.subject is not None:
            target = (await _access(deps, Principal(body.subject, None, frozenset()))).tier
        try:
            check_appointment(setting, now, (await _staff_policy(deps)).stand_in_max_days, target)
        except Refused as exc:
            raise _settings_refused(SettingsError(exc.code, str(exc))) from exc
        return await propose_setting(deps, me, setting, body.reason)

    @app.get("/admin/settings/changes")
    async def setting_changes(
        deps: D, me: SettingsReader, limit: Annotated[int, Query(ge=1, le=1_000)] = 100
    ) -> list[dict[str, Any]]:
        """Every admin change, latest first, with who, why and when it took effect."""
        return [change_view(s) for s in await _settings(deps).history(limit)]

    @app.get("/admin/system")
    async def system_info(deps: D, me: Employee) -> dict[str, Any]:
        """What is running (rule AC23): application version and build,
        Python, PostgreSQL and Valkey, the API's start and the journal head
        (admins and owners)."""
        access = await _staff_access(deps, me)
        if access.tier is None or access.tier < Tier.ADMIN:
            raise HTTPException(status_code=403, detail="admins and owners read system information")
        if deps.system is None:
            raise HTTPException(status_code=503, detail="system information not available")
        return await deps.system.info()
