"""Module 4 API: incidents. Monitors and supervisors, their own prison only."""
from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field, StringConstraints

from .alert_api import (NOTICE, Assign, Note, Severity, Strict, Words, assigned_filter, entry,
                        guarded, own_prison, when)
from .alert_api import summary as alert_summary
from .auth import Officer, require_alerts
from .detection_api import cursor_of
from .errors import ApiError
from .incidents import INCIDENT_CATEGORIES, INCIDENT_STATUSES, ApiIncidents, IncidentDetail
from .models import Incident

router = APIRouter(prefix="/v1/incidents")
Category = Literal[INCIDENT_CATEGORIES]  # type: ignore[valid-type]
Status = Literal[INCIDENT_STATUSES]  # type: ignore[valid-type]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200,
                                         pattern=r"^[^\x00\r\n]*$")]
Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3,
                                               max_length=5000, pattern=r"^[^\x00]*$")]
AlertIds = Annotated[list[UUID], Field(min_length=1, max_length=50)]


class NewIncident(Strict):
    title: Title
    description: Description
    alertIds: AlertIds
    category: Category | None = None
    severity: Severity | None = None
    assignedTo: UUID | None = None


class Change(Strict):
    title: Title | None = None
    description: Description | None = None
    category: Category | None = None
    severity: Severity | None = None


class Link(Strict):
    alertIds: AlertIds


class Move(Strict):
    status: Literal["in_progress", "resolved", "closed"]
    reason: Words | None = None


def repo(request: Request) -> ApiIncidents:
    return ApiIncidents(request.app.state.sessions)


def summary(i: Incident) -> dict[str, Any]:
    return {"incidentId": str(i.id), "prisonId": i.prison_id, "title": i.title,
            "description": i.description, "category": i.category, "severity": i.severity,
            "status": i.status, "assignedTo": str(i.assigned_to),
            "createdBy": str(i.created_by), "closureReason": i.closure_reason,
            "resolvedAt": when(i.resolved_at), "closedAt": when(i.closed_at),
            "createdAt": when(i.created_at), "updatedAt": when(i.updated_at)}


def described(d: IncidentDetail) -> dict[str, Any]:
    calls = dict.fromkeys(str(a.call_id) for a in d.alerts)
    return {"notice": NOTICE, **summary(d.incident),
            "alerts": [alert_summary(a) for a in d.alerts], "callIds": list(calls),
            "evidence": [{"detectionId": str(e.detection_id), "segmentId": str(e.segment_id),
                          "channel": e.channel, "startMs": e.start_ms, "endMs": e.end_ms}
                         for e in d.evidence]}


@router.post("", status_code=201)
async def create(body: NewIncident, request: Request,
                 officer: Officer = Depends(require_alerts)) -> dict[str, Any]:
    async with guarded(request, officer, f"prison:{officer.prison_id}", "incident_create"):
        incident_id = await repo(request).create(
            officer, body.title, body.description, body.alertIds, body.category, body.severity,
            body.assignedTo)
        return described(await repo(request).detail(officer, incident_id, None))


@router.get("")
async def listing(request: Request, limit: int = Query(50, ge=1, le=200),
                  cursor: str | None = None,
                  severity: list[Severity] | None = Query(None),
                  status: list[Status] | None = Query(None),
                  category: Category | None = None,
                  alert_id: UUID | None = Query(None, alias="alertId"),
                  assigned_to: str | None = Query(None, alias="assignedTo"),
                  prison_id: str | None = Query(None, alias="prisonId"),
                  officer: Officer = Depends(require_alerts)) -> dict[str, Any]:
    if assigned_to == "none":
        raise ApiError(422, "Every incident has an officer.")
    filters = {"severity": severity, "status": status, "category": category,
               "alert_id": alert_id, **assigned_filter(officer, assigned_to)}
    before = cursor_of(cursor)
    async with guarded(request, officer, f"prison:{officer.prison_id}", "incident_list"):
        own_prison(officer, prison_id)
        rows = await repo(request).listing(officer, filters, limit + 1, before)
    last = rows[limit - 1] if len(rows) > limit else None
    return {"incidents": [summary(i) for i in rows[:limit]],
            "nextCursor": f"{last.created_at.isoformat()}|{last.id}" if last else None}


@router.get("/{incident_id}")
async def detail(incident_id: UUID, request: Request,
                 officer: Officer = Depends(require_alerts)) -> dict[str, Any]:
    async with guarded(request, officer, f"incident:{incident_id}", "open"):
        return described(await repo(request).detail(officer, incident_id))


@router.get("/{incident_id}/history")
async def history(incident_id: UUID, request: Request,
                  officer: Officer = Depends(require_alerts)) -> dict[str, Any]:
    async with guarded(request, officer, f"incident:{incident_id}", "history"):
        rows = await repo(request).history(officer, incident_id)
    return {"incidentId": str(incident_id), "history": [entry(h) for h in rows]}


@router.post("/{incident_id}/update")
async def update(incident_id: UUID, body: Change, request: Request,
                 officer: Officer = Depends(require_alerts)) -> dict[str, Any]:
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise ApiError(422, "Send at least one field to change.")
    async with guarded(request, officer, f"incident:{incident_id}", "update"):
        await repo(request).update(officer, incident_id, changes)
        return described(await repo(request).detail(officer, incident_id, None))


@router.post("/{incident_id}/alerts")
async def link(incident_id: UUID, body: Link, request: Request,
               officer: Officer = Depends(require_alerts)) -> dict[str, Any]:
    async with guarded(request, officer, f"incident:{incident_id}", "link"):
        await repo(request).link(officer, incident_id, body.alertIds)
        return described(await repo(request).detail(officer, incident_id, None))


@router.post("/{incident_id}/assign")
async def assign(incident_id: UUID, body: Assign, request: Request,
                 officer: Officer = Depends(require_alerts)) -> dict[str, Any]:
    async with guarded(request, officer, f"incident:{incident_id}", "assign"):
        await repo(request).assign(officer, incident_id, body.officerId, body.note)
        return described(await repo(request).detail(officer, incident_id, None))


@router.post("/{incident_id}/notes")
async def note(incident_id: UUID, body: Note, request: Request,
               officer: Officer = Depends(require_alerts)) -> dict[str, Any]:
    async with guarded(request, officer, f"incident:{incident_id}", "note"):
        await repo(request).note(officer, incident_id, body.note)
        return described(await repo(request).detail(officer, incident_id, None))


@router.post("/{incident_id}/status")
async def move(incident_id: UUID, body: Move, request: Request,
               officer: Officer = Depends(require_alerts)) -> dict[str, Any]:
    async with guarded(request, officer, f"incident:{incident_id}", "status"):
        await repo(request).move(officer, incident_id, body.status, body.reason)
        return described(await repo(request).detail(officer, incident_id, None))
