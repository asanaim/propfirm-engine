"""Partners: referrals, commission, cash outs, quality and discount codes."""

from fractions import Fraction
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Path, Query

from propfirm.api.bodies import (
    CashoutBody,
    ClawbackBody,
    ClawbackDecisionBody,
    CodeBody,
    CodeSwitchBody,
    PartnerSwitchBody,
)
from propfirm.api.common import (
    CaseWorker,
    CcoId,
    D,
    PayoutPasser,
    SettingsChanger,
    SettingsReader,
    Trader,
    _cif,
    _payouts,
    _policy,
    _quality_view,
    _stop_view,
)
from propfirm.api.deps import (
    REFERRAL_LINES,
    CodeStore,
    Deps,
)
from propfirm.api.views import (
    _cashout_view,
    _payout_refused,
    _staff_cashout_view,
)
from propfirm.customers.commission import Commission, CommissionRefused
from propfirm.customers.kyc import KycError
from propfirm.customers.partner_identity import (
    PartnerIdentity,
    PartnerIdentityRefused,
    PartnerIdentityState,
)
from propfirm.customers.partners import PartnerRefused, Partners
from propfirm.customers.payout_store import PayoutRefused
from propfirm.customers.referrals import ReferralRefused, Referrals
from propfirm.customers.store import (
    CodeTakenError,
    share_of,
)
from propfirm.policy import (
    parse_percent,
    percent_text,
)


def _referrals(deps: Deps) -> Referrals:
    if deps.referrals is None:
        raise HTTPException(status_code=503, detail="referrals are not configured")
    return deps.referrals


async def _commission_use(deps: Deps, cif: str, now: int) -> dict[str, Any]:
    """What the partner used and may use (D-15.59): the switches, the
    cash out minimum, the amounts, their cash outs and their orders
    paid with commission."""
    policy = (await _policy(deps)).referrals
    found = deps.commission
    used = None if found is None else await found.usable(cif, now)
    return {
        "spend": policy.spend and found is not None,
        "cashout": policy.cashout and found is not None,
        "cashout_min_cents": policy.cashout_min_cents,
        "spent_cents": 0 if used is None else used.spent_cents,
        "cashed_cents": 0 if used is None else used.cashed_cents,
        "usable_cents": 0 if used is None else used.usable_cents,
        "cashouts": (
            [] if found is None else [_cashout_view(c) for c in await found.cashouts(cif)]
        ),
        "spends": [] if found is None else await found.spends(cif),
        "stopped": False if used is None else used.stopped,  # D-15.62
        "held": False if used is None else used.held,  # D-15.113
    }


def _commission(deps: Deps) -> Commission:
    if deps.commission is None:
        raise HTTPException(status_code=503, detail="commission is not configured")
    return deps.commission


def _commission_refused(exc: CommissionRefused) -> HTTPException:
    status = {
        "unknown": 404,
        "own_cashout": 403,
        "same_person": 403,
        "blocked": 403,
        "screening": 403,
        "below_minimum": 422,
    }.get(exc.code, 409)
    return HTTPException(status_code=status, detail={"code": exc.code, "message": str(exc)})


def _partner_identity(deps: Deps) -> PartnerIdentity:
    if deps.partner_identity is None:
        raise HTTPException(status_code=503, detail="identity checks are not configured")
    return deps.partner_identity


def _identity_view(state: PartnerIdentityState) -> dict[str, Any]:
    return {
        "status": state.status,
        "verification_url": state.url,
        "attempts_left": state.attempts_left,
        "reasons": list(state.reasons),
    }


def _partners(deps: Deps) -> Partners:
    if deps.partners is None:
        raise HTTPException(status_code=503, detail="the partner report is not configured")
    return deps.partners


def _partner_refused(exc: PartnerRefused) -> HTTPException:
    status = {"unknown": 404, "own": 403}.get(exc.code, 409)
    return HTTPException(status_code=status, detail={"code": exc.code, "message": str(exc)})


def _referral_refused(exc: ReferralRefused) -> HTTPException:
    status = {"unknown": 404, "same_person": 403}.get(exc.code, 409)
    return HTTPException(status_code=status, detail={"code": exc.code, "message": str(exc)})


def _codes(deps: Deps) -> CodeStore:
    if deps.codes is None:
        raise HTTPException(status_code=503, detail="discount codes are not configured")
    return deps.codes


def code_view(row: dict[str, Any], now: int) -> dict[str, Any]:
    share = share_of(row["discount"])
    expires = row["expires_at"]
    used_up = row["max_uses"] is not None and row["uses"] >= row["max_uses"]
    ended = expires is not None and expires <= now
    return {
        "code": row["code"],
        "discount_percent": percent_text(share),
        "on": row["active"],
        "valid": bool(row["active"]) and not used_up and not ended,
        "created_at": row["created_at"],
        "created_by": row["created_by"],
        "expires_at": expires,
        "max_uses": row["max_uses"],
        "uses": row["uses"],
        "paid": row["paid"],
        "given_cents": row["given_cents"],
    }


def register(app: FastAPI) -> None:
    """Add these routes to `app` (`propfirm.api.app.create_app`)."""

    @app.get("/me/referrals/open")
    async def referrals_open(deps: D, me: Trader) -> dict[str, bool]:
        """Whether the partner program is open to this trader, for the menu
        (D-15.82): no code is made here, unlike `GET /me/referrals`."""
        cif = await _cif(deps, me)
        policy = (await _policy(deps)).referrals
        return {"on": policy.on and cif.residence_country not in policy.refused_countries}

    @app.get("/me/referrals")
    async def my_referrals(deps: D, me: Trader) -> dict[str, Any]:
        """The trader's referral code, what it has earned and the ledger
        (D-14.15)."""
        cif = await _cif(deps, me)
        referrals = _referrals(deps)
        policy = (await _policy(deps)).referrals
        now = deps.clock()
        refused = cif.residence_country in policy.refused_countries
        code = None if refused or not policy.on else await referrals.code_for(cif.cif, now)
        # the partner area (D-15.53) reads the same statement as the totals
        got = await referrals.statement(cif.cif, now)
        return {
            "on": policy.on and not refused,
            "code": code,
            "commission_percent": percent_text(policy.commission),
            "holdback_days": policy.holdback_days,
            "referred": await referrals.referred(cif.cif),
            "bought": got.bought,
            "earned_cents": got.earned_cents,
            "taken_back_cents": got.taken_back_cents,
            "held_cents": got.held_cents,
            "accrued_cents": got.net_cents,
            "available_cents": got.available_cents,
            "entries": list(got.lines[:REFERRAL_LINES]),
            "traders": await referrals.referred_traders(cif.cif, REFERRAL_LINES),
            **(await _commission_use(deps, cif.cif, now)),
        }

    @app.post("/me/commission/cashouts", status_code=201)
    async def request_cashout(deps: D, me: Trader, body: CashoutBody) -> dict[str, Any]:
        """Cash out usable commission in USDT to the payout wallet (D-15.59):
        MFA as for payouts; identity and sanctions checks first; two members
        of staff decide."""
        cif = await _cif(deps, me)
        commission = _commission(deps)
        try:
            await _payouts(deps).check_mfa(me.mfa, me.auth_time, deps.clock(), cif.cif)
        except PayoutRefused as exc:
            raise _payout_refused(exc) from exc
        try:
            found = await commission.request_cashout(
                cif.cif, me.subject, body.amount_cents, deps.clock()
            )
        except CommissionRefused as exc:
            raise _commission_refused(exc) from exc
        return _cashout_view(found)

    @app.get("/me/identity")
    async def my_identity(deps: D, me: Trader) -> dict[str, Any]:
        """Where the partner's identity check for cash out stands (D-15.145)."""
        cif = await _cif(deps, me)
        return _identity_view(await _partner_identity(deps).state(cif.cif))

    @app.post("/me/identity/verification")
    async def start_identity_check(deps: D, me: Trader) -> dict[str, Any]:
        """Open (or return) the partner's identity check for cash out, with
        the identity provider; answers where to complete it (D-15.145)."""
        cif = await _cif(deps, me)
        try:
            state = await _partner_identity(deps).start(cif.cif, deps.clock())
        except PartnerIdentityRefused as exc:
            status = {"blocked": 403, "partner_off": 403, "unavailable": 503}.get(exc.code, 409)
            raise HTTPException(
                status_code=status, detail={"code": exc.code, "message": exc.message}
            ) from exc
        except KycError as exc:
            raise HTTPException(status_code=502, detail="identity provider unavailable") from exc
        return _identity_view(state)

    @app.post("/me/commission/cashouts/{cco}/cancel")
    async def cancel_cashout(deps: D, me: Trader, cco: CcoId) -> dict[str, Any]:
        """Cancel one of my commission cash outs while it awaits approval (D-15.59)."""
        cif = await _cif(deps, me)
        try:
            found = await _commission(deps).cancel(cco, cif.cif, me.subject, deps.clock())
        except CommissionRefused as exc:
            raise _commission_refused(exc) from exc
        return _cashout_view(found)

    @app.get("/staff/commission/cashouts")
    async def staff_cashouts(
        deps: D,
        me: PayoutPasser,
        status: Annotated[
            str | None,
            Query(pattern=r"^(requested|approved|denied|cancelled|sent|paid)$"),
        ] = None,
    ) -> list[dict[str, Any]]:
        """Partners' commission cash outs, newest first (D-15.59)."""
        statuses = None if status is None else (status,)
        found = await _commission(deps).cashouts(statuses=statuses)
        return [_staff_cashout_view(c) for c in found]

    @app.post("/staff/commission/cashouts/{cco}/decision")
    async def decide_cashout(
        deps: D, me: PayoutPasser, cco: CcoId, body: ClawbackDecisionBody
    ) -> dict[str, Any]:
        """Approve or deny a cash out: one member of staff proposes, a second
        who agrees carries it out (rule AC00); never one's own."""
        try:
            found = await _commission(deps).decide(
                cco, body.approve, me.subject, me.email, body.reason, deps.clock()
            )
        except CommissionRefused as exc:
            raise _commission_refused(exc) from exc
        return _staff_cashout_view(found)

    @app.get("/staff/partners/quality")
    async def partner_quality(deps: D, me: SettingsReader) -> dict[str, Any]:
        """The partner quality report (D-15.62), all time, costliest first:
        per partner, the referred customers' sales, refunds, chargebacks,
        detector hits, payouts and payout ratio (basis points, rounded
        down), the commission, any open cohort alarm and the stop switch."""
        return {"rows": [_quality_view(line) for line in await _partners(deps).quality()]}

    @app.post("/staff/partners/{cif}/stop")
    async def partner_stop(
        deps: D,
        me: CaseWorker,
        cif: Annotated[str, Path(pattern=r"^CIF[0-9]{8}$")],
        body: PartnerSwitchBody,
    ) -> dict[str, Any]:
        """Stop a partner's commission at once (one person, with a reason):
        nothing accrues, nothing is spent or cashed out until it is resumed;
        a customer whose first order is paid meanwhile never earns."""
        try:
            got = await _partners(deps).stop(cif, me.subject, body.reason, deps.clock())
        except PartnerRefused as exc:
            raise _partner_refused(exc) from exc
        return {"cif": cif, **_stop_view(got)}

    @app.post("/staff/partners/{cif}/resume")
    async def partner_resume(
        deps: D,
        me: CaseWorker,
        cif: Annotated[str, Path(pattern=r"^CIF[0-9]{8}$")],
        body: PartnerSwitchBody,
    ) -> dict[str, Any]:
        """Ask to resume a stopped partner's commission, or confirm another
        person's ask (two people)."""
        try:
            got = await _partners(deps).resume(cif, me.subject, body.reason, deps.clock())
        except PartnerRefused as exc:
            raise _partner_refused(exc) from exc
        return {"cif": cif, **_stop_view(got)}

    @app.get("/staff/referrals")
    async def staff_referrals(deps: D, me: SettingsReader) -> list[dict[str, Any]]:
        """The referral ledger, newest first."""
        return await _referrals(deps).entries()

    @app.post("/staff/referrals/{ord_id}/clawback", status_code=201)
    async def claw_back(
        deps: D,
        me: CaseWorker,
        ord_id: Annotated[str, Path(pattern=r"^ORD[0-9]{8}$")],
        body: ClawbackBody,
    ) -> dict[str, Any]:
        """Propose taking back the commission on an order (refund,
        self-referral); a second person decides (audit pass 3, D03)."""
        try:
            return await _referrals(deps).propose_clawback(
                ord_id, me.subject, body.reason, deps.clock()
            )
        except ReferralRefused as exc:
            raise _referral_refused(exc) from exc

    @app.get("/staff/referrals/clawbacks")
    async def clawbacks_open(deps: D, me: CaseWorker) -> list[dict[str, Any]]:
        """Clawbacks proposed and waiting for a second person."""
        return await _referrals(deps).proposals()

    @app.post("/staff/referrals/{ord_id}/clawback/decision")
    async def decide_clawback(
        deps: D,
        me: CaseWorker,
        ord_id: Annotated[str, Path(pattern=r"^ORD[0-9]{8}$")],
        body: ClawbackDecisionBody,
    ) -> dict[str, Any]:
        """Approve (the commission is taken back) or reject a proposed
        clawback; never by who proposed it."""
        try:
            return await _referrals(deps).decide(
                ord_id, body.approve, me.subject, body.reason, deps.clock()
            )
        except ReferralRefused as exc:
            raise _referral_refused(exc) from exc

    @app.get("/staff/codes")
    async def list_codes(deps: D, me: SettingsReader) -> list[dict[str, Any]]:
        """Discount codes with their uses and what they gave away (D-14.14)."""
        now = deps.clock()
        return [code_view(r, now) for r in await _codes(deps).codes()]

    @app.post("/staff/codes", status_code=201)
    async def create_code(deps: D, me: SettingsChanger, body: CodeBody) -> dict[str, Any]:
        """A new code, on at once. Capped at the highest code discount any
        product allows; a product with a lower cap refuses it at checkout."""
        policy = await _policy(deps)
        cap = max((p.code_discount_max for p in policy.products), default=Fraction(0))
        share = parse_percent(body.discount_percent, "discount_percent")
        assert share is not None
        if not 0 < share <= cap:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "discount",
                    "message": f"a code takes off more than 0 % and at most {percent_text(cap)} %",
                },
            )
        now = deps.clock()
        if body.expires_at is not None and body.expires_at <= now:
            raise HTTPException(
                status_code=422, detail={"code": "expires_at", "message": "the end has passed"}
            )
        try:
            await _codes(deps).create_code(
                body.code, share, body.expires_at, body.max_uses, me.subject, body.reason, now
            )
        except CodeTakenError:
            raise HTTPException(
                status_code=409, detail={"code": "code_taken", "message": "this code exists"}
            ) from None
        row = next(r for r in await _codes(deps).codes() if r["code"] == body.code)
        return code_view(row, now)

    @app.post("/staff/codes/{code}/switch")
    async def switch_code(
        deps: D,
        me: SettingsChanger,
        code: Annotated[str, Path(pattern=r"^[A-Z0-9-]{3,32}$")],
        body: CodeSwitchBody,
    ) -> dict[str, Any]:
        """Switch a discount code on or off, with a reason; returns the code with its history of
        changes.
        """
        now = deps.clock()
        if not await _codes(deps).switch_code(code, body.on, me.subject, body.reason, now):
            raise HTTPException(status_code=404, detail="unknown code")
        row = next(r for r in await _codes(deps).codes() if r["code"] == code)
        return {**code_view(row, now), "changes": await _codes(deps).code_changes(code)}

    @app.get("/staff/codes/{code}")
    async def get_code(
        deps: D, me: SettingsReader, code: Annotated[str, Path(pattern=r"^[A-Z0-9-]{3,32}$")]
    ) -> dict[str, Any]:
        """One discount code: its terms, use and history of changes. 404 for an unknown one."""
        row = next((r for r in await _codes(deps).codes() if r["code"] == code), None)
        if row is None:
            raise HTTPException(status_code=404, detail="unknown code")
        return {**code_view(row, deps.clock()), "changes": await _codes(deps).code_changes(code)}
