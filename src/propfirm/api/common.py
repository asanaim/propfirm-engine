"""Shared by the route modules: who is asking, what they may do, and helpers."""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from importlib import metadata
from typing import Annotated, Any, Literal, get_args

from fastapi import Depends, Header, HTTPException, Path, Request

from propfirm.api.auth import AuthError, Principal, bearer_token
from propfirm.api.deps import (
    TRADER_ROLES,
    Deps,
    header_country,
)
from propfirm.api.views import (
    _settings_refused,
    proposal_view,
)
from propfirm.customers.casework import Casework
from propfirm.customers.checkout import Checkout, CheckoutError
from propfirm.customers.directory import (
    SEGMENTS,
    TX_STATUSES,
    TX_TYPES,
)
from propfirm.customers.funding import Onboarding
from propfirm.customers.liability import Desk
from propfirm.customers.lifecycle import Lifecycle
from propfirm.customers.partners import QualityLine, StopState
from propfirm.customers.payout_flow import payout_state
from propfirm.customers.payout_service import Payouts
from propfirm.customers.reserve import (
    Coverage,
    coverage,
)
from propfirm.customers.sign_ins import device_hash, tenths
from propfirm.customers.store import CifRecord
from propfirm.journal.conditions import changes_in_words
from propfirm.policy import (
    BestDayPolicy,
    Policy,
    ReservePolicy,
    StaffPolicy,
    TradingPolicy,
    WarningsPolicy,
)
from propfirm.rules.calendar import missing_month
from propfirm.settings.authority import OWNER_APPROVES, owner_level
from propfirm.settings.images import SiteImages, addresses_in_force
from propfirm.settings.overlay import (
    Setting,
    to_json,
)
from propfirm.settings.service import Settings, SettingsError
from propfirm.settings.sign_in import SignIn, method_of
from propfirm.settings.site import (
    SECTIONS,
    SiteMode,
    token_values,
)
from propfirm.settings.trading_notice import trading_notice_json
from propfirm.staff.directory import Actor
from propfirm.staff.model import PERMISSIONS, Access, Tier, legacy_access
from propfirm.staff.oversight import Oversight, oversight_policy
from propfirm.staff.training import courses, current, valid_until

log = logging.getLogger("propfirm.api.app")  # one logger name for the whole API


# --- dependencies ---------------------------------------------------------------------


def _deps(request: Request) -> Deps:
    deps: Deps = request.app.state.deps
    return deps


D = Annotated[Deps, Depends(_deps)]


async def _principal(
    request: Request, deps: D, authorization: Annotated[str | None, Header()] = None
) -> Principal:
    try:
        principal = await deps.verifier.verify(bearer_token(authorization))
    except AuthError as exc:
        raise HTTPException(
            status_code=401, detail=str(exc), headers={"WWW-Authenticate": "Bearer"}
        ) from exc
    request.state.subject = principal.subject  # for the audit trail
    return principal


Me = Annotated[Principal, Depends(_principal)]


def _role(me: Principal, roles: frozenset[str]) -> None:
    if not me.roles & roles:
        raise HTTPException(status_code=403, detail="not in this login's view")


async def _staff_policy(deps: Deps) -> StaffPolicy:
    return (await deps.policy.current()).staff if deps.policy is not None else StaffPolicy()


def _wrong_app(use: str) -> HTTPException:
    return HTTPException(
        status_code=403,
        detail={
            "code": "wrong_app",
            "message": f"this sign-in is not for this app; use the {use}",
        },
    )


def _bound(deps: Deps, me: Principal, side: str) -> None:
    """D-14.19: a token works only on the app it was issued to."""
    clients = deps.app_clients
    if clients is None:
        return  # no binding configured (tests, local tools)
    if side == "portal" and me.client not in clients.portal:
        raise _wrong_app("Office")
    if side == "office" and me.client not in clients.office:
        raise _wrong_app("trader portal")
    if side == "office" and me.idp is not None:
        # staff sign in with their pipridge account only, never Google: the
        # sign-in page hides the button, this refuses the login however it
        # was reached (kc_idp_hint, the broker link; audit pass 4, D06)
        raise HTTPException(
            status_code=403,
            detail={
                "code": "pipridge_login_only",
                "message": "the Office takes a pipridge sign-in only, not Google",
            },
        )


async def _sign_in(deps: Deps) -> SignIn:
    """The ways traders may sign in (rule AC26, D-15.44); all three when
    settings are not attached."""
    return SignIn() if deps.settings is None else await deps.settings.sign_in()


async def _portal(deps: Deps, me: Principal) -> None:
    """A portal token, signed in a way that is switched on (D-15.44): a way
    switched off is refused however the sign-in page was reached, so an
    admin's switch holds even where the page still showed the button."""
    _bound(deps, me, "portal")
    if not (await _sign_in(deps)).allows(me.idp):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "sign_in_method_off",
                "message": f"signing in with {method_of(me.idp)} is switched off; "
                "sign in another way",
                "method": method_of(me.idp),
            },
        )


async def _trader(request: Request, deps: D, me: Me) -> Principal:
    """A trader, never staff: staff and apprentices do not buy or trade
    (`staff.staff_may_trade`, decided 6 Nov 2026)."""
    await _portal(deps, me)
    _role(me, TRADER_ROLES)
    banned = not (await _staff_policy(deps)).staff_may_trade
    if banned and (await _access(deps, me)).tier is not None:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "staff_trading_banned",
                "message": "staff do not hold challenges or trade",
            },
        )
    await _note_sign_in(request, deps, me)
    return me


async def _note_sign_in(request: Request, deps: Deps, me: Principal) -> None:
    """Record the trader's sign in the first time it is seen (D-14.35): the
    device as a hash, the country and rough place from the proxy. Never
    fails the request."""
    if deps.sign_ins is None:
        return
    headers = request.headers
    try:
        await deps.sign_ins.record(
            me.subject,
            me.auth_time,
            device_hash(headers.get("x-device-id"), headers.get("user-agent")),
            header_country(headers, deps.country_header),
            tenths(headers.get(deps.latitude_header), 90) if deps.latitude_header else None,
            tenths(headers.get(deps.longitude_header), 180) if deps.longitude_header else None,
            deps.clock(),
        )
    except Exception:  # a record lost is better than a refused request
        log.exception("sign in not recorded")


def _actor(me: Principal) -> Actor:
    return Actor(me.subject, me.roles)


async def _access(deps: Deps, me: Principal) -> Access:
    if deps.staff is None:
        return legacy_access(me.subject, me.roles)
    return await deps.staff.access(_actor(me), deps.clock())


async def _staff_access(deps: Deps, me: Principal) -> Access:
    """The login's staff access; a login with any staff access must have
    signed in with a second factor (`staff.login_needs_mfa`)."""
    _bound(deps, me, "office")
    access = await _access(deps, me)
    if access.source == "screening":
        raise HTTPException(
            status_code=403,
            detail={
                "code": "screening_required",
                "message": "your pre-employment screening is not complete or has expired; "
                "staff access opens once an admin approves it",
            },
        )
    if access.tier is not None and deps.oversight is not None and me.mfa:
        await deps.oversight.signed_in(me.subject, deps.clock())  # dormant accounts (5d)
    if access.tier is not None and not me.mfa and (await _staff_policy(deps)).login_needs_mfa:
        raise HTTPException(
            status_code=401,
            detail={"code": "mfa_required", "message": "staff sign in with a second factor"},
            headers={"WWW-Authenticate": 'Bearer error="insufficient_user_authentication"'},
        )
    return access


async def _step_up(deps: Deps, me: Principal) -> None:
    """Every approval: a second factor, entered at most `step_up_minutes`
    ago (RFC 9470 challenge, as the trader's payout request)."""
    staff = await _staff_policy(deps)
    if not staff.approvals_need_mfa:
        return
    minutes = staff.step_up_minutes
    challenge = 'Bearer error="insufficient_user_authentication"'
    if not me.mfa:
        raise HTTPException(
            status_code=401,
            detail={"code": "mfa_required", "message": "approvals need a second factor"},
            headers={"WWW-Authenticate": challenge},
        )
    limit = minutes * 60_000
    if limit and (me.auth_time is None or deps.clock() - me.auth_time > limit):
        raise HTTPException(
            status_code=401,
            detail={
                "code": "reauth_required",
                "message": f"confirm with your second factor (within {minutes} minutes)",
            },
            headers={"WWW-Authenticate": f"{challenge}, max_age={minutes * 60}"},
        )


def _forbidden(name: str) -> HTTPException:
    return HTTPException(
        status_code=403,
        detail={
            "code": "forbidden",
            "message": f"needs {name}: {PERMISSIONS[name].describes}",
            "permission": name,
        },
    )


async def _need(deps: Deps, me: Principal, name: str) -> Access:
    """The login's access, if it has the permission (and, for an
    approval, a recent second factor)."""
    access = await _staff_access(deps, me)
    if not access.has(name):
        raise _forbidden(name)
    if PERMISSIONS[name].approval:
        await _step_up(deps, me)
    return access


def _can(name: str) -> Callable[..., Awaitable[Principal]]:
    async def check(deps: D, me: Me) -> Principal:
        await _need(deps, me, name)
        return me

    check.__name__ = f"can_{name.replace('.', '_')}"
    return check


async def _viewer(request: Request, deps: D, me: Me) -> Principal:
    """Reads of back-office records: staff (T1+) see them whole; apprentices
    (T0) with personal data masked (`propfirm.staff.masking`)."""
    access = await _staff_access(deps, me)
    if access.has("staff.view"):
        return me
    if access.has("staff.view_masked"):
        request.state.mask_pii = True
        return me
    raise _forbidden("staff.view")


async def _employee(deps: D, me: Me) -> Principal:
    """Anyone with staff access now (an apprentice too)."""
    access = await _staff_access(deps, me)
    if access.tier is None:
        raise HTTPException(
            status_code=403,
            detail={"code": "not_staff", "message": "this sign-in is not a staff login"},
        )
    return me


Trader = Annotated[Principal, Depends(_trader)]


Staff = Annotated[Principal, Depends(_can("staff.view"))]


Viewer = Annotated[Principal, Depends(_viewer)]


Employee = Annotated[Principal, Depends(_employee)]


Approver = Annotated[Principal, Depends(_can("progression.decide"))]


IdentityReviewer = Annotated[Principal, Depends(_can("onboarding.decide"))]


CaseWorker = Annotated[Principal, Depends(_can("case.work"))]


CorrectionApprover = Annotated[Principal, Depends(_can("correction.approve"))]


PayoutDenier = Annotated[Principal, Depends(_can("payout.deny"))]


PayoutPasser = Annotated[Principal, Depends(_can("payout.pass"))]


CcoId = Annotated[str, Path(pattern=r"^CCO[0-9]{8}$")]


NewsDesker = Annotated[Principal, Depends(_can("news.desk"))]


NewsCanceller = Annotated[Principal, Depends(_can("news.cancel"))]


SettingsReader = Annotated[Principal, Depends(_can("settings.view"))]


SettingsChanger = Annotated[Principal, Depends(_can("settings.change"))]


DirectoryReader = Annotated[Principal, Depends(_can("staff.directory"))]


PrgId = Annotated[str, Path(pattern=r"^PRG[0-9]{8}$")]


STATUSES = Literal[
    "provisioning", "provisioned", "failed", "review", "approved", "denied", "blocked"
]


OnbId = Annotated[str, Path(pattern=r"^ONB[0-9]{8}$")]


CasId = Annotated[str, Path(pattern=r"^CAS[0-9]{8}$")]


PoId = Annotated[str, Path(pattern=r"^PO[0-9]{8}$")]


CorId = Annotated[str, Path(pattern=r"^COR[0-9]{8}$")]


SclId = Annotated[str, Path(pattern=r"^SCL[0-9]{8}$")]


PAYOUT_STATUS = Literal[
    "requested", "approved", "debited", "sent", "paid", "denied", "cancelled", "failed"
]


CASE_STATUSES = Literal["open", "decision_pending", "actioning", "closed"]


TX_TYPE = Literal["purchase", "payout", "refund", "chargeback", "chargeback_fee", "chargeback_won"]


TX_STATUS = Literal[
    "pending", "paid", "provisioned", "failed", "requested", "approved", "debited", "sent",
    "denied", "cancelled", "proposed", "rejected", "open", "won", "lost",
]  # fmt: skip


assert set(get_args(TX_TYPE)) == set(TX_TYPES) and set(get_args(TX_STATUS)) == set(TX_STATUSES)


EXPORT_LIMIT = 10_000


# the largest amount the transaction log is searched for (10 billion dollars in
# cents): a bound on the query, far above any fee or payout
MAX_SEARCH_CENTS = 1_000_000_000_000


SEGMENT = Literal[
    "all", "trading", "funded", "no_account", "kyc_pending", "kyc_declined", "open_case", "blocked"
]


assert set(get_args(SEGMENT)) == set(SEGMENTS)  # the directory's segments, one list


ONB_STATUSES = Literal[
    "verification",
    "verification_declined",
    "checks",
    "review",
    "rejected",
    "contract",
    "signature",
    "signed",
    "provisioned",
    "failed",
]


def _engine_version() -> str:
    try:
        return metadata.version("propfirm-engine")
    except metadata.PackageNotFoundError:
        return "unknown"


async def _policy(deps: Deps) -> Policy:
    if deps.policy is None:
        raise HTTPException(status_code=503, detail="policy not loaded")
    return await deps.policy.current()


async def _warnings(deps: Deps) -> WarningsPolicy:
    """The early warnings in force (D-15.48); their defaults while no policy
    is loaded, since they only shape a notice."""
    return WarningsPolicy() if deps.policy is None else (await deps.policy.current()).warnings


async def _best_day(deps: Deps) -> BestDayPolicy:
    """The best day meter's settings (D-15.49); their defaults while no
    policy is loaded, since they only shape a portal view."""
    return BestDayPolicy() if deps.policy is None else (await deps.policy.current()).best_day


def _lifecycle(deps: Deps) -> Lifecycle:
    if deps.lifecycle is None:
        raise HTTPException(status_code=503, detail="lifecycle not available")
    return deps.lifecycle


def _settings(deps: Deps) -> Settings:
    if deps.settings is None:
        raise HTTPException(status_code=503, detail="settings not available")
    return deps.settings


def _cases(deps: Deps) -> Casework:
    if deps.cases is None:
        raise HTTPException(status_code=503, detail="cases are not available")
    return deps.cases


def _payouts(deps: Deps) -> Payouts:
    if deps.payouts is None:
        raise HTTPException(status_code=503, detail="payouts are not available")
    return deps.payouts


def _onboarding(deps: Deps) -> Onboarding:
    if deps.onboarding is None:
        raise HTTPException(status_code=503, detail="funded onboarding is not available")
    return deps.onboarding


DAY_MS = 86_400_000


async def training_view(deps: Deps, access: Access, now: int) -> list[dict[str, Any]]:
    """Each section held: its course, the pass in force and until when."""
    if deps.staff is None or access.sid is None:
        return []
    months = (await deps.staff.policy_now()).staff.training_valid_months
    passes = await deps.staff.training(access.sid)
    out = []
    for section in sorted(access.roles):
        course = courses()[section]
        found = current(passes, section, now, months)
        out.append(
            {
                "section": section,
                "course": course.course,
                "title": course.title,
                "version": course.version,
                "passed_at": None if found is None else found.passed_at,
                "valid_until": None if found is None else valid_until(found, months),
                "status": "missing" if found is None else "valid",
            }
        )
    return out


def _todo(kind: str, ref: str, title: str, since: int, due_at: int | None = None) -> dict[str, Any]:
    return {"kind": kind, "ref": ref, "title": title, "since": since, "due_at": due_at}


async def build_todo(deps: Deps, me: Principal, access: Access) -> list[dict[str, Any]]:
    """The work waiting for this login, from the queues its permissions
    reach [staff spec 5b], soonest due (or oldest) first. Each item names
    the record; the record's own endpoint does the work."""
    now, out = deps.clock(), []
    if deps.payouts is not None and (access.has("payout.pass") or access.has("payout.authorise")):
        store = deps.payouts.store
        for p in await store.payouts(status="requested"):
            state = payout_state(p.po, await store.history(p.po))
            if me.subject in state.approvals:
                continue
            step = state.next_step or "pass"
            if access.has(f"payout.{step}"):
                amount = p.trader_amount_cents
                title = f"{step.title()} payout {p.po} ({amount // 100:,}.{amount % 100:02d} USD)"
                out.append(_todo(f"payout_{step}", p.po, title, p.requested_at))
    if deps.cases is not None and access.has("case.work"):
        gone: set[str] = set()  # leavers' open work is taken over [staff spec 5d]
        if deps.staff is not None:
            async with deps.staff.store.read() as ops:
                gone = {m.subject for m in await ops.members() if not m.active(now)}
        for c in await deps.cases.store.cases(status="open"):
            if c.assignee in (None, me.subject) or c.assignee in gone:
                verb = "Work" if c.assignee == me.subject else "Take"
                title = f"{verb} case {c.cas} ({c.severity})"
                out.append(_todo("case", c.cas, title, c.opened_at, c.due_at))
        if access.has("case.confirm") or access.has("case.authorise"):
            for c in await deps.cases.store.cases(status="decision_pending"):
                if c.proposed_by != me.subject:
                    title = f"Confirm or authorise the decision on case {c.cas}"
                    out.append(_todo("case_decision", c.cas, title, c.opened_at, c.due_at))
    if deps.onboarding is not None and access.has("onboarding.decide"):
        for o in await deps.onboarding.store.with_status("review"):
            out.append(_todo("identity_review", o.onb, f"Review identity, {o.onb}", o.created_at))
    if (
        deps.onboarding is not None
        and access.has("settings.change")
        and access.tier is not None
        and access.tier >= Tier.ADMIN
        and not await deps.onboarding.contract_ready()
    ):
        # the funded contract's firm name and governing law (gap G2,
        # D-15.153): no funded contract is issued until both are set
        stalled = await deps.onboarding.store.with_status("contract", 1_000)
        title = "Set the funded contract's firm name and governing law ([contract] in policy)"
        if stalled:
            title += f": {len(stalled)} funded onboarding(s) wait"
        since = min((o.created_at for o in stalled), default=now)
        out.append(_todo("contract_terms", "contract", title, since))
    if deps.lifecycle is not None and access.has("progression.decide"):
        for g in await deps.lifecycle.store.with_status("review"):
            out.append(_todo("funded_review", g.prg, f"Funded review {g.prg}", g.created_at))
    if deps.staff is not None:
        actor = Actor(me.subject, me.roles)
        for grant in await deps.staff.awaiting(actor, now):
            title = f"Approve or deny {grant.grant} {grant.value} for {grant.sid}"
            out.append(_todo("grant", grant.grt, title, grant.requested_at))
        for member in await deps.staff.graduations(actor, now):
            title = f"Graduate apprentice {member.sid}"
            out.append(_todo("graduation", member.sid, title, member.starts_at))
        if access.sid is not None:
            async with deps.staff.store.read() as ops:
                for grant in await ops.grants_of(access.sid):
                    ends = grant.ends_at
                    if grant.in_force(now) and ends is not None and ends - now <= 7 * DAY_MS:
                        title = f"Your {grant.grant} {grant.value} ends soon ({grant.grt})"
                        out.append(_todo("grant_ending", grant.grt, title, now, ends))
    if (
        deps.settings is not None
        and access.has("settings.change")
        and access.tier is not None
        and access.tier >= Tier.ADMIN
    ):
        expiry = (await deps.settings.current()).staff.proposal_expiry_hours * 3_600_000
        try:
            waiting = await deps.settings.proposals(open_only=True)
        except SettingsError:
            waiting = []  # no proposal store
        for prop in waiting:
            if prop.author != me.subject and now - prop.ts <= expiry:
                title = f"Approve or reject settings proposal {prop.id}"
                out.append(_todo("settings_proposal", str(prop.id), title, prop.ts))
    if deps.news is not None and access.has("news.desk"):
        # next month's calendar file (gap G3, D-15.155): BLS's US jobs and CPI
        # come only from the files, so a missing month is the desk's work
        wanted = missing_month((c.month for c in deps.news.calendars), now)
        if wanted is not None:
            title = f"Add the news calendar file for {wanted} (US jobs and CPI come only from it)"
            out.append(_todo("news_gap", f"news-calendar:{wanted}", title, now))
    if deps.source_alerts is not None and access.has("news.desk"):
        for alert in await deps.source_alerts.open_alerts():
            title = f"Add the news a blocked source misses: {alert.source}"
            out.append(_todo("news_gap", f"news-source:{alert.source}", title, alert.since))
    if deps.oversight is not None and (access.sid is not None):
        policy = oversight_policy(await _staff_policy(deps))
        for sid, due in await deps.oversight.reviews_due(access.sid, access.tier, now, policy):
            title = f"Review {sid}'s access (keep or change)"
            out.append(_todo("access_review", sid, title, due, due))
    for t in await training_view(deps, access, now):
        if access.tier is not None and access.tier >= Tier.ADMIN:
            break
        if t["status"] == "missing":
            title = f"Pass the {t['section']} course: {t['title']}"
            out.append(_todo("training", t["section"], title, now))
        elif t["valid_until"] is not None and t["valid_until"] - now <= 30 * DAY_MS:
            title = f"Refresh the {t['section']} course before it lapses"
            out.append(_todo("training", t["section"], title, now, t["valid_until"]))
    if deps.apprentices is not None and access.sid is not None:
        for mine in await deps.apprentices.proposals(mentor=access.sid, open_only=True):
            title = f"Your apprentice {mine.sid} proposes {mine.action} on {mine.target}"
            out.append(_todo("apprentice_proposal", str(mine.id), title, mine.ts))
    if deps.desk is not None:
        for sheet in await deps.desk.duties_view(access):
            if not sheet["acknowledged"]:
                title = f"Read and acknowledge your duties: {sheet['title']} v{sheet['version']}"
                out.append(_todo("duties", sheet["sheet"], title, now))
    if deps.staff is not None:
        for sid, what, sc in await deps.staff.screening_due(_actor(me), now):
            if what == "approve":
                title = f"Approve or reject the screening of {sid}"
                out.append(_todo("screening_approve", sid, title, now))
            else:
                missing = ", ".join(sc.missing) or "renewal"
                title = f"Screen {sid}: {missing}"
                out.append(_todo("screening_check", sid, title, now, sc.valid_until))
        # the employee's own notes
        async with deps.staff.store.read() as ops:
            for note_id, text, due_at, ts in await ops.open_notes(me.subject):
                out.append(_todo("note", str(note_id), text, ts, due_at))
    out.sort(key=lambda t: (t["due_at"] if t["due_at"] is not None else t["since"], t["ref"]))
    return out


def _checkout(deps: Deps) -> Checkout:
    if deps.checkout is None:
        raise HTTPException(status_code=503, detail="checkout not available")
    return deps.checkout


async def _cif(deps: Deps, me: Principal) -> CifRecord:
    cif = await deps.customers.cif_by_subject(me.subject)
    if cif is None:
        raise HTTPException(status_code=404, detail="not registered: POST /me first")
    return cif


def _office_token(deps: Deps, me: Principal) -> bool:
    """Whether the login may be read as staff: an Office token, or any token
    when no binding is configured (D-14.19). A portal token never is, so a
    trader is checked as a trader instead of refused as `wrong_app`."""
    clients = deps.app_clients
    return clients is None or me.client in clients.office


async def _may_read(deps: Deps, me: Principal, account_id: str) -> None:
    if _office_token(deps, me) and (await _staff_access(deps, me)).has("staff.view"):
        return
    await _portal(deps, me)
    _role(me, TRADER_ROLES)
    await _owns(deps, me, account_id)


async def _owns(deps: Deps, me: Principal, account_id: str) -> None:
    cif = await deps.customers.cif_by_subject(me.subject)
    owner = await deps.customers.account_owner(account_id)
    if cif is None or owner != cif.cif:
        raise HTTPException(status_code=404, detail="unknown account")


def _stop_view(state: StopState) -> dict[str, Any]:
    return {
        "stopped": state.stopped,
        "since": state.since,
        "stopped_by": state.stopped_by,
        "reason": state.reason,
        "asked_by": state.asked_by,
        "ask_reason": state.ask_reason,
    }


def _quality_view(line: QualityLine) -> dict[str, Any]:
    view = asdict(line)
    view["stop"] = _stop_view(line.stop)
    return view


def _refused(exc: CheckoutError) -> HTTPException:
    status = {
        "refused": 403,
        "blocked": 403,
        "screening": 403,
        "unknown_product": 404,
        "unknown_order": 404,
        "unknown_payment": 404,
        "trial_used": 409,
        "trial_off": 404,
        "commission_off": 409,  # D-15.59
        "not_enough_commission": 409,
        "commission_stopped": 409,  # D-15.62
        "commission_held": 409,  # D-15.113
        "code_used": 409,  # D-15.78: a code once per trader
    }.get(exc.code, 422)
    return HTTPException(status_code=status, detail={"code": exc.code, "message": str(exc)})


async def _engine_conditions(deps: Deps) -> dict[str, Any]:
    """The trading conditions the engine applies now (rule AC03); empty when
    it has published none, and the policy's own values are then shown."""
    if deps.live is None:
        return {}
    found: dict[str, Any] = ((await deps.live.head()) or {}).get("conditions") or {}
    return found


def _trading_file(deps: Deps) -> TradingPolicy:
    if deps.settings is None:
        raise HTTPException(status_code=503, detail="settings not available")
    return deps.settings.trading_file()


async def _trading_changes(deps: Deps, file: TradingPolicy) -> tuple[str, ...] | None:
    """The file's notified conditions against those the engine applies;
    None while the engine has published none (it is not running)."""
    in_force = (await _engine_conditions(deps)).get("symbols")
    if not in_force:
        return None
    return changes_in_words(in_force, file.instruments)


async def _trading_notices(deps: Deps) -> list[dict[str, Any]]:
    """The published notices traders see: bound ones only (an unbound one
    never takes effect)."""
    if deps.settings is None:
        return []
    found = [n for n in (await deps.settings.trading_notices()).values() if n.bound]
    return [trading_notice_json(n) for n in sorted(found, key=lambda n: -n.effective_at)]


async def _mode(deps: Deps) -> SiteMode:
    """The site mode in force (rule AC17); open when settings are not attached."""
    return SiteMode() if deps.settings is None else await deps.settings.mode()


def _closed(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=409, detail={"code": code, "message": message})


# --- the app --------------------------------------------------------------------------


async def _coverage(deps: Deps, desk: Desk) -> tuple[Coverage, ReservePolicy] | None:
    """Reserve coverage now (D-14.20); None while it is off or its parts
    are not configured."""
    policy = (await deps.policy.current()).reserve if deps.policy is not None else None
    if policy is None or not policy.on or not deps.books or not deps.evaluations:
        return None
    expected, evaluations = await deps.evaluations.expected(policy)
    c = coverage(await deps.books.reserve_cents(), desk, expected, evaluations, policy)
    return c, policy


# --- documents (D-15.26) ------------------------------------------------------


async def _documents_of(deps: Deps, cif: CifRecord) -> list[dict[str, Any]]:
    """Every document of a customer, newest first: certificates (with
    their verification code when a documents key is set), signed
    agreements (with the template version signed, D-15.74) and invoices."""
    seal = deps.seal
    code = (lambda ref: seal.code(ref)) if seal is not None else (lambda ref: None)
    docs: list[dict[str, Any]] = []
    if deps.lifecycle is not None:
        for p in await deps.lifecycle.store.progressions_for(cif.cif):
            if p.status == "denied":
                continue  # the funded review denied the pass: no certificate
            docs.append({"kind": "pass", "ref": p.prg, "acc": p.from_acc, "at": p.passed_at,
                         "product_id": p.product_id, "size_cents": p.size_cents,
                         "stage": p.from_stage, "amount_cents": None,
                         "code": code(p.prg), "version": None})  # fmt: skip
    if deps.onboarding is not None:
        store = deps.onboarding.store
        for o in await store.onboardings_for(cif.cif):
            if o.status not in ("signed", "provisioned"):
                continue
            events = {e.kind: e.ts for e in await store.history(o.onb)}
            if o.contract is not None and "signed" in events:
                signed = await store.contract(o.contract)
                docs.append({"kind": "agreement", "ref": o.onb, "acc": o.acc,
                             "at": events["signed"], "product_id": o.product_id,
                             "size_cents": o.size_cents, "stage": "funded",
                             "amount_cents": None, "code": None,
                             "version": None if signed is None else signed.template})  # fmt: skip
            if o.status == "provisioned" and o.acc is not None:
                docs.append({"kind": "funded", "ref": o.onb, "acc": o.acc,
                             "at": events.get("provisioned", o.created_at),
                             "product_id": o.product_id, "size_cents": o.size_cents,
                             "stage": "funded", "amount_cents": None,
                             "code": code(o.onb), "version": None})  # fmt: skip
    if deps.payouts is not None:
        funded = [a.acc for a in await deps.customers.accounts_for(cif.cif)
                  if a.stage == "funded"]  # fmt: skip
        for acc in funded:
            for po in await deps.payouts.store.payouts(status="paid", acc=acc):
                if po.paid_at is None:
                    continue
                docs.append({"kind": "payout", "ref": po.po, "acc": po.acc,
                             "at": po.paid_at, "product_id": None, "size_cents": None,
                             "stage": "funded", "amount_cents": po.trader_amount_cents,
                             "code": code(po.po), "version": None})  # fmt: skip
    for order in await deps.customers.orders_for(cif.cif):
        if order.paid_at is not None:
            docs.append({"kind": "invoice", "ref": order.ord, "acc": order.acc,
                         "at": order.paid_at, "product_id": order.product_id,
                         "size_cents": order.size_cents, "stage": None,
                         "amount_cents": order.price_cents, "code": None,
                         "version": None})  # fmt: skip
    docs.sort(key=lambda d: (-int(d["at"]), str(d["kind"]), str(d["ref"])))
    return docs


# --- maker-checker on admin settings (5a-2) ----------------------------------------


async def expiry_ms(deps: Deps) -> int:
    return (await _staff_policy(deps)).proposal_expiry_hours * 3_600_000


async def propose_setting(
    deps: Deps, me: Principal, setting: Setting, reason: str
) -> dict[str, Any]:
    """The change waits for a second person (rule AC00); they are
    notified. Owner-level changes (AC01) wait for the other owner."""
    now = deps.clock()
    tier = (await _access(deps, me)).tier
    try:
        proposal = await _settings(deps).propose(
            me.subject, me.email, setting, reason, now, tier=tier
        )
    except SettingsError as exc:
        raise _settings_refused(exc) from exc
    if deps.desk is not None:
        kind, _ = to_json(setting)
        who = (
            "the other owner"
            if owner_level(setting)
            else "an owner"
            if isinstance(setting, OWNER_APPROVES)
            else "a second admin"
        )
        await deps.desk.notify(
            "settings.change",
            "settings_proposal",
            f"setting-proposal:{proposal.id}",
            f"A {kind.replace('_', ' ')} change waits for {who}",
            f"Proposal {proposal.id} by {me.email or me.subject}: {reason}",
            now,
        )
    return {
        "status": "proposed",
        "proposal": proposal_view(proposal, now, await expiry_ms(deps)),
    }


async def _site_values(deps: Deps) -> dict[str, str]:
    """Each token's value now: product figures (AC08) and live figures
    counted from the records (AC09)."""
    values = token_values(await _policy(deps))
    if deps.claims is not None:
        values |= await deps.claims.live(deps.clock())
    return values


# --- images for the website (rule AC17, D-15.41) ----------------------------------


def _images(deps: Deps) -> SiteImages:
    if deps.images is None:
        raise HTTPException(status_code=503, detail="image upload is not configured")
    return deps.images


async def _images_in_force(deps: Deps) -> frozenset[str]:
    """Every uploaded image an approved setting in force names."""
    if deps.settings is None:
        return frozenset()
    settings = _settings(deps)
    images = {name: sorted(shape.images) for name, shape in SECTIONS.items()}
    return addresses_in_force(await settings.site(), images, await settings.brand())


ImageFile = Annotated[str, Path(pattern=r"^[0-9a-f]{64}\.(png|jpg|webp)$")]


# --- oversight (5d) ---------------------------------------------------------------


def oversight(deps: Deps) -> Oversight:
    if deps.oversight is None:
        raise HTTPException(status_code=503, detail="oversight is not available")
    return deps.oversight
