"""The staff directory, the staff page, training, screening and the audit trail."""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Path, Query

from propfirm.api.auth import Principal
from propfirm.api.bodies import (
    ApprenticeProposalBody,
    CaseDecisionBody,
    DecisionBody,
    GraduateBody,
    GrantBody,
    MemberBody,
    MessageBody,
    MoveBody,
    NoteBody,
    PushOffBody,
    PushOnBody,
    ReviewBody,
    ScreeningCheckBody,
    ScreeningDecisionBody,
    TodoNoteBody,
    TrainingBody,
)
from propfirm.api.common import (
    D,
    DirectoryReader,
    Employee,
    Me,
    Staff,
    Viewer,
    _access,
    _actor,
    _cases,
    _forbidden,
    _need,
    _staff_access,
    _staff_policy,
    _step_up,
    build_todo,
    oversight,
    training_view,
)
from propfirm.api.deps import Deps
from propfirm.api.views import (
    _case_refused,
    _staff_refused,
    access_view,
    grant_view,
    member_view,
)
from propfirm.customers import webpush
from propfirm.customers.cases import needs_authorisation
from propfirm.customers.cases_store import CaseRefused
from propfirm.customers.push import PushRefused
from propfirm.staff.cutoff import Cutoffs, IdentityError, cutoff_view
from propfirm.staff.desk import (
    ApprenticeDesk,
    DeskError,
    StaffDesk,
    apprentice_proposal_view,
    message_view,
    notification_view,
)
from propfirm.staff.directory import Directory
from propfirm.staff.model import Access, Tier
from propfirm.staff.records import StaffRefused, access_of
from propfirm.staff.screening import Screening
from propfirm.staff.screening import checks as screening_checks
from propfirm.staff.training import member_training

# --- the staff directory (back office 5a) -----------------------------------------


def directory(deps: Deps) -> Directory:
    if deps.staff is None:
        raise HTTPException(status_code=503, detail="the staff directory is not available")
    return deps.staff


async def staff_step(step: Callable[[], Awaitable[Any]]) -> Any:
    try:
        return await step()
    except StaffRefused as exc:
        raise _staff_refused(exc) from exc


SidPath = Annotated[str, Path(pattern=r"^(STF|APP)[0-9]{8}$")]


GrtPath = Annotated[str, Path(pattern=r"^GRT[0-9]{8}$")]


# --- the staff page (back office 5b) ----------------------------------------------


def desk(deps: Deps) -> StaffDesk:
    if deps.desk is None:
        raise HTTPException(status_code=503, detail="the staff page is not available")
    return deps.desk


def desk_refused(exc: DeskError) -> HTTPException:
    status = 404 if str(exc).startswith("unknown") else 422
    return HTTPException(status_code=status, detail={"code": "refused", "message": str(exc)})


RefPath = Annotated[str, Path(pattern=r"^(CAS|PO|ONB|PRG|ACC|CIF|GRT|STF|APP)[0-9]{8}$")]


# --- leavers' logins (5d) ---------------------------------------------------------


def cutoffs(deps: Deps) -> Cutoffs:
    if deps.cutoffs is None:
        raise HTTPException(status_code=503, detail="cut-offs are not available")
    return deps.cutoffs


async def cutoff_limits(deps: Deps) -> tuple[int, int]:
    staff = await _staff_policy(deps)
    return staff.leaver_cutoff_alert_minutes * 60_000, staff.leaver_cutoff_max_hours * 3_600_000


# --- pre-employment screening [7 Nov 2026] --------------------------------------------


def screening_view(sid: str, sc: Screening) -> dict[str, Any]:
    return {
        "sid": sid,
        "status": sc.status,
        "valid_until": sc.valid_until,
        "missing": list(sc.missing),
        "checks": [
            {
                "id": c.id,
                "title": c.title,
                "text": c.text,
                "result": None if c.id not in sc.round else sc.round[c.id].result,
                "reference": None if c.id not in sc.round else sc.round[c.id].reference,
                "recorded_by": None if c.id not in sc.round else sc.round[c.id].recorded_by,
                "recorded_at": None if c.id not in sc.round else sc.round[c.id].ts,
            }
            for c in screening_checks()
        ],
        "last_decision": None
        if sc.last_decision is None
        else {
            "decision": sc.last_decision.decision,
            "note": sc.last_decision.note,
            "decided_by": sc.last_decision.decided_by,
            "ts": sc.last_decision.ts,
            "valid_until": sc.last_decision.valid_until,
        },
    }


def apprentices(deps: Deps) -> ApprenticeDesk:
    if deps.apprentices is None:
        raise HTTPException(status_code=503, detail="apprentice proposals are not available")
    return deps.apprentices


async def mentor_of(deps: Deps, me: Principal, pid: int) -> tuple[Access, Any]:
    access = await _staff_access(deps, me)
    prop = await apprentices(deps).proposal(pid)
    if prop is None:
        raise HTTPException(status_code=404, detail="unknown proposal")
    admin = access.tier is not None and access.tier >= Tier.ADMIN
    if access.sid != prop.mentor and not admin:
        raise HTTPException(status_code=403, detail="the apprentice's mentor decides")
    if prop.decision is not None:
        raise HTTPException(status_code=409, detail=f"proposal {pid} is {prop.decision}")
    return access, prop


def register(app: FastAPI) -> None:
    """Add these routes to `app` (`propfirm.api.app.create_app`)."""

    @app.get("/staff/me")
    async def staff_me(deps: D, me: Employee) -> dict[str, Any]:
        """My staff page: who I am, my access and every grant, my to-do
        list, duties and open notifications, and what waits for my approval."""
        now = deps.clock()
        access = await _access(deps, me)
        out: dict[str, Any] = {"access": access_view(access), "member": None, "grants": []}
        out["todo"] = await build_todo(deps, me, access)
        out["training"] = await training_view(deps, access, deps.clock())
        out["duties"] = await deps.desk.duties_view(access) if deps.desk is not None else []
        out["notifications"] = (
            [notification_view(n) for n in await deps.desk.notifications(access, limit=50)]
            if deps.desk is not None
            else []
        )
        if deps.staff is None:
            return {**out, "awaiting_approval": [], "graduations": []}
        actor = _actor(me)
        async with deps.staff.store.read() as ops:
            member = await ops.member_by_subject(me.subject)
            if member is not None:
                out["member"] = member_view(member, now)
                out["grants"] = [grant_view(g, now) for g in await ops.grants_of(member.sid)]
        out["awaiting_approval"] = [
            grant_view(g, now) for g in await deps.staff.awaiting(actor, now)
        ]
        out["graduations"] = [member_view(m, now) for m in await deps.staff.graduations(actor, now)]
        return out

    @app.get("/staff/members")
    async def staff_members(
        deps: D,
        me: DirectoryReader,
        status: Literal["active", "left", "graduated"] | None = None,
    ) -> list[dict[str, Any]]:
        """The staff directory: members, their team, lead and status (active, left or graduated)."""
        now = deps.clock()
        async with directory(deps).store.read() as ops:
            return [member_view(m, now) for m in await ops.members(status)]

    @app.get("/staff/members/{sid}")
    async def staff_member(
        deps: D, me: Employee, sid: Annotated[str, Path(pattern=r"^(STF|APP)[0-9]{8}$")]
    ) -> dict[str, Any]:
        """One member with grants and history: the directory, or oneself."""
        access = await _access(deps, me)
        if access.sid != sid and not access.has("staff.directory"):
            raise _forbidden("staff.directory")
        now = deps.clock()
        async with directory(deps).store.read() as ops:
            member = await ops.member(sid)
            if member is None:
                raise HTTPException(status_code=404, detail="unknown member")
            grants = await ops.grants_of(sid)
            history = await ops.member_history(sid)
            passes = await ops.training(sid)
        staff = (await directory(deps).policy_now()).staff
        sections = member_training(
            passes,
            [(g.grant, g.value, g.in_force(now), g.status == "requested") for g in grants],
            now,
            staff.training_valid_months,
        )
        return {
            **member_view(member, now),
            "grants": [grant_view(g, now) for g in grants],
            "history": [{"kind": e.kind, "ts": e.ts, "detail": dict(e.detail)} for e in history],
            # the training gate (5c): each section's course, for the Office's
            # "Record a pass" and before approving a level there
            "training_gate": staff.training_gate,
            "training": [asdict(t) for t in sections],
        }

    @app.post("/staff/members", status_code=201)
    async def add_member(deps: D, me: Employee, body: MemberBody) -> dict[str, Any]:
        """A joiner (T3 or above)."""
        now = deps.clock()
        staff = directory(deps)
        member, grants = await staff_step(
            lambda: staff.join(
                _actor(me),
                subject=body.subject,
                name=body.name,
                email=body.email,
                kind=body.kind,
                team=body.team,
                lead=body.lead,
                mentor=body.mentor,
                ends_at=body.ends_at,
                tier=body.tier,
                roles=body.roles,
                reason=body.reason,
                now=now,
                sections=dict(body.sections.items()),
            )
        )
        return {**member_view(member, now), "grants": [grant_view(g, now) for g in grants]}

    @app.post("/staff/members/{sid}/move")
    async def move_member(deps: D, me: Employee, sid: SidPath, body: MoveBody) -> dict[str, Any]:
        """Move a staff member to another team or lead, with a reason."""
        now, staff = deps.clock(), directory(deps)
        member = await staff_step(
            lambda: staff.move(_actor(me), sid, body.team, body.lead, body.reason, now)
        )
        return member_view(member, now)

    @app.post("/staff/members/{sid}/leave")
    async def leave_member(
        deps: D, me: Employee, sid: SidPath, body: DecisionBody
    ) -> dict[str, Any]:
        """A leaver: access ends now, and every grant with it; the login is
        disabled at Keycloak and its sessions ended (`GET /staff/cutoffs`)."""
        now, staff = deps.clock(), directory(deps)
        member = await staff_step(lambda: staff.leave(_actor(me), sid, body.reason, now))
        if deps.cutoffs is not None:  # the login now, not at the next round
            try:
                await deps.cutoffs.advance(now)
            except Exception:  # the background round retries
                logging.getLogger(__name__).exception("leaver cut-off at once failed")
        return member_view(member, now)

    @app.post("/staff/members/{sid}/recommend")
    async def recommend_member(
        deps: D, me: Employee, sid: SidPath, body: DecisionBody
    ) -> dict[str, Any]:
        """The mentor recommends the apprentice for graduation."""
        now, staff = deps.clock(), directory(deps)
        member = await staff_step(lambda: staff.recommend(_actor(me), sid, body.reason, now))
        return member_view(member, now)

    @app.post("/staff/members/{sid}/graduate", status_code=201)
    async def graduate_member(
        deps: D, me: Employee, sid: SidPath, body: GraduateBody
    ) -> dict[str, Any]:
        """An admin approves a recommended apprentice: a new T1 staff member
        on its own login (an approval: step-up)."""
        await _step_up(deps, me)
        now, staff = deps.clock(), directory(deps)
        member = await staff_step(
            lambda: staff.graduate(_actor(me), sid, body.subject, body.email, body.reason, now)
        )
        return member_view(member, now)

    @app.get("/staff/grants")
    async def staff_grants(
        deps: D,
        me: DirectoryReader,
        status: Literal["requested", "approved", "denied", "cancelled", "revoked", "superseded"]
        | None = "requested",
    ) -> list[dict[str, Any]]:
        """Access grants, requested ones by default, or of the status given."""
        now = deps.clock()
        async with directory(deps).store.read() as ops:
            return [grant_view(g, now) for g in await ops.grants(status)]

    @app.post("/staff/grants", status_code=201)
    async def request_grant(deps: D, me: Employee, body: GrantBody) -> dict[str, Any]:
        """Ask for a tier, role, admin power or acting cover for someone else."""
        now, staff = deps.clock(), directory(deps)
        grant = await staff_step(
            lambda: staff.request(
                _actor(me),
                body.sid,
                body.grant,
                body.value,
                body.starts_at,
                body.ends_at,
                body.reason,
                now,
            )
        )
        return grant_view(grant, now)

    @app.post("/staff/grants/{grt}/approve")
    async def approve_grant(
        deps: D, me: Employee, grt: GrtPath, body: DecisionBody
    ) -> dict[str, Any]:
        """Approve an access grant, with a reason; needs a fresh second-factor sign-in."""
        await _step_up(deps, me)
        now, staff = deps.clock(), directory(deps)
        grant = await staff_step(lambda: staff.approve(_actor(me), grt, body.reason, now))
        return grant_view(grant, now)

    @app.post("/staff/grants/{grt}/deny")
    async def deny_grant(deps: D, me: Employee, grt: GrtPath, body: DecisionBody) -> dict[str, Any]:
        """Deny an access grant, with a reason."""
        now, staff = deps.clock(), directory(deps)
        grant = await staff_step(lambda: staff.deny(_actor(me), grt, body.reason, now))
        return grant_view(grant, now)

    @app.post("/staff/grants/{grt}/cancel")
    async def cancel_grant(
        deps: D, me: Employee, grt: GrtPath, body: DecisionBody
    ) -> dict[str, Any]:
        """Cancel an access grant one requested, with a reason."""
        now, staff = deps.clock(), directory(deps)
        grant = await staff_step(lambda: staff.cancel(_actor(me), grt, body.reason, now))
        return grant_view(grant, now)

    @app.post("/staff/grants/{grt}/revoke")
    async def revoke_grant(
        deps: D, me: Employee, grt: GrtPath, body: DecisionBody
    ) -> dict[str, Any]:
        """Revoke an approved access grant, with a reason."""
        now, staff = deps.clock(), directory(deps)
        grant = await staff_step(lambda: staff.revoke(_actor(me), grt, body.reason, now))
        return grant_view(grant, now)

    @app.get("/staff/me/todo")
    async def my_todo(deps: D, me: Employee) -> list[dict[str, Any]]:
        """My work list: the queues I may work, with how many wait in each."""
        return await build_todo(deps, me, await _staff_access(deps, me))

    @app.post("/staff/me/duties/{sheet}/ack")
    async def acknowledge_duties(
        deps: D, me: Employee, sheet: Annotated[str, Path(pattern=r"^[a-z]{2,20}$")]
    ) -> dict[str, Any]:
        """I have read the version in force of one of my duty sheets."""
        access = await _staff_access(deps, me)
        try:
            version = await desk(deps).acknowledge(access, sheet, deps.clock())
        except DeskError as exc:
            raise desk_refused(exc) from exc
        return {"sheet": sheet, "version": version}

    @app.post("/staff/me/notes", status_code=201)
    async def add_note(deps: D, me: Employee, body: TodoNoteBody) -> dict[str, Any]:
        """A note of my own on my to-do list, optionally with a due time."""
        if deps.staff is None:
            raise HTTPException(status_code=404, detail="no staff directory on this server")
        now = deps.clock()
        if body.due_at is not None and body.due_at <= now:
            raise HTTPException(status_code=422, detail="due_at must be in the future")
        async with deps.staff.store.read() as ops:
            note_id = await ops.add_note(me.subject, body.text, body.due_at, now)
        return {"id": note_id, "text": body.text, "due_at": body.due_at, "ts": now}

    @app.post("/staff/me/notes/{note_id}/done")
    async def finish_note(
        deps: D, me: Employee, note_id: Annotated[int, Path(ge=1)]
    ) -> dict[str, Any]:
        """Tick off one of my notes (it stays on record)."""
        if deps.staff is None:
            raise HTTPException(status_code=404, detail="no staff directory on this server")
        async with deps.staff.store.read() as ops:
            if not await ops.finish_note(me.subject, note_id, deps.clock()):
                raise HTTPException(status_code=404, detail="no such open note of yours")
        return {"id": note_id, "done": True}

    @app.get("/staff/notifications")
    async def my_notifications(
        deps: D,
        me: Employee,
        include_done: Annotated[bool, Query(alias="all")] = False,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
    ) -> list[dict[str, Any]]:
        """Notifications reaching me now (by my permissions, or to me):
        open and not acknowledged, or every one with `all`."""
        access = await _staff_access(deps, me)
        found = await desk(deps).notifications(access, include_done=include_done, limit=limit)
        return [notification_view(n) for n in found]

    @app.get("/staff/push")
    async def my_staff_push(deps: D, me: Employee) -> dict[str, Any]:
        """The key a browser turns the Office's notifications on with (null
        while push is off), and in how many of my browsers they are on
        (AC12, D-15.43). Only a login in the staff directory gets pushes:
        one known only by its sign-in role is never offered them."""
        if deps.staff_push is None:
            return {"key": None, "browsers": 0}
        if (await _staff_access(deps, me)).source != "directory":
            return {"key": None, "browsers": await deps.staff_push.store.count(me.subject)}
        return {
            "key": await deps.staff_push.public_key(),
            "browsers": await deps.staff_push.store.count(me.subject),
        }

    @app.post("/staff/push", status_code=201)
    async def staff_push_on(deps: D, me: Employee, body: PushOnBody) -> dict[str, Any]:
        """Turn the Office's notifications on in this browser: its push
        address and keys, as the browser gave them."""
        if deps.staff_push is None or await deps.staff_push.public_key() is None:
            raise HTTPException(
                status_code=409,
                detail={"code": "push_off", "message": "browser notifications are not on yet"},
            )
        if (await _staff_access(deps, me)).source != "directory":
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "not_in_directory",
                    "message": "browser notifications reach logins in the staff directory only",
                },
            )
        try:
            await deps.staff_push.store.subscribe(
                me.subject,
                webpush.Subscription(body.endpoint, body.p256dh, body.auth),
                deps.clock(),
            )
        except webpush.PushError as exc:
            raise HTTPException(
                status_code=422, detail={"code": "bad_subscription", "message": str(exc)}
            ) from exc
        except PushRefused as exc:
            raise HTTPException(
                status_code=409, detail={"code": exc.code, "message": str(exc)}
            ) from exc
        return {"on": True, "browsers": await deps.staff_push.store.count(me.subject)}

    @app.post("/staff/push/off")
    async def staff_push_off(deps: D, me: Employee, body: PushOffBody) -> dict[str, Any]:
        """Turn the Office's notifications off in one browser (no error if
        they were off)."""
        if deps.staff_push is None:
            return {"on": False, "browsers": 0}
        await deps.staff_push.store.end(me.subject, body.endpoint, deps.clock())
        return {"on": False, "browsers": await deps.staff_push.store.count(me.subject)}

    @app.post("/staff/notifications/{notification}/ack")
    async def acknowledge_notification(
        deps: D, me: Employee, notification: Annotated[int, Path(ge=1)]
    ) -> dict[str, Any]:
        """Acknowledge one of my staff notifications."""
        access = await _staff_access(deps, me)
        try:
            await desk(deps).acknowledge_notification(access, notification, deps.clock())
        except DeskError as exc:
            raise desk_refused(exc) from exc
        return {"id": notification, "acknowledged": True}

    @app.get("/staff/threads")
    async def threads(deps: D, me: Viewer) -> list[dict[str, Any]]:
        """The records discussed most recently."""
        return await desk(deps).threads()

    @app.get("/staff/threads/{ref}")
    async def thread(deps: D, me: Viewer, ref: RefPath) -> list[dict[str, Any]]:
        """Staff messages about a record (an order, an account, a case, ...), oldest first."""
        return [message_view(m) for m in await desk(deps).thread(ref)]

    @app.post("/staff/threads/{ref}", status_code=201)
    async def post_message(deps: D, me: Staff, ref: RefPath, body: MessageBody) -> dict[str, Any]:
        """An internal message on one record (never sent outside)."""
        access = await _staff_access(deps, me)
        try:
            message = await desk(deps).post(access, ref, body.body, deps.clock())
        except DeskError as exc:
            raise desk_refused(exc) from exc
        return message_view(message)

    @app.get("/staff/cutoffs")
    async def staff_cutoffs(deps: D, me: DirectoryReader) -> list[dict[str, Any]]:
        """Every ended login: pending, late (past the alert time), overdue
        (past the hard limit) or done, and how."""
        alert, hard = await cutoff_limits(deps)
        now = deps.clock()
        return [cutoff_view(c, now, alert, hard) for c in await cutoffs(deps).all()]

    @app.post("/staff/cutoffs/{sid}/done")
    async def confirm_cutoff(
        deps: D,
        me: Employee,
        sid: Annotated[str, Path(pattern=r"^(STF|APP)[0-9]{8}$")],
        body: DecisionBody,
    ) -> dict[str, Any]:
        """Confirm a login disabled by hand at Keycloak (T3 or above)."""
        await _need(deps, me, "staff.manage")
        try:
            found = await cutoffs(deps).confirm(sid, me.subject, deps.clock())
        except IdentityError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        alert, hard = await cutoff_limits(deps)
        return cutoff_view(found, deps.clock(), alert, hard)

    # --- apprentices and training (5c) ------------------------------------------------

    @app.post("/staff/members/{sid}/training", status_code=201)
    async def record_training(
        deps: D,
        me: Employee,
        sid: Annotated[str, Path(pattern=r"^(STF|APP)[0-9]{8}$")],
        body: TrainingBody,
    ) -> dict[str, Any]:
        """A pass of a section's course, recorded by an assessor (T2 or above
        in that section, or an admin; never the trainee)."""
        now, staff = deps.clock(), directory(deps)
        passed = await staff_step(
            lambda: staff.record_training(_actor(me), sid, body.section, body.note, now)
        )
        return {
            "sid": passed.sid,
            "section": passed.section,
            "course": passed.course,
            "version": passed.version,
            "passed_at": passed.passed_at,
            "assessor": passed.assessor,
        }

    @app.get("/staff/members/{sid}/screening")
    async def get_screening(
        deps: D, me: Employee, sid: Annotated[str, Path(pattern=r"^(STF|APP)[0-9]{8}$")]
    ) -> dict[str, Any]:
        """Restricted: T3 and above (or the person)."""
        staff = directory(deps)
        sc = await staff_step(lambda: staff.screening(_actor(me), sid, deps.clock()))
        return screening_view(sid, sc)

    @app.post("/staff/members/{sid}/screening/checks", status_code=201)
    async def record_screening_check(
        deps: D,
        me: Employee,
        sid: Annotated[str, Path(pattern=r"^(STF|APP)[0-9]{8}$")],
        body: ScreeningCheckBody,
    ) -> dict[str, Any]:
        """One check, recorded by a lead (T3) or above; never the person."""
        staff, now = directory(deps), deps.clock()
        await staff_step(
            lambda: staff.record_check(
                _actor(me), sid, body.check, body.result, body.reference, now
            )
        )
        return screening_view(sid, await staff_step(lambda: staff.screening(_actor(me), sid, now)))

    @app.post("/staff/members/{sid}/screening/decide")
    async def decide_screening(
        deps: D,
        me: Employee,
        sid: Annotated[str, Path(pattern=r"^(STF|APP)[0-9]{8}$")],
        body: ScreeningDecisionBody,
    ) -> dict[str, Any]:
        """An admin (T4) approves (every check passed) or rejects the round;
        never a recorder of it, never the person. A fresh second factor."""
        await _step_up(deps, me)
        staff, now = directory(deps), deps.clock()
        await staff_step(
            lambda: staff.decide_screening(_actor(me), sid, body.decision, body.note, now)
        )
        return screening_view(sid, await staff_step(lambda: staff.screening(_actor(me), sid, now)))

    @app.post("/staff/apprentice/proposals", status_code=201)
    async def apprentice_propose(
        deps: D, me: Employee, body: ApprenticeProposalBody
    ) -> dict[str, Any]:
        """An apprentice proposes; their mentor's approval carries it out."""
        access = await _need(deps, me, "apprentice.propose")
        model = NoteBody if body.action == "case.note" else CaseDecisionBody
        try:
            checked = model.model_validate(body.body).model_dump(exclude_none=True)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"body: {exc}") from exc
        async with directory(deps).store.read() as ops:
            member = await ops.member_by_subject(me.subject)
        if member is None or member.mentor is None:
            raise HTTPException(status_code=403, detail="only an apprentice with a mentor")
        try:
            prop = await apprentices(deps).propose(
                access, member.mentor, body.action, body.target, checked, deps.clock()
            )
        except DeskError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return apprentice_proposal_view(prop)

    @app.get("/staff/apprentice/proposals")
    async def apprentice_proposals(deps: D, me: Employee) -> list[dict[str, Any]]:
        """An apprentice's own; a mentor's mentees'; every one for admins."""
        access = await _staff_access(deps, me)
        desk_ = apprentices(deps)
        if access.kind == "apprentice":
            found = await desk_.proposals(sid=access.sid)
        elif access.tier is not None and access.tier >= Tier.ADMIN:
            found = await desk_.proposals()
        else:
            found = await desk_.proposals(mentor=access.sid or "-")
        return [apprentice_proposal_view(p) for p in found]

    @app.post("/staff/apprentice/proposals/{pid}/approve")
    async def approve_apprentice(
        deps: D, me: Me, pid: Annotated[int, Path(ge=1)], body: DecisionBody
    ) -> dict[str, Any]:
        """The mentor approves: the action is carried out in the mentor's
        name (who must be allowed to do it), naming the apprentice. The
        proposal is held throughout: a second decision waits, then finds it
        decided (409) and carries out nothing."""
        async with apprentices(deps).exclusive(pid):
            _, prop = await mentor_of(deps, me, pid)
            b, now, tag = prop.body, deps.clock(), f"[proposed by {prop.sid}]"
            try:
                if prop.action == "case.note":
                    await _need(deps, me, "case.work")
                    await _cases(deps).note(prop.target, me.subject, f"{tag} {b['text']}", now)
                else:
                    actions = list(b.get("actions", []))
                    await _need(
                        deps, me, "case.pass" if needs_authorisation(actions) else "case.work"
                    )
                    await _cases(deps).decide(
                        prop.target, me.subject, b["outcome"], actions, f"{tag} {b['reason']}", now
                    )
            except CaseRefused as exc:
                raise _case_refused(exc) from exc
            try:
                await apprentices(deps).decide(
                    pid, "approved", me.subject, body.reason, "done", now
                )
            except DeskError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
        found = await apprentices(deps).proposal(pid)
        assert found is not None
        return apprentice_proposal_view(found)

    @app.post("/staff/apprentice/proposals/{pid}/reject")
    async def reject_apprentice(
        deps: D, me: Me, pid: Annotated[int, Path(ge=1)], body: DecisionBody
    ) -> dict[str, Any]:
        """As the apprentice's mentor, reject an apprentice's proposal, with a reason."""
        async with apprentices(deps).exclusive(pid):
            await mentor_of(deps, me, pid)
            try:
                await apprentices(deps).decide(pid, "rejected", me.subject, body.reason, None,
                                               deps.clock())  # fmt: skip
            except DeskError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
        found = await apprentices(deps).proposal(pid)
        assert found is not None
        return apprentice_proposal_view(found)

    @app.post("/staff/members/{sid}/reinstate")
    async def reinstate_member(
        deps: D,
        me: Employee,
        sid: Annotated[str, Path(pattern=r"^(STF|APP)[0-9]{8}$")],
        body: DecisionBody,
    ) -> dict[str, Any]:
        """A dormant account back to active (an admin)."""
        await _step_up(deps, me)
        now, staff = deps.clock(), directory(deps)
        member = await staff_step(lambda: staff.reinstate(_actor(me), sid, body.reason, now))
        if deps.desk is not None:
            await deps.desk.close(sid, "reinstated", now, "dormant")
        return member_view(member, now)

    @app.post("/staff/members/{sid}/review", status_code=201)
    async def review_member(
        deps: D,
        me: Employee,
        sid: Annotated[str, Path(pattern=r"^(STF|APP)[0-9]{8}$")],
        body: ReviewBody,
    ) -> dict[str, Any]:
        """An access review: the member's lead (their team), an owner (an
        admin), or an admin (anyone below admin); never oneself."""
        access, now = await _staff_access(deps, me), deps.clock()
        async with directory(deps).store.read() as ops:
            member = await ops.member(sid)
            if member is None:
                raise HTTPException(status_code=404, detail="unknown member")
            theirs = access_of(member, await ops.grants_of(sid), now)
        tier = access.tier
        allowed = (
            member.subject != me.subject
            and tier is not None
            and (
                (member.lead is not None and member.lead == access.sid)
                or (tier == Tier.OWNER)
                or (tier >= Tier.ADMIN and (theirs.tier is None or theirs.tier < Tier.ADMIN))
            )
        )
        if not allowed:
            raise _forbidden("staff.directory")
        await oversight(deps).review(sid, me.subject, body.decision, body.note, now)
        return {"sid": sid, "decision": body.decision, "reviewed_at": now, "by": me.subject}

    @app.get("/staff/audit")
    async def audit_log(
        deps: D,
        me: Employee,
        before: Annotated[int, Query(ge=0)] = 0,
        actor: Annotated[str | None, Query(max_length=200)] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> dict[str, Any]:
        """The security audit trail, newest first, and the auditor's last
        check (admins and owners). `before`: a seq, to page back."""
        access = await _staff_access(deps, me)
        if access.tier is None or access.tier < Tier.ADMIN:
            raise HTTPException(status_code=403, detail="admins and owners read the audit trail")
        if deps.audit is None:
            raise HTTPException(status_code=404, detail="no audit trail on this server")
        head, _ = await deps.audit.head()
        records = await deps.audit.records(
            after=before, limit=limit, actor=actor, newest_first=True
        )
        names: dict[str, str] = {}
        if deps.staff is not None:
            async with deps.staff.store.read() as ops:
                for subject in {r.event.actor for r in records}:
                    member = await ops.member_by_subject(subject)
                    if member is not None:
                        names[subject] = f"{member.name} ({member.sid})"
        status = await deps.audit.status()
        return {
            "head": head,
            "status": None
            if status is None
            else {
                "checked_at": status.checked_at,
                "verified_seq": status.verified_seq,
                "anchored_seq": status.anchored_seq,
                "broken_seq": status.broken_seq,
                "broken_reason": status.broken_reason,
                "anchor_error": status.anchor_error,
            },
            "records": [
                {
                    "seq": r.seq,
                    "ts": r.event.ts,
                    "actor": r.event.actor,
                    "actor_name": names.get(r.event.actor),
                    "action": r.event.action,
                    "target": r.event.target,
                    "status": r.event.status,
                    "ip": r.event.ip,
                    "request_id": r.event.request_id,
                    "hash": r.hash,
                }
                for r in records
            ],
        }
