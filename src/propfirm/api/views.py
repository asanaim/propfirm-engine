"""How records are shown in answers, and how refusals map to HTTP errors."""

from collections.abc import Sequence
from typing import Any

from fastapi import HTTPException
from fastapi.responses import JSONResponse

from propfirm.api.deps import REJECTIONS
from propfirm.customers.cases_store import CaseRecord, CaseRefused
from propfirm.customers.lifecycle_store import ProgressionRecord
from propfirm.customers.onboarding_store import OnboardingRecord, OnboardingStateError
from propfirm.customers.payout_store import PayoutRecord, PayoutRefused, Wallet
from propfirm.customers.payouts import Eligibility, eligibility_json
from propfirm.customers.pricing import discount_floor
from propfirm.customers.store import (
    AccountRecord,
    CifRecord,
    OrderRecord,
)
from propfirm.policy import (
    AddonsPolicy,
    CataloguePolicy,
    ProductPolicy,
    percent_text,
    rule_set_view,
)
from propfirm.rules.addons import addons_of, is_trial
from propfirm.rules.calendar import Calendar
from propfirm.service.gateway import Outcome
from propfirm.settings.overlay import (
    PageVersion,
    public_json,
)
from propfirm.settings.service import SettingsError
from propfirm.settings.store import ChangeStatus, Proposal
from propfirm.staff.model import TITLES, Access
from propfirm.staff.records import Grant, Member, StaffRefused

# --- views ----------------------------------------------------------------------------


def product_view(
    p: ProductPolicy,
    catalogue: CataloguePolicy | None = None,
    addons: AddonsPolicy | None = None,
) -> dict[str, Any]:
    """A product as the shop shows it; with `catalogue`, only the sizes on
    sale; with `addons`, the add-ons on sale with it (D-13.18)."""
    sizes = p.prices_cents if catalogue is None else catalogue.sizes(p)
    offered = [] if addons is None else addons.for_product(p.id)
    return {
        "id": p.id,
        "name": p.name,
        "profit_split_percent": percent_text(p.profit_split),
        # the ladder (section 1): None where the product has no payout rung
        "split_after_payouts": p.split_after_payouts or None,
        "split_percent_after_payouts": percent_text(p.split_after_payouts_value)
        if p.split_after_payouts_value is not None
        else None,
        "code_discount_max_percent": percent_text(p.code_discount_max),
        "repeat_discount_percent": [percent_text(d) for d in p.repeat_discounts],
        "retake_discount_percent": percent_text(p.retake_discount) if p.retake_discount else None,
        "code_free_sizes_cents": list(p.code_free_sizes),
        "fee_refund_with_payout": p.fee_refund_with_payout or None,
        "sizes": [{"size_cents": s, "price_cents": c} for s, c in sizes],
        "stages": [rule_set_view(r) for r in p.rule_sets],
        "addons": [
            {"id": o.id, "price_percent": percent_text(o.price)}
            for o in offered
            if addons is not None and o.id not in addons.off
        ],
    }


def calendar_view(calendar: Calendar, scheduled: set[str]) -> dict[str, Any]:
    return {
        "version": calendar.version,
        "month": calendar.month,
        "checked": calendar.checked,
        "events": [
            {
                "event_id": e.event.event_id,
                "title": e.title,
                "ts": e.event.ts,
                "local": e.local,
                "zone": e.zone,
                "scope": e.event.scope.value,
                "currency": e.event.currency,
                "source": e.source,
                "in_engine": e.event.event_id in scheduled,  # scheduled and not over
            }
            for e in calendar.events
        ],
        "unscheduled": [
            {"date": u.date, "title": u.title, "currency": u.currency, "source": u.source}
            for u in calendar.unscheduled
        ],
    }


def access_view(a: Access) -> dict[str, Any]:
    return {
        "source": a.source,
        "sid": a.sid,
        "kind": a.kind,
        "tier": None if a.tier is None else f"T{int(a.tier)}",
        "title": None if a.tier is None else TITLES[a.tier],
        "roles": sorted(a.roles),
        "sections": {s: f"T{int(lv)}" for s, lv in sorted(a.levels.items())},
        "powers": sorted(a.powers),
        "permissions": a.permissions(),
        "grants": list(a.grants),
    }


def member_view(m: Member, now: int) -> dict[str, Any]:
    return {
        "sid": m.sid,
        "subject": m.subject,
        "name": m.name,
        "email": m.email,
        "kind": m.kind,
        "team": m.team,
        "lead": m.lead,
        "mentor": m.mentor,
        "starts_at": m.starts_at,
        "ends_at": m.ends_at,
        "status": m.status if m.active(now) or m.status != "active" else "ended",
        "from_sid": m.from_sid,
        "to_sid": m.to_sid,
        "recommended_by": m.recommended_by,
    }


def grant_view(g: Grant, now: int) -> dict[str, Any]:
    return {
        "grt": g.grt,
        "sid": g.sid,
        "grant": g.grant,
        "value": f"T{g.value}" if g.grant in ("tier", "acting") else g.value,
        "starts_at": g.starts_at,
        "ends_at": g.ends_at,
        "status": g.state(now),
        "in_force": g.in_force(now),
        "requested_by": g.requested_by,
        "requested_at": g.requested_at,
        "reason": g.reason,
        "approved_by": g.approved_by,
        "approved_at": g.approved_at,
        "ended_by": g.ended_by,
        "ended_at": g.ended_at,
    }


STAFF_ERRORS = {
    "unknown": 404,
    "forbidden": 403,
    "own_access": 403,
    "four_eyes": 403,
    "invalid": 422,
    "exists": 409,
    "pending": 409,
    "not_allowed": 409,
    "training": 409,
}


def _staff_refused(exc: StaffRefused) -> HTTPException:
    return HTTPException(
        status_code=STAFF_ERRORS[exc.code], detail={"code": exc.code, "message": str(exc)}
    )


def change_view(status: ChangeStatus) -> dict[str, Any]:
    change = status.change
    kind, value = public_json(change.setting)
    return {
        "id": change.id,
        "kind": kind,
        "value": value,
        "author": change.author,
        "author_email": change.author_email,
        "reason": change.reason,
        "created_at": change.ts,
        "status": "pending" if status.applied_at is None else "applied",
        "applied_at": status.applied_at,
        "journal_seq": status.journal_seq,
        "approved_by": change.approved_by,
        "proposal_id": change.proposal_id,
    }


def page_view(p: PageVersion, *, body: bool) -> dict[str, Any]:
    out: dict[str, Any] = {
        "slug": p.slug,
        "version": p.version,
        "title": p.title,
        "published_at": p.published_at,
    }
    if body:
        out["body"] = p.body
    return out


def proposal_view(p: Proposal, now: int, expiry_ms: int) -> dict[str, Any]:
    kind, value = public_json(p.setting)
    status = p.decision or ("expired" if expiry_ms and now - p.ts > expiry_ms else "open")
    return {
        "id": p.id,
        "kind": kind,
        "value": value,
        "author": p.author,
        "author_email": p.author_email,
        "reason": p.reason,
        "created_at": p.ts,
        "expires_at": p.ts + expiry_ms if expiry_ms else None,
        "status": status,
        "decided_by": p.decided_by,
        "decision_reason": p.decision_reason,
        "decided_at": p.decided_at,
        "change_id": p.change_id,
    }


SETTINGS_ERRORS = {
    "unknown": 404,
    "engine_refused": 502,
    "four_eyes": 403,
    "owners_only": 403,
    "forbidden": 403,
    "not_maker": 403,
    "decided": 409,
    "expired": 409,
    "stale": 409,
}


def _settings_refused(exc: SettingsError) -> HTTPException:
    return HTTPException(
        status_code=SETTINGS_ERRORS.get(exc.code, 422),
        detail={"code": exc.code, "message": str(exc)},
    )


def cif_view(c: CifRecord) -> dict[str, Any]:
    return {
        "cif": c.cif,
        "email": c.email,
        "full_name": c.full_name,
        "date_of_birth": c.date_of_birth.isoformat(),
        "residence_country": c.residence_country,
        "status": c.status,
        "created_at": c.created_at,
    }


def _cashout_view(c: dict[str, Any]) -> dict[str, Any]:
    """A commission cash out as the partner sees it (D-15.59): no staff
    names, only the steps."""
    return {
        "cco": c["cco"],
        "amount_cents": c["amount_cents"],
        "requested_at": c["requested_at"],
        "status": c["status"],
        "waiting_for_second": c["proposal"] is not None,
        "history": [{"kind": e["kind"], "ts": e["ts"]} for e in c["history"]],
    }


def _staff_cashout_view(c: dict[str, Any]) -> dict[str, Any]:
    """A cash out for staff: the partner's CIF, the wallet, the open
    proposal and every step with who took it."""
    return {
        **_cashout_view(c),
        "cif": c["cif"],
        "wal": c["wal"],
        "proposal": c["proposal"],
        "history": c["history"],
    }


def order_view(o: OrderRecord) -> dict[str, Any]:
    return {
        "ord": o.ord,
        "cif": o.cif,
        "product_id": o.product_id,
        "size_cents": o.size_cents,
        "list_price_cents": o.list_price_cents,
        "discount_kind": o.discount_kind,
        "discount_percent": percent_text(o.discount),
        "discount_code": o.discount_code,
        "addons": list(addons_of(o.rsv_id)),  # D-13.18
        "trial": is_trial(o.rsv_id),  # D-13.17
        # what the add-ons cost: the price less the discounted list price
        "addon_cents": o.price_cents
        - (o.list_price_cents - discount_floor(o.list_price_cents, o.discount)),
        "price_cents": o.price_cents,
        "rsv_id": o.rsv_id,
        "status": o.status,
        "acc": o.acc,
        "failure": o.failure,
        "created_at": o.created_at,
        "paid_at": o.paid_at,
        "provisioned_at": o.provisioned_at,
    }


def account_record_view(a: AccountRecord) -> dict[str, Any]:
    return {
        "acc": a.acc,
        "ord": a.ord,
        "product_id": a.product_id,
        "rsv_id": a.rsv_id,
        "size_cents": a.size_cents,
        "stage": a.stage,
        "progression": a.progression,
        "onboarding": a.onboarding,
        "created_at": a.created_at,
    }


def progression_view(p: ProgressionRecord) -> dict[str, Any]:
    return {
        "prg": p.prg,
        "cif": p.cif,
        "ord": p.ord,
        "product_id": p.product_id,
        "size_cents": p.size_cents,
        "from_acc": p.from_acc,
        "from_stage": p.from_stage,
        "to_stage": p.to_stage,
        "status": p.status,
        "to_rsv_id": p.to_rsv_id,
        "to_acc": p.to_acc,
        "failure": p.failure,
        "passed_at": p.passed_at,
        "passed_seq": p.passed_seq,
        "decided_by": p.decided_by,
        "decided_at": p.decided_at,
        "created_at": p.created_at,
    }


def onboarding_view(o: OnboardingRecord) -> dict[str, Any]:
    return {
        "onb": o.onb,
        "cif": o.cif,
        "source": o.source,
        "prg": o.prg,
        "ord": o.ord,
        "product_id": o.product_id,
        "size_cents": o.size_cents,
        "rsv_id": o.rsv_id,
        "status": o.status,
        "kyc": o.kyc,
        "kyc_attempts": o.kyc_attempts,
        "acc": o.acc,
        "contract": o.contract,
        "failure": o.failure,
        "created_at": o.created_at,
    }


ONBOARDING_ERRORS = {
    "unknown": 404,
    "not_verifying": 409,
    "not_signing": 409,
    "not_in_review": 409,
    "open_case": 409,
    "attempts": 409,
    "not_signer": 403,
    "blocked": 403,
    "own_onboarding": 403,
    "four_eyes": 403,
    "other_text": 422,
    "name": 422,
}


def _onboarding_refused(exc: OnboardingStateError) -> HTTPException:
    return HTTPException(
        status_code=ONBOARDING_ERRORS[exc.code], detail={"code": exc.code, "message": str(exc)}
    )


def eligibility_view(e: Eligibility) -> dict[str, Any]:
    return eligibility_json(e)


def wallet_view(w: Wallet) -> dict[str, Any]:
    return {"wal": w.wal, "network": w.network, "address": w.address, "added_at": w.added_at}


def payout_view(p: PayoutRecord) -> dict[str, Any]:
    return {
        "po": p.po,
        "acc": p.acc,
        "cif": p.cif,
        "wal": p.wal,
        "requested_at": p.requested_at,
        "trader_amount_cents": p.trader_amount_cents,
        "debit_cents": p.debit_cents,
        "status": p.status,
        "approvals": p.approvals,
        "debited_at": p.debited_at,
        "paid_at": p.paid_at,
        "provider_ref": p.provider_ref,
        "failure": p.failure,
        "method_id": p.method_id,
        "charge_cents": p.charge_cents,
        "net_cents": p.net_cents,
        "currency": p.currency,
    }


PAYOUT_ERRORS = {
    "unknown": 404,
    "own_payout": 403,
    "mfa_required": 401,  # RFC 9470 step-up: sign in again with a second factor
    "reauth_required": 401,
    "not_allowed": 409,
    "pending": 409,
    "not_eligible": 409,
    "product": 409,
    "invalid": 422,
    "unknown_method": 422,  # D-14.25: withdrawal methods at request time
    "choose_method": 422,
    "method_unavailable": 409,
    "outside_limits": 409,
    "charge_too_high": 409,
}


def _payout_refused(exc: PayoutRefused) -> HTTPException:
    headers = None
    if exc.code in ("mfa_required", "reauth_required"):
        # RFC 9470: the portal signs the user in again (prompt, max_age)
        challenge = 'Bearer error="insufficient_user_authentication"'
        if exc.max_age_s is not None:
            challenge += f", max_age={exc.max_age_s}"
        headers = {"WWW-Authenticate": challenge}
    return HTTPException(
        status_code=PAYOUT_ERRORS[exc.code],
        detail={"code": exc.code, "message": str(exc)},
        headers=headers,
    )


def case_view(c: CaseRecord) -> dict[str, Any]:
    return {
        "cas": c.cas,
        "cif": c.cif,
        "opened_at": c.opened_at,
        "status": c.status,
        "severity": c.severity,
        "due_at": c.due_at,
        "assignee": c.assignee,
        "outcome": c.outcome,
        "proposed_by": c.proposed_by,
        "closed_at": c.closed_at,
    }


CASE_ERRORS = {
    "unknown": 404,
    "own_case": 403,
    "not_allowed": 409,
    "another_case_open": 409,
    "invalid": 422,
}


def _case_refused(exc: CaseRefused) -> HTTPException:
    return HTTPException(
        status_code=CASE_ERRORS[exc.code], detail={"code": exc.code, "message": str(exc)}
    )


def _answer(outcome: Outcome) -> JSONResponse:
    if outcome.seq is None:
        return JSONResponse({"entry_id": outcome.entry_id, "status": "pending"}, status_code=202)
    events: Sequence[Any] = outcome.events
    rejected = any(isinstance(e, dict) and e.get("type") in REJECTIONS for e in events)
    return JSONResponse(
        {
            "entry_id": outcome.entry_id,
            "seq": outcome.seq,
            "status": "rejected" if rejected else "done",
            "events": list(events),
        }
    )
