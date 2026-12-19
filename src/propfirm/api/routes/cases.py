"""Integrity, fraud and compliance cases."""

from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Query

from propfirm.api.bodies import (
    AlertBody,
    CaseDecisionBody,
    DecisionBody,
    NoteBody,
)
from propfirm.api.common import (
    CASE_STATUSES,
    CaseWorker,
    CasId,
    D,
    Me,
    Viewer,
    _cases,
    _forbidden,
    _need,
    _staff_access,
)
from propfirm.api.deps import Deps
from propfirm.api.views import (
    _case_refused,
    case_view,
)
from propfirm.customers.cases import needs_authorisation
from propfirm.customers.cases_store import CaseRecord, CaseRefused
from propfirm.customers.casework import Casework


async def case_step(deps: Deps, step: Callable[[Casework], Awaitable[CaseRecord]]) -> Any:
    try:
        return case_view(await step(_cases(deps)))
    except CaseRefused as exc:
        raise _case_refused(exc) from exc


def register(app: FastAPI) -> None:
    """Add these routes to `app` (`propfirm.api.app.create_app`)."""
    # --- employees: integrity, fraud and compliance cases --------------------------

    @app.post("/staff/cases", status_code=201)
    async def raise_alert(deps: D, me: CaseWorker, body: AlertBody) -> dict[str, Any]:
        """An employee's alert: joins the customer's case not closed, or opens one."""
        cif = await deps.customers.cif(body.cif)
        if cif is None:
            raise HTTPException(status_code=404, detail="unknown customer")
        if cif.subject == me.subject:
            raise _case_refused(CaseRefused("own_case", "nobody raises a case about themselves"))
        if body.acc is not None:
            account = await deps.customers.account(body.acc)
            if account is None or account.cif != body.cif:
                raise HTTPException(status_code=422, detail="not this customer's account")
        detail = {"reason": body.reason, "evidence": body.evidence, "by": me.subject}
        cas, alr = await _cases(deps).alert(
            body.cif,
            body.acc,
            f"staff:{me.subject}",
            body.kind,
            body.severity,
            detail,
            deps.clock(),
        )
        record = await _cases(deps).store.case(cas)
        assert record is not None
        return {**case_view(record), "alert": alr}

    @app.get("/staff/cases")
    async def list_cases(
        deps: D,
        me: Viewer,
        status: CASE_STATUSES | None = None,
        cif: Annotated[str | None, Query(pattern=r"^CIF[0-9]{8}$")] = None,
        overdue: bool = False,
        limit: Annotated[int, Query(ge=1, le=1_000)] = 200,
    ) -> list[dict[str, Any]]:
        """Cases by status or customer, soonest due first; `overdue`: past due, not closed."""
        found = await _cases(deps).store.cases(
            status, cif, deps.clock() if overdue else None, limit
        )
        return [case_view(c) for c in found]

    @app.get("/staff/cases/{cas}")
    async def get_case(deps: D, me: Viewer, cas: CasId) -> dict[str, Any]:
        """One risk case: its record, the alerts in it and its history. 404 for an unknown one."""
        store = _cases(deps).store
        record = await store.case(cas)
        if record is None:
            raise HTTPException(status_code=404, detail="unknown case")
        alerts = [
            {
                "alr": a.alr,
                "acc": a.acc,
                "source": a.source,
                "kind": a.kind,
                "severity": a.severity,
                "ts": a.ts,
                "detail": a.detail,
            }
            for a in await store.alerts(cas)
        ]
        history = [
            {"kind": e.kind, "ts": e.ts, "detail": dict(e.detail)} for e in await store.history(cas)
        ]
        return {**case_view(record), "alerts": alerts, "history": history}

    @app.post("/staff/cases/{cas}/assign")
    async def assign_case(deps: D, me: CaseWorker, cas: CasId) -> dict[str, Any]:
        """Take the case."""
        result: dict[str, Any] = await case_step(
            deps, lambda c: c.assign(cas, me.subject, deps.clock())
        )
        return result

    @app.post("/staff/cases/{cas}/notes")
    async def note_case(deps: D, me: CaseWorker, cas: CasId, body: NoteBody) -> dict[str, Any]:
        """Add a note to a risk case; kept in its history."""
        result: dict[str, Any] = await case_step(
            deps, lambda c: c.note(cas, me.subject, body.text, deps.clock())
        )
        return result

    @app.post("/staff/cases/{cas}/decide")
    async def decide_case(
        deps: D, me: CaseWorker, cas: CasId, body: CaseDecisionBody
    ) -> dict[str, Any]:
        """cleared or warning closes the case; actioned proposes actions that
        a second employee must confirm. Proposing a void or a profit removal
        is a pass: T2 or above."""
        actions = [a.model_dump(exclude_none=True) for a in body.actions]
        if needs_authorisation(actions):
            await _need(deps, me, "case.pass")
        result: dict[str, Any] = await case_step(
            deps,
            lambda c: c.decide(cas, me.subject, body.outcome, actions, body.reason, deps.clock()),
        )
        return result

    @app.post("/staff/cases/{cas}/confirm")
    async def confirm_case(deps: D, me: Me, cas: CasId, body: DecisionBody) -> dict[str, Any]:
        """The second employee confirms the proposed actions; they are carried
        out. A void or profit removal needs an admin (authorise); a customer
        block alone a T2 or above (confirm)."""
        # L15 (D-15.138): checked before the record is read
        first = await _staff_access(deps, me)
        if not (first.has("case.confirm") or first.has("case.authorise")):
            raise _forbidden("case.confirm")
        try:
            proposed = await _cases(deps).proposed(cas)
        except CaseRefused as exc:
            raise _case_refused(exc) from exc
        step = "authorise" if needs_authorisation(proposed) else "confirm"
        access = await _need(deps, me, f"case.{step}")
        tier = None if access.tier is None else int(access.tier)
        result: dict[str, Any] = await case_step(
            deps, lambda c: c.confirm(cas, me.subject, body.reason, deps.clock(), step, tier)
        )
        return result

    @app.post("/staff/cases/{cas}/reject")
    async def reject_case(
        deps: D, me: CaseWorker, cas: CasId, body: DecisionBody
    ) -> dict[str, Any]:
        """The second employee sends the proposed actions back."""
        result: dict[str, Any] = await case_step(
            deps, lambda c: c.reject(cas, me.subject, body.reason, deps.clock())
        )
        return result

    @app.post("/staff/cases/{cas}/reopen")
    async def reopen_case(
        deps: D, me: CaseWorker, cas: CasId, body: DecisionBody
    ) -> dict[str, Any]:
        """Reopen a closed case on new evidence (an appeal)."""
        result: dict[str, Any] = await case_step(
            deps, lambda c: c.reopen(cas, me.subject, body.reason, deps.clock())
        )
        return result
