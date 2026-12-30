"""Module 4 API: alerts, from the queue to a person's decision, and help requests.

Monitors and supervisors, their own prison only. Reads, changes and refusals are
audited. An alert is a request for a person to look at something. It is never proof,
and nothing here acts on a prisoner or a contact.
"""
from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .alerts import CLOSED, HELP, PROCESS_LIMIT, SOURCES, STATUSES, ApiAlerts
from .auth import Officer, require_alerts
from .db import transaction
from .detection import FOUND_CATEGORIES, SEVERITIES
from .detection_api import cursor_of
from .detection_api import line, marks, placed
from .detection_api import summary as finding_summary
from .detection_store import ApiDetections
from .errors import ApiError
from .intelligence import previews
from .models import Alert, AlertHistory, IncidentHistory
from .translation import Language
from .voice_report import of_detection

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/alerts")
help_router = APIRouter(prefix="/v1/live-sessions")
NOTICE = ("An alert asks a person to look at something. It is a preliminary indicator, not "
          "proof of anything, and no action follows from it automatically.")

Severity = Literal[SEVERITIES]  # type: ignore[valid-type]
AlertCategory = Literal[(*FOUND_CATEGORIES, HELP)]  # type: ignore[valid-type]
Status = Literal[STATUSES]  # type: ignore[valid-type]
Source = Literal[SOURCES]  # type: ignore[valid-type]
# PostgreSQL text cannot hold a null character.
Words = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=2000,
                                         pattern=r"^[^\x00]*$")]


@asynccontextmanager
async def guarded(request: Request, officer: Officer, obj: str, action: str
                  ) -> AsyncIterator[ApiAlerts]:
    """Audits refused access, and hides what failed when something else does."""
    alerts = ApiAlerts(request.app.state.sessions)
    try:
        try:
            yield alerts
        except ApiError as e:
            if e.status in (403, 404):
                await alerts.refused(officer, obj, action, e.status)
            raise
    except ApiError:
        raise
    except Exception:
        log.exception("alert request failed")
        raise ApiError(503, "The service is unavailable. Try again.") from None


def when(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def summary(a: Alert) -> dict[str, Any]:
    return {
        "alertId": str(a.id), "prisonId": a.prison_id, "callId": str(a.call_id),
        "source": a.source, "detectionId": str(a.detection_id) if a.detection_id else None,
        "category": a.category, "severity": a.severity, "startMs": a.start_ms,
        "endMs": a.end_ms, "sourceAt": when(a.source_at), "status": a.status,
        "requiresHumanReview": a.status not in CLOSED,
        "assignedTo": str(a.assigned_to) if a.assigned_to else None,
        "assignedAt": when(a.assigned_at), "acknowledgedAt": when(a.acknowledged_at),
        "reviewStartedAt": when(a.review_started_at), "escalatedAt": when(a.escalated_at),
        "closure": None if a.closed_at is None else {
            "assessment": a.assessment, "reason": a.closure_reason,
            "closedBy": str(a.closed_by), "closedAt": when(a.closed_at)},
        "createdAt": when(a.created_at), "updatedAt": when(a.updated_at)}


def entry(h: AlertHistory | IncidentHistory) -> dict[str, Any]:
    return {"historyId": str(h.id), "action": h.action, "actor": h.actor,
            "officerId": str(h.officer_id) if h.officer_id else None,
            "fromStatus": h.from_status, "toStatus": h.to_status, "note": h.note,
            "detail": h.detail, "at": when(h.created_at)}


def own_prison(officer: Officer, prison_id: str | None) -> None:
    """The prison always comes from the sign-in. A filter may only repeat it."""
    if prison_id is not None and prison_id != officer.prison_id:
        raise ApiError(403, "You can see only your own prison.", code="other_prison")


def assigned_filter(officer: Officer, value: str | None) -> dict[str, Any]:
    if value is None:
        return {}
    if value == "none":
        return {"unassigned": True}
    try:
        return {"assigned_to": UUID(officer.id if value == "me" else value)}
    except ValueError:
        raise ApiError(422, "assignedTo is an officer ID, me or none.") from None


def urgent_cursor(value: str | None) -> tuple[Any, ...] | None:
    if not value:
        return None
    rank, _, rest = value.partition("|")
    before = cursor_of(rest)
    if before is None or rank not in [str(i) for i in range(len(SEVERITIES))]:
        raise ApiError(422, "The cursor is not valid.")
    return (int(rank), *before)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Process(Strict):
    detectionIds: list[UUID] | None = Field(default=None, min_length=1,
                                            max_length=PROCESS_LIMIT)


class Assign(Strict):
    officerId: UUID
    note: Words | None = None


class Note(Strict):
    note: Words


class Reason(Strict):
    reason: Words


class Resolve(Strict):
    assessment: Literal["confirmed", "unclear"]
    reason: Words


class Help(Strict):
    eventId: UUID


@router.get("")
async def listing(request: Request, limit: int = Query(50, ge=1, le=200),
                  cursor: str | None = None,
                  sort: Literal["newest", "urgent"] = "newest",
                  severity: list[Severity] | None = Query(None),
                  status: list[Status] | None = Query(None),
                  category: AlertCategory | None = None, source: Source | None = None,
                  call_id: UUID | None = Query(None, alias="callId"),
                  detection_id: UUID | None = Query(None, alias="detectionId"),
                  assigned_to: str | None = Query(None, alias="assignedTo"),
                  prison_id: str | None = Query(None, alias="prisonId"),
                  quotes: bool = False, language: Language | None = None,
                  officer: Officer = Depends(require_alerts)) -> dict[str, Any]:
    """`quotes`: also the first words quoted for each alert, which is audited by alert.
    `language`: with the translations that are kept already. Asks for no translation."""
    urgent = sort == "urgent"
    after = urgent_cursor(cursor) if urgent else cursor_of(cursor)
    filters = {"severity": severity, "status": status, "category": category, "source": source,
               "call_id": call_id, "detection_id": detection_id,
               **assigned_filter(officer, assigned_to)}
    async with guarded(request, officer, f"prison:{officer.prison_id}", "list") as alerts:
        own_prison(officer, prison_id)
        rows = await alerts.listing(officer, filters, urgent, limit + 1, after)
        shown = await previews(alerts.sessions, officer, rows[:limit],
                               language) if quotes else {}
    following = None
    if len(rows) > limit:
        last = rows[limit - 1]
        following = f"{last.created_at.isoformat()}|{last.id}"
        if urgent:
            following = f"{SEVERITIES.index(last.severity)}|{following}"
    return {"notice": NOTICE, "alerts": [
        {**summary(a), **({"preview": shown.get(a.detection_id) if a.detection_id else None}
                          if quotes else {})} for a in rows[:limit]],
            "nextCursor": following}


@router.get("/assignees")
async def assignees(request: Request,
                    officer: Officer = Depends(require_alerts)) -> dict[str, Any]:
    async with guarded(request, officer, f"prison:{officer.prison_id}", "assignees") as alerts:
        rows = await alerts.officers(officer)
    return {"officers": [{"officerId": str(o.id), "name": o.name, "role": o.role}
                         for o in rows]}


@router.post("/process-detections")
async def process(body: Process, request: Request,
                  officer: Officer = Depends(require_alerts)) -> dict[str, Any]:
    """Raise alerts for findings that have none. New findings get theirs by themselves,
    so this is for older ones. Safe to repeat."""
    async with guarded(request, officer, f"prison:{officer.prison_id}", "process") as alerts:
        created, skipped = await alerts.process(officer, body.detectionIds)
    return {"created": [str(i) for i in created], "skipped": skipped}


@router.get("/{alert_id}")
async def detail(alert_id: UUID, request: Request,
                 officer: Officer = Depends(require_alerts)) -> dict[str, Any]:
    async with guarded(request, officer, f"alert:{alert_id}", "open") as alerts:
        found = await alerts.detail(officer, alert_id)
        voice = None
        if found.finding:
            async with transaction(request.app.state.sessions, officer.prison_id) as s:
                voice = await of_detection(s, found.finding)
    return {"notice": NOTICE, **summary(found.alert),
            "finding": finding_summary(found.finding) if found.finding else None,
            # How it sounded. The severity does not depend on it.
            "voice": voice.model_dump() if voice else None,
            "transcriptId": str(found.finding.transcript_id) if found.finding else None,
            # Where the words are. The words themselves are in /evidence.
            "evidence": [{"segmentId": str(e.segment_id), "channel": e.channel,
                          "startMs": e.start_ms, "endMs": e.end_ms} for e in found.evidence],
            "incidentIds": [str(i) for i in found.incidents]}


@router.get("/{alert_id}/evidence")
async def evidence(alert_id: UUID, request: Request, context: int = Query(2, ge=0, le=10),
                   officer: Officer = Depends(require_alerts)) -> dict[str, Any]:
    """The quotes and the lines around them, as Module 3 stored them. An officer must
    open this before deciding, so each opening is kept in the alert's history."""
    async with guarded(request, officer, f"alert:{alert_id}", "evidence") as alerts:
        alert = (await alerts.detail(officer, alert_id)).alert
        found = None if alert.detection_id is None else await ApiDetections(
            alerts.sessions).one(officer.prison_id, officer.id, alert.detection_id, context)
        await alerts.evidence_viewed(officer, alert_id)  # nothing is shown unless this is saved
    finding, quotes, around = found or (None, [], [])
    quoted = {e.segment_id for e in quotes}
    return {"notice": NOTICE, "alertId": str(alert_id), "callId": str(alert.call_id),
            "detectionId": str(alert.detection_id) if alert.detection_id else None,
            "evidence": [placed(e, around) for e in quotes],
            "indicatorEvidence": marks(finding) if finding else None,
            "context": [{**line(s), "quoted": s.id in quoted} for s in around]}


@router.get("/{alert_id}/history")
async def history(alert_id: UUID, request: Request,
                  officer: Officer = Depends(require_alerts)) -> dict[str, Any]:
    async with guarded(request, officer, f"alert:{alert_id}", "history") as alerts:
        rows = await alerts.history(officer, alert_id)
    return {"alertId": str(alert_id), "history": [entry(h) for h in rows]}


@router.post("/{alert_id}/acknowledge")
async def acknowledge(alert_id: UUID, request: Request,
                      officer: Officer = Depends(require_alerts)) -> dict[str, Any]:
    async with guarded(request, officer, f"alert:{alert_id}", "acknowledge") as alerts:
        return summary(await alerts.acknowledge(officer, alert_id))


@router.post("/{alert_id}/assign")
async def assign(alert_id: UUID, body: Assign, request: Request,
                 officer: Officer = Depends(require_alerts)) -> dict[str, Any]:
    async with guarded(request, officer, f"alert:{alert_id}", "assign") as alerts:
        return summary(await alerts.assign(officer, alert_id, body.officerId, body.note))


@router.post("/{alert_id}/start-review")
async def start_review(alert_id: UUID, request: Request,
                       officer: Officer = Depends(require_alerts)) -> dict[str, Any]:
    async with guarded(request, officer, f"alert:{alert_id}", "start_review") as alerts:
        return summary(await alerts.start_review(officer, alert_id))


@router.post("/{alert_id}/notes")
async def note(alert_id: UUID, body: Note, request: Request,
               officer: Officer = Depends(require_alerts)) -> dict[str, Any]:
    async with guarded(request, officer, f"alert:{alert_id}", "note") as alerts:
        return summary(await alerts.note(officer, alert_id, body.note))


@router.post("/{alert_id}/escalate")
async def escalate(alert_id: UUID, body: Reason, request: Request,
                   officer: Officer = Depends(require_alerts)) -> dict[str, Any]:
    async with guarded(request, officer, f"alert:{alert_id}", "escalate") as alerts:
        return summary(await alerts.escalate(officer, alert_id, body.reason))


@router.post("/{alert_id}/resolve")
async def resolve(alert_id: UUID, body: Resolve, request: Request,
                  officer: Officer = Depends(require_alerts)) -> dict[str, Any]:
    """`confirmed`: an officer agrees the passage needs attention. Not guilt."""
    async with guarded(request, officer, f"alert:{alert_id}", "resolve") as alerts:
        return summary(await alerts.close(officer, alert_id, body.assessment, body.reason))


@router.post("/{alert_id}/dismiss")
async def dismiss(alert_id: UUID, body: Reason, request: Request,
                  officer: Officer = Depends(require_alerts)) -> dict[str, Any]:
    async with guarded(request, officer, f"alert:{alert_id}", "dismiss") as alerts:
        return summary(await alerts.close(officer, alert_id, "false_alarm", body.reason))


@help_router.post("/{call_id}/help", status_code=201)
async def ask_for_help(call_id: UUID, body: Help, request: Request, response: Response,
                       officer: Officer = Depends(require_alerts)) -> dict[str, Any]:
    """PENDING (gap G7): for the calling app, which does not exist yet and has no
    sign-in. Until then a development officer stands in for the device."""
    if request.app.state.settings.app_env != "development":
        raise ApiError(503, "Device sign-in is not built yet.")
    async with guarded(request, officer, f"call:{call_id}", "help") as alerts:
        alert, created = await alerts.help(officer, call_id, body.eventId)
    if not created:
        response.status_code = 200
    return summary(alert)
