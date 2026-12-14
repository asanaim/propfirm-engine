"""Support tickets, disputes and appeals (rule AC21, D-15.7)."""

import base64
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Path, Query

from propfirm.api.auth import Principal
from propfirm.api.bodies import (
    AppealBody,
    TicketBody,
    TicketDecisionBody,
    TicketFileBody,
    TicketReplyBody,
)
from propfirm.api.common import (
    D,
    Me,
    Staff,
    Trader,
    _cif,
    _forbidden,
    _need,
    _staff_access,
)
from propfirm.api.deps import Deps
from propfirm.customers.support import Support, TicketRefused, check_file

# --- support tickets, disputes and appeals (rule AC21, D-15.7) ---------------------

TktId = Annotated[str, Path(pattern=r"^TKT[0-9]{8}$")]


TicketStatus = Annotated[str | None, Query(pattern=r"^(pending|answered|closed)$")]


TicketCategory = Annotated[str | None, Query(pattern=r"^[a-z_]{1,20}$")]


def _support(deps: Deps) -> Support:
    if deps.support is None:
        raise HTTPException(status_code=503, detail="support is not configured")
    return deps.support


def _ticket_refused(exc: TicketRefused) -> HTTPException:
    if exc.code == "forbidden":
        return _forbidden(str(exc))
    status = {
        "unknown": 404,
        "closed": 409,
        "open": 409,
        "final": 409,
        "decided": 409,
        "disputed": 409,
        "too_many": 409,
        "not_appealable": 409,
    }.get(exc.code, 422)
    return HTTPException(status_code=status, detail={"code": exc.code, "message": str(exc)})


def _uploads(files: list[TicketFileBody]) -> list[Any]:
    try:
        return [check_file(f.name, f.data) for f in files]
    except TicketRefused as exc:
        raise _ticket_refused(exc) from exc


def _file_view(upload: Any) -> dict[str, Any]:
    return {
        "name": upload.name,
        "mime": upload.mime,
        "data": base64.b64encode(upload.content).decode(),
    }


async def _ticket_step(deps: Deps, me: Principal, tkt: str, step: str) -> dict[str, Any]:
    await _need(deps, me, "ticket.work")
    support, now = _support(deps), deps.clock()
    try:
        if step == "take":
            await support.take(tkt, me.subject, now)
        elif step == "close":
            await support.close(tkt, me.subject, now)
        else:
            await support.reopen(tkt, me.subject, now)
    except TicketRefused as exc:
        raise _ticket_refused(exc) from exc
    return {"tkt": tkt, "done": step}


def register(app: FastAPI) -> None:
    """Add these routes to `app` (`propfirm.api.app.create_app`)."""

    @app.get("/me/tickets")
    async def my_tickets(deps: D, me: Trader) -> list[dict[str, Any]]:
        """My support tickets, newest first."""
        cif = await _cif(deps, me)
        return await _support(deps).tickets(cif.cif)

    @app.get("/me/tickets/disputable")
    async def my_disputable(deps: D, me: Trader) -> list[dict[str, Any]]:
        """Breaches and denied payouts the trader may still dispute."""
        cif = await _cif(deps, me)
        return await _support(deps).disputable(cif.cif, deps.clock())

    @app.post("/me/tickets", status_code=201)
    async def open_ticket(deps: D, me: Trader, body: TicketBody) -> dict[str, Any]:
        """Open a support ticket: category, subject, text, optional files, and the account or
        payout it is about. Returns its number.
        """
        cif = await _cif(deps, me)
        files = _uploads(body.files)
        try:
            tkt = await _support(deps).open(
                cif.cif,
                body.category,
                body.subject,
                body.body,
                files,
                deps.clock(),
                acc=body.acc,
                po=body.po,
            )
        except TicketRefused as exc:
            raise _ticket_refused(exc) from exc
        return {"tkt": tkt}

    @app.get("/me/tickets/{tkt}")
    async def my_ticket(deps: D, me: Trader, tkt: TktId) -> dict[str, Any]:
        """One of my tickets with its messages and files. 404 when not mine."""
        cif = await _cif(deps, me)
        try:
            return await _support(deps).ticket(tkt, cif.cif, deps.clock())
        except TicketRefused as exc:
            raise _ticket_refused(exc) from exc

    @app.get("/me/tickets/{tkt}/files/{fid}")
    async def my_ticket_file(deps: D, me: Trader, tkt: TktId, fid: int) -> dict[str, Any]:
        """A file of the ticket (base64), for the portal to save."""
        cif = await _cif(deps, me)
        try:
            return _file_view(await _support(deps).file(tkt, fid, cif.cif))
        except TicketRefused as exc:
            raise _ticket_refused(exc) from exc

    @app.post("/me/tickets/{tkt}/messages", status_code=201)
    async def reply_ticket(
        deps: D, me: Trader, tkt: TktId, body: TicketReplyBody
    ) -> dict[str, Any]:
        """Reply on one of my tickets, with optional files. Refused once the ticket is closed: open
        a new one.
        """
        cif = await _cif(deps, me)
        files = _uploads(body.files)
        try:
            mid = await _support(deps).reply(tkt, body.body, files, deps.clock(), cif=cif.cif)
        except TicketRefused as exc:
            raise _ticket_refused(exc) from exc
        return {"id": mid}

    @app.post("/me/tickets/{tkt}/close")
    async def close_my_ticket(deps: D, me: Trader, tkt: TktId) -> dict[str, Any]:
        """Close one of my tickets."""
        cif = await _cif(deps, me)
        try:
            await _support(deps).close(tkt, cif.cif, deps.clock(), cif=cif.cif)
        except TicketRefused as exc:
            raise _ticket_refused(exc) from exc
        return {"tkt": tkt, "status": "closed"}

    @app.post("/me/tickets/{tkt}/appeal")
    async def appeal_ticket(deps: D, me: Trader, tkt: TktId, body: AppealBody) -> dict[str, Any]:
        """Appeal a dispute's decision once; a team lead decides it."""
        cif = await _cif(deps, me)
        try:
            await _support(deps).appeal(tkt, cif.cif, body.reason, deps.clock())
        except TicketRefused as exc:
            raise _ticket_refused(exc) from exc
        return {"tkt": tkt, "dispute": "appealed"}

    @app.get("/staff/tickets")
    async def staff_tickets(
        deps: D,
        me: Staff,
        status: TicketStatus = None,
        category: TicketCategory = None,
        q: Annotated[str | None, Query(min_length=2, max_length=80)] = None,
        limit: Annotated[int | None, Query(ge=1, le=200)] = None,
    ) -> list[dict[str, Any]]:
        """Support tickets, newest first, by status and category; `q` keeps
        those whose subject holds it or whose TKT, CIF, ACC or PO reference
        is it (rule AC06)."""
        return await _support(deps).tickets(None, status, category, q, limit)

    @app.get("/staff/tickets/{tkt}")
    async def staff_ticket(deps: D, me: Staff, tkt: TktId) -> dict[str, Any]:
        """One ticket for staff, with its messages and files."""
        try:
            return await _support(deps).ticket(tkt, None, deps.clock())
        except TicketRefused as exc:
            raise _ticket_refused(exc) from exc

    @app.get("/staff/tickets/{tkt}/files/{fid}")
    async def staff_ticket_file(deps: D, me: Staff, tkt: TktId, fid: int) -> dict[str, Any]:
        """A file attached to a ticket, for staff."""
        try:
            return _file_view(await _support(deps).file(tkt, fid))
        except TicketRefused as exc:
            raise _ticket_refused(exc) from exc

    @app.post("/staff/tickets/{tkt}/messages", status_code=201)
    async def staff_reply(deps: D, me: Me, tkt: TktId, body: TicketReplyBody) -> dict[str, Any]:
        """Reply on a ticket as staff, with optional files; the trader is told."""
        await _need(deps, me, "ticket.work")
        files = _uploads(body.files)
        try:
            mid = await _support(deps).reply(tkt, body.body, files, deps.clock(), staff=me.subject)
        except TicketRefused as exc:
            raise _ticket_refused(exc) from exc
        return {"id": mid}

    @app.post("/staff/tickets/{tkt}/take")
    async def take_ticket(deps: D, me: Me, tkt: TktId) -> dict[str, Any]:
        """Take the ticket: it is yours to answer."""
        return await _ticket_step(deps, me, tkt, "take")

    @app.post("/staff/tickets/{tkt}/close")
    async def close_ticket(deps: D, me: Me, tkt: TktId) -> dict[str, Any]:
        """Close a ticket as staff."""
        return await _ticket_step(deps, me, tkt, "close")

    @app.post("/staff/tickets/{tkt}/reopen")
    async def reopen_ticket(deps: D, me: Me, tkt: TktId) -> dict[str, Any]:
        """Reopen a closed ticket (never a dispute whose appeal is decided)."""
        return await _ticket_step(deps, me, tkt, "reopen")

    @app.post("/staff/tickets/{tkt}/decision")
    async def decide_dispute(
        deps: D, me: Me, tkt: TktId, body: TicketDecisionBody
    ) -> dict[str, Any]:
        """Decide a dispute (a specialist of the desk that made the call) or
        its appeal (a team lead of that desk, not the first decider)."""
        access = await _staff_access(deps, me)
        try:
            stage = await _support(deps).decide(
                tkt, me.subject, body.outcome, body.rationale, deps.clock(), access.has
            )
        except TicketRefused as exc:
            raise _ticket_refused(exc) from exc
        return {"tkt": tkt, "dispute": stage}
