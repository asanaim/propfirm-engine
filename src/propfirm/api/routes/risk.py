"""The risk desk: classes, exposure, liabilities, cohorts, clusters, scaling, corrections."""

from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Path, Query

from propfirm.api.bodies import (
    ClassBody,
    ClearBody,
    CorrectionBody,
)
from propfirm.api.common import (
    DAY_MS,
    Approver,
    CaseWorker,
    CorId,
    CorrectionApprover,
    D,
    Employee,
    SclId,
    SettingsReader,
    _coverage,
    _staff_access,
    _staff_policy,
    oversight,
)
from propfirm.api.deps import (
    Deps,
    Ident,
)
from propfirm.customers.classes import Classes
from propfirm.customers.classes import counts as class_counts
from propfirm.customers.clusters import Clusters
from propfirm.customers.cohorts import ClearRefused as CohortClearRefused
from propfirm.customers.cohorts import Cohorts
from propfirm.customers.cohorts import alarmed as cohort_alarmed
from propfirm.customers.cohorts import percent as cohort_percent
from propfirm.customers.corrections import CorrectionRefused, Corrections
from propfirm.customers.exposure import CLASSES_CUT
from propfirm.customers.exposure import percent_text as ratio_text
from propfirm.customers.liability import Claim
from propfirm.customers.reserve import (
    k_text,
    limits,
)
from propfirm.customers.scaling import Scaling, ScalingRefused
from propfirm.staff.model import Tier
from propfirm.staff.oversight import oversight_policy


def _corrections(deps: Deps) -> Corrections:
    if deps.corrections is None:
        raise HTTPException(status_code=503, detail="corrections not available")
    return deps.corrections


def _correction_refused(exc: CorrectionRefused) -> HTTPException:
    status = {"unknown": 404, "no_fills": 404, "no_price": 404, "own_account": 403}.get(
        exc.code, 409
    )
    return HTTPException(status_code=status, detail={"code": exc.code, "message": str(exc)})


def _scaling(deps: Deps) -> Scaling:
    if deps.scaling is None:
        raise HTTPException(status_code=503, detail="scaling not available")
    return deps.scaling


def _scaling_refused(exc: ScalingRefused) -> HTTPException:
    status = 404 if exc.code == "unknown" else 409
    return HTTPException(status_code=status, detail={"code": exc.code, "message": str(exc)})


def claim_view(c: Claim) -> dict[str, Any]:
    return {
        "acc": c.acc,
        "cif": c.cif,
        "product_id": c.product_id,
        "certain_cents": c.certain_cents,
        "open_cents": c.open_cents,
        "expected_cents": c.expected_cents,
        "total_cents": c.total_cents,
        "open_profit_cents": c.open_profit_cents,
    }


def _classes(deps: Deps) -> Classes:
    if deps.daily_classes is None:
        raise HTTPException(status_code=503, detail="classes are not configured")
    return deps.daily_classes


def _cohorts(deps: Deps) -> Cohorts:
    if deps.cohorts is None:
        raise HTTPException(status_code=503, detail="the cohort alarm is not configured")
    return deps.cohorts


def _clusters(deps: Deps) -> Clusters:
    if deps.clusters is None:
        raise HTTPException(status_code=503, detail="clusters are not configured")
    return deps.clusters


def register(app: FastAPI) -> None:
    """Add these routes to `app` (`propfirm.api.app.create_app`)."""

    @app.put("/staff/accounts/{acc}/class")
    async def set_class(deps: D, me: CaseWorker, acc: Ident, body: ClassBody) -> dict[str, Any]:
        """Set an account's trader class (D-14.5), with a reason; kept with
        who set it. Class C or D: every payout of the account is reviewed."""
        store = deps.classes
        if store is None:
            raise HTTPException(status_code=503, detail="classes not available")
        if await store.account(acc) is None:
            raise HTTPException(status_code=404, detail="unknown account")
        await store.set_account_class(acc, body.cls, body.reason, me.subject, deps.clock())
        found = await store.account_class(acc)
        assert found is not None
        return {"acc": acc, "class": found[0], "reason": found[1], "since": found[2]}

    @app.get("/staff/exposure")
    async def exposure_desk(deps: D, me: SettingsReader) -> dict[str, Any]:
        """Scenario liability per symbol and bloc against the free reserve,
        the lot cap cuts in force and their record (D-14.32)."""
        if deps.exposure is None:
            raise HTTPException(status_code=503, detail="the exposure desk is not configured")
        d = await deps.exposure.desk(deps.clock())
        return {
            "as_of": d.as_of,
            "free_reserve_cents": d.free_reserve_cents,
            "accounts": d.accounts,
            "unread": list(d.unread),
            "groups": [
                {
                    "kind": g.kind,
                    "name": g.name,
                    "scenario": g.worst.scenario.name,
                    "loss_cents": g.worst.loss_cents,
                    "limit_cents": g.limit_cents,
                    "ratio": None if g.ratio is None else ratio_text(g.ratio),
                    "level": level,
                }
                for g, level in zip(d.groups, d.levels, strict=True)
            ],
            "cuts": [
                {
                    "symbol": symbol,
                    "side": side,
                    "level": c.level,
                    "classes": list(CLASSES_CUT[c.level]),
                    "since": c.since,
                    "under_since": c.under_since,
                }
                for (symbol, side), c in sorted(d.cuts.items())
            ],
            "moves": await deps.exposure.moves(50),
        }

    @app.get("/staff/liabilities")
    async def liability_desk(deps: D, me: SettingsReader) -> dict[str, Any]:
        """What the firm owes or may owe traders (D-14.18): certain, open
        and expected, the largest single claim and the largest claims."""
        if deps.liabilities is None:
            raise HTTPException(status_code=503, detail="the liability desk is not configured")
        d = await deps.liabilities.desk(deps.clock())
        reserve: dict[str, Any] | None = None
        if (found := await _coverage(deps, d)) is not None:
            c, policy = found
            reserve = {
                "reserve_cents": c.reserve_cents,
                "certain_cents": c.certain_cents,
                "open_profit_cents": c.open_profit_cents,
                "expected_cents": c.expected_cents,
                "evaluations": c.evaluations,
                "largest_customer_cents": c.largest_customer_cents,
                "required_cents": c.required_cents,
                "k": k_text(c.k),
                "state": c.state,
                "releasable_cents": c.releasable_cents,
                "thresholds": {
                    "amber_below": k_text(policy.amber_below),
                    "red_below": k_text(policy.red_below),
                    "breach_below": k_text(policy.breach_below),
                    "release_above": k_text(policy.release_above),
                },
                "weights": {
                    "open": k_text(policy.open_weight),
                    "expected": k_text(policy.expected_weight),
                },
            }
        return {
            "as_of": d.as_of,
            "certain_cents": d.certain_cents,
            "payouts_certain_cents": d.payouts_certain_cents,
            "commissions_cents": d.commissions_cents,
            "open_cents": d.open_cents,
            "expected_cents": d.expected_cents,
            "total_cents": d.total_cents,
            "funded_accounts": d.funded_accounts,
            "largest": None if d.largest is None else claim_view(d.largest),
            "claims": [claim_view(c) for c in d.claims],
            "unread": list(d.unread),
            "open_profit_cents": d.open_profit_cents,
            "largest_customer_cents": d.largest_customer_cents,
            "reserve": reserve,
        }

    @app.get("/staff/classes")
    async def class_list(deps: D, me: CaseWorker) -> dict[str, Any]:
        """Every classed account's class in force (D-14.28), with counts;
        an account with no record is class B."""
        rows = await _classes(deps).current()
        return {"counts": class_counts(rows), "accounts": rows}

    @app.get("/staff/accounts/{acc}/class")
    async def class_history(deps: D, me: CaseWorker, acc: Ident) -> dict[str, Any]:
        """An account's class in force (B when none) and every change."""
        history = await _classes(deps).history(acc)
        return {"class": history[-1]["class"] if history else "B", "history": history}

    @app.get("/staff/accounts/{acc}/stale-fills")
    async def stale_fills(deps: D, me: CaseWorker, acc: Ident) -> list[dict[str, Any]]:
        """An account's stale fills, each with the reference quote it was
        measured against (D-14.36)."""
        if deps.stale is None:
            raise HTTPException(status_code=503, detail="the stale price check is not configured")
        return await deps.stale.of(acc)

    @app.get("/staff/customers/{cif}/sign-ins")
    async def customer_sign_ins(deps: D, me: CaseWorker, cif: Ident) -> dict[str, Any]:
        """A customer's recent sign ins (device hash, country, rough place)
        and when they were last asked to step up (D-14.35)."""
        if deps.sign_ins is None:
            raise HTTPException(status_code=503, detail="sign ins are not recorded")
        return {
            "step_up_since": await deps.sign_ins.step_up_since(cif),
            "sign_ins": await deps.sign_ins.of(cif),
        }

    @app.get("/staff/cohorts")
    async def cohort_list(deps: D, me: CaseWorker) -> dict[str, Any]:
        """Every cohort's results against its zero edge bound, and the
        alarms with their clears (D-14.33)."""
        c = _cohorts(deps)
        policy = await c.policy()
        return {
            "significance": cohort_percent(policy.significance),
            "min_resolved": policy.min_resolved,
            "cohorts": [
                {
                    "kind": t.kind,
                    "key": t.key,
                    "product_id": t.product_id,
                    "resolved": t.resolved,
                    "passed": t.passed,
                    "rate": cohort_percent(t.rate),
                    "bound": cohort_percent(t.bound),
                    "above": t.rate > t.bound,
                    "alarmed": cohort_alarmed(t, policy.significance, policy.min_resolved),
                }
                for t in await c.tallies()
            ],
            "alarms": await c.alarms(),
        }

    @app.post("/staff/cohorts/{alarm}/clear")
    async def cohort_clear(deps: D, me: CaseWorker, alarm: int, body: ClearBody) -> dict[str, Any]:
        """Ask to clear an alarm, or confirm another person's request: once
        confirmed, the cohort's payouts and the affiliate's commission
        resume (D-14.33)."""
        try:
            status = await _cohorts(deps).clear(alarm, me.subject, body.reason, deps.clock())
        except CohortClearRefused as exc:
            if exc.code == "same_person":
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "same_person",
                        "message": "a second person confirms the clear",
                    },
                ) from exc
            raise HTTPException(status_code=404, detail="no open alarm by that number") from exc
        return {"alarm": alarm, "status": status}

    @app.get("/staff/clusters")
    async def cluster_list(deps: D, me: CaseWorker) -> list[dict[str, Any]]:
        """Customers linked as one person (D-14.27), largest first."""
        return await _clusters(deps).clusters()

    @app.get("/staff/customers/{cif}/cluster")
    async def customer_cluster(
        deps: D, me: CaseWorker, cif: Annotated[str, Path(pattern=r"^CIF[0-9]{8}$")]
    ) -> dict[str, Any]:
        """The identity cluster a customer belongs to: its members and the links that join them
        (shared device, payment, address, ...); the customer alone when in none.
        """
        found = await _clusters(deps).cluster_of(cif)
        if found is None:
            return {"cluster": None, "members": [cif], "links": []}
        return found

    @app.get("/staff/scaling")
    async def list_scaling(deps: D, me: Approver) -> list[dict[str, Any]]:
        """Scaling steps, newest first: proposed by the daily job, applied
        or rejected by staff (D-14.8)."""
        return await _scaling(deps).recent()

    @app.post("/staff/scaling/run")
    async def run_scaling(deps: D, me: Approver) -> dict[str, Any]:
        """Run the scaling check now, instead of waiting for the hourly run."""
        return {"proposed": await _scaling(deps).run(deps.clock(), every_ms=0)}

    @app.post("/staff/scaling/{scl}/approve")
    async def approve_scaling(deps: D, me: Approver, scl: SclId) -> dict[str, Any]:
        """Approve a funded account's scaling (a larger balance). Refused (409) while the reserve
        cover is thin and scaling is frozen (D-14.23).
        """
        if deps.reserve is not None and limits(await deps.reserve.state()).scaling_frozen:
            raise HTTPException(  # D-14.23
                status_code=409,
                detail={
                    "code": "scaling_frozen",
                    "message": "scaling is frozen: reserve cover is thin",
                },
            )
        try:
            return await _scaling(deps).approve(scl, me.subject, deps.clock())
        except ScalingRefused as exc:
            raise _scaling_refused(exc) from exc

    @app.post("/staff/scaling/{scl}/reject")
    async def reject_scaling(deps: D, me: Approver, scl: SclId) -> dict[str, Any]:
        """Reject a funded account's scaling; the account keeps its balance."""
        try:
            return await _scaling(deps).reject(scl, me.subject, deps.clock())
        except ScalingRefused as exc:
            raise _scaling_refused(exc) from exc

    @app.get("/staff/corrections")
    async def list_corrections(deps: D, me: CaseWorker) -> list[dict[str, Any]]:
        """Trade corrections proposed by staff, newest first (at most 100), with their state."""
        return await _corrections(deps).recent()

    @app.get("/staff/corrections/suspects")
    async def suspect_prices(
        deps: D,
        me: CaseWorker,
        hours: Annotated[int, Query(ge=1, le=24 * 31)] = 72,
        min_basis_points: Annotated[int, Query(ge=1, le=10_000)] = 20,
    ) -> list[dict[str, Any]]:
        """Spikes in the stored prices (a move out and straight back), newest
        first, with the fills each caused: candidates for a correction."""
        since = deps.clock() - hours * 3_600_000
        return await _corrections(deps).suspects(since, min_basis_points)

    @app.get("/staff/corrections/preview")
    async def preview_correction(
        deps: D,
        me: CaseWorker,
        symbol: Annotated[str, Query(min_length=3, max_length=20)],
        price_seq: Annotated[int, Query(ge=1)],
        good_price: Annotated[int, Query(ge=1)],
    ) -> dict[str, Any]:
        """What a correction would do, before it is proposed."""
        try:
            update, items = await _corrections(deps).preview(symbol, price_seq, good_price)
        except CorrectionRefused as exc:
            raise _correction_refused(exc) from exc
        return {
            "bad_price": update.price,
            "price_ts": update.receive_ts,
            "items": [i.view() for i in items],
        }

    @app.post("/staff/corrections", status_code=201)
    async def propose_correction(deps: D, me: CaseWorker, body: CorrectionBody) -> dict[str, Any]:
        """Flag an applied price as bad (D-14.4); a second person approves."""
        try:
            return await _corrections(deps).propose(
                body.symbol, body.price_seq, body.good_price, body.reason, me.subject, deps.clock()
            )
        except CorrectionRefused as exc:
            raise _correction_refused(exc) from exc

    @app.get("/staff/corrections/{cor}")
    async def get_correction(deps: D, me: CaseWorker, cor: CorId) -> dict[str, Any]:
        """One trade correction: what it changes, who proposed it, its state. 404 for an unknown
        one.
        """
        found = await _corrections(deps).get(cor)
        if found is None:
            raise HTTPException(status_code=404, detail="unknown correction")
        return found

    @app.post("/staff/corrections/{cor}/approve")
    async def approve_correction(deps: D, me: CorrectionApprover, cor: CorId) -> dict[str, Any]:
        """The second person: the balances are corrected and the accounts the
        bad price breached reinstated."""
        try:
            return await _corrections(deps).approve(cor, me.subject, deps.clock())
        except CorrectionRefused as exc:
            raise _correction_refused(exc) from exc

    @app.post("/staff/corrections/{cor}/reject")
    async def reject_correction(deps: D, me: CaseWorker, cor: CorId) -> dict[str, Any]:
        """Reject a proposed trade correction; nothing in the account changes."""
        try:
            return await _corrections(deps).reject(cor, me.subject, deps.clock())
        except CorrectionRefused as exc:
            raise _correction_refused(exc) from exc

    @app.get("/staff/reports/anomalies")
    async def anomaly_report(
        deps: D, me: Employee, days: Annotated[int, Query(ge=1, le=90)] = 7
    ) -> dict[str, Any]:
        """Approvals out of office hours and repeated maker-checker pairs
        (admins and owners; weekly by default)."""
        access = await _staff_access(deps, me)
        if access.tier is None or access.tier < Tier.ADMIN:
            raise HTTPException(status_code=403, detail="admins and owners read the report")
        policy = oversight_policy(await _staff_policy(deps))
        return await oversight(deps).anomalies(deps.clock() - days * DAY_MS, policy)
