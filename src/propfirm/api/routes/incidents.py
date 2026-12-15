"""Incident records (outline M30, D-15.102): staff open an incident and
build its timeline; a team lead or above closes it after its review."""

from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict, Field

from propfirm.api.common import D, Me, _need
from propfirm.api.deps import Deps
from propfirm.customers.incidents import CLASSES, SEVERITIES, IncidentRefused, Incidents

IncId = Annotated[str, Path(pattern=r"^INC[0-9]{8}$")]


class OpenIncidentBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cls: str = Field(alias="class", pattern="^(" + "|".join(CLASSES) + ")$")
    severity: str = Field(pattern="^(" + "|".join(SEVERITIES) + ")$")
    title: str = Field(min_length=3, max_length=200)
    started_at: int = Field(gt=0)  # ms UTC: when it began, if before it was opened
    text: str = Field(min_length=3, max_length=2000)  # what is known


class IncidentEventBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal[
        "note", "status", "severity", "commander", "account", "action", "action_done", "review"
    ]
    value: dict[str, Any]


def _incidents(deps: Deps) -> Incidents:
    if deps.incidents is None:
        raise HTTPException(status_code=503, detail="incident records are not configured")
    return deps.incidents


def _refused(exc: IncidentRefused) -> HTTPException:
    status = {"unknown": 404, "closed": 409, "order": 409, "duplicate": 409}.get(exc.code, 422)
    return HTTPException(status_code=status, detail={"code": exc.code, "message": str(exc)})


def _author(me: Any) -> str:
    return str(me.email or me.subject)


def register(app: FastAPI) -> None:
    """Add these routes to `app` (`propfirm.api.app.create_app`)."""

    @app.get("/staff/incidents")
    async def list_incidents(
        deps: D, me: Me, open_only: Annotated[bool, Query(alias="open")] = False
    ) -> list[dict[str, Any]]:
        """The latest incidents first, with their state (no timeline)."""
        await _need(deps, me, "incident.work")
        return [i.view() for i in await _incidents(deps).list(open_only=open_only)]

    @app.post("/staff/incidents", status_code=201)
    async def open_incident(deps: D, me: Me, body: OpenIncidentBody) -> dict[str, Any]:
        """Open an incident: class, severity, what is known. The opener is
        its first commander until another is named."""
        await _need(deps, me, "incident.work")
        incidents, now, who = _incidents(deps), deps.clock(), _author(me)
        try:
            ref = await incidents.open(
                body.cls, body.severity, body.title, body.started_at, body.text, who, now
            )
            incident = await incidents.add(ref, "commander", {"commander": who}, who, now)
        except IncidentRefused as exc:
            raise _refused(exc) from exc
        return incident.view()

    @app.get("/staff/incidents/{ref}")
    async def incident(deps: D, me: Me, ref: IncId) -> dict[str, Any]:
        """One incident, its state and its whole timeline."""
        await _need(deps, me, "incident.work")
        found = await _incidents(deps).get(ref)
        if found is None:
            raise HTTPException(status_code=404, detail=f"no incident {ref}")
        return {
            **found.view(),
            "timeline": [
                {"id": e.id, "kind": e.kind, "value": e.value, "by": e.by, "at": e.at}
                for e in found.events
            ],
        }

    @app.post("/staff/incidents/{ref}/events")
    async def incident_event(
        deps: D, me: Me, ref: IncId, body: IncidentEventBody
    ) -> dict[str, Any]:
        """Add to the record: a note, a status (forward only), a new severity
        or commander, an affected account, a corrective action or its
        completion, the review. Closing needs `incident.close`, the review
        and every corrective action done."""
        closing = body.kind == "status" and body.value.get("status") == "closed"
        await _need(deps, me, "incident.close" if closing else "incident.work")
        try:
            found = await _incidents(deps).add(
                ref, body.kind, body.value, _author(me), deps.clock()
            )
        except IncidentRefused as exc:
            raise _refused(exc) from exc
        return found.view()
