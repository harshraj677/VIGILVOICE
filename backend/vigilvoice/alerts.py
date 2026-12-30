"""Module 4 storage: alerts, their lifecycle and their history.

The detection worker raises an alert in the transaction that stores its finding,
so neither exists without the other. Everything after that is an officer's act: the
change, its history row, its audit entry and its event succeed or fail together.
Nothing here acts on a prisoner or a contact.

Lock order, the same everywhere: events of the prison (5), rows, audit log (7).
"""
from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import case, func, insert, or_, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.ext.asyncio import AsyncSession

from . import audit
from .auth import Officer
from .db import Sessions, transaction
from .detection import SEVERITIES
from .errors import ApiError
from .models import (Alert, AlertHistory, Detection, DetectionEvidence, IncidentAlert, LiveEvent,
                     LiveSession)
from .models import Officer as OfficerRow
from .records import lock

EVENTS = 5  # with the prison: events are committed in the order of their numbers
STATUSES = ("open", "acknowledged", "under_review", "escalated", "resolved", "dismissed")
CLOSED = ("resolved", "dismissed")
SOURCES = ("ai", "help_button")
HELP = "help_request"
# What closing an alert records on its finding, through Module 3's own review.
# "unclear" records nothing there: it is neither of Module 3's two outcomes.
REVIEW = {"confirmed": "concern", "false_alarm": "no_concern"}
PROCESS_LIMIT = 200


async def now(s: AsyncSession) -> datetime:
    value: datetime = (await s.execute(text("SELECT now()"))).scalar_one()
    return value


async def notify(s: AsyncSession, prison_id: str, kind: str, **payload: Any) -> None:
    """Tell this prison's dashboards. IDs and states only: no names, words or notes."""
    await lock(s, EVENTS, prison_id)
    await s.execute(insert(LiveEvent).values(prison_id=prison_id, call_id=None, type=kind,
                                             payload=payload).returning(LiveEvent.seq))


def _event(alert: Alert) -> dict[str, Any]:
    return {"alertId": str(alert.id), "callId": str(alert.call_id),
            "detectionId": str(alert.detection_id) if alert.detection_id else None,
            "source": alert.source, "category": alert.category, "severity": alert.severity,
            "startMs": alert.start_ms, "status": alert.status,
            "assignedTo": str(alert.assigned_to) if alert.assigned_to else None}


async def raise_alert(s: AsyncSession, found: Detection, actor: str,
                      officer_id: uuid.UUID | None = None) -> uuid.UUID | None:
    """One alert for a finding awaiting review. None if it already has one."""
    await lock(s, EVENTS, found.prison_id)
    alert_id: uuid.UUID | None = await s.scalar(upsert(Alert).values(
        prison_id=found.prison_id, source="ai", detection_id=found.id, call_id=found.call_id,
        category=found.category, severity=found.severity, start_ms=found.start_ms,
        end_ms=found.end_ms, source_at=found.created_at,
    ).on_conflict_do_nothing(constraint="alerts_detection_key").returning(Alert.id))
    if alert_id is None:
        return None
    alert = await s.get(Alert, alert_id)
    assert alert is not None
    s.add(AlertHistory(alert_id=alert_id, prison_id=found.prison_id, actor=actor,
                       officer_id=officer_id, action="created", to_status="open",
                       detail={"severity": found.severity, "model": found.model_name,
                               "promptVersion": found.prompt_version}))
    await notify(s, found.prison_id, "alert.created", **_event(alert))
    await audit.append(s, actor, "alert_created", f"alert:{alert_id}", {
        "detectionId": str(found.id), "callId": str(found.call_id),
        "category": found.category, "severity": found.severity})
    return alert_id


async def follow_finding(s: AsyncSession, found: Detection, actor: str,
                         new_words: bool = False) -> None:
    """A later window widened or raised a finding: its open alert says the same. An officer
    who has the alert open is told of `new_words` too, as they must read them to decide."""
    await lock(s, EVENTS, found.prison_id)
    alert = await s.scalar(select(Alert).where(Alert.detection_id == found.id,
                                               Alert.status.not_in(CLOSED)))
    if alert is None:
        return
    at, before = await now(s), alert.severity
    alert.start_ms, alert.end_ms, alert.updated_at = found.start_ms, found.end_ms, at
    alert.severity = found.severity
    await s.flush()
    if before == alert.severity:
        if new_words:
            await notify(s, alert.prison_id, "alert.updated", change="evidence_added",
                         **_event(alert))
        return
    s.add(AlertHistory(alert_id=alert.id, prison_id=alert.prison_id, actor=actor,
                       action="severity_raised",
                       detail={"from": before, "to": alert.severity}))
    await notify(s, alert.prison_id, "alert.updated", change="severity_raised", **_event(alert))
    await audit.append(s, actor, "alert_severity_raised", f"alert:{alert.id}",
                       {"from": before, "to": alert.severity})


def missing() -> ApiError:
    return ApiError(404, "Not found")


def not_yours(what: str) -> ApiError:
    return ApiError(403, f"Only the assigned officer or a supervisor can {what}.",
                    code="not_assigned")


async def assignee(s: AsyncSession, officer: Officer, officer_id: uuid.UUID) -> OfficerRow:
    """An active monitor or supervisor of the same prison, or a refusal."""
    row = await s.scalar(select(OfficerRow).where(
        OfficerRow.id == officer_id, OfficerRow.prison_id == officer.prison_id,
        OfficerRow.active, OfficerRow.role.in_(("monitor", "supervisor"))))
    if row is None:
        raise ApiError(422, "Choose an active monitor or supervisor of this prison.",
                       code="unknown_officer")
    return row


@dataclass
class Detail:
    alert: Alert
    finding: Detection | None
    evidence: list[DetectionEvidence]
    incidents: list[uuid.UUID]


class ApiAlerts:
    """What an officer sees and does, in their own prison only."""

    def __init__(self, sessions: Sessions) -> None:
        self.sessions = sessions

    async def refused(self, officer: Officer, obj: str, action: str, code: int) -> None:
        """In its own transaction, as the refused one is rolled back."""
        async with transaction(self.sessions) as s:
            await audit.append(s, officer.id, "access_refused", obj,
                               {"action": action, "status": code})

    # Reading

    async def listing(self, officer: Officer, filters: dict[str, Any], urgent: bool, limit: int,
                      after: tuple[Any, ...] | None) -> list[Alert]:
        query = select(Alert)
        for name in ("severity", "status"):
            if filters.get(name):
                query = query.where(getattr(Alert, name).in_(filters[name]))
        for name in ("category", "source", "call_id", "detection_id", "assigned_to"):
            if filters.get(name) is not None:
                query = query.where(getattr(Alert, name) == filters[name])
        if filters.get("unassigned"):
            query = query.where(Alert.assigned_to.is_(None))
        rank = case({name: i for i, name in enumerate(SEVERITIES)}, value=Alert.severity)
        keys: tuple[Any, ...] = (Alert.created_at, Alert.id)
        if urgent:
            keys = (rank, *keys)
        if after is not None:
            query = query.where(tuple_(*keys) < tuple_(
                *after, types=[k.type for k in keys]))
        async with transaction(self.sessions, officer.prison_id) as s:
            rows = list(await s.scalars(query.order_by(*(k.desc() for k in keys)).limit(limit)))
            await audit.append(s, officer.id, "alerts_list", f"prison:{officer.prison_id}", {
                "count": len(rows), **{k: str(v) for k, v in filters.items() if v}})
            return rows

    async def detail(self, officer: Officer, alert_id: uuid.UUID) -> Detail:
        async with transaction(self.sessions, officer.prison_id) as s:
            alert = await s.get(Alert, alert_id)
            if alert is None:
                raise missing()
            finding, evidence = None, []
            if alert.detection_id is not None:
                finding = await s.get(Detection, alert.detection_id)
                evidence = list(await s.scalars(select(DetectionEvidence).where(
                    DetectionEvidence.detection_id == alert.detection_id)
                    .order_by(DetectionEvidence.start_ms, DetectionEvidence.id)))
            incidents = list(await s.scalars(select(IncidentAlert.incident_id).where(
                IncidentAlert.alert_id == alert_id).order_by(IncidentAlert.linked_at)))
            await audit.append(s, officer.id, "alert_open", f"alert:{alert_id}",
                               {"callId": str(alert.call_id)})
            return Detail(alert, finding, evidence, incidents)

    async def history(self, officer: Officer, alert_id: uuid.UUID) -> list[AlertHistory]:
        async with transaction(self.sessions, officer.prison_id) as s:
            if await s.get(Alert, alert_id) is None:
                raise missing()
            rows = list(await s.scalars(select(AlertHistory).where(
                AlertHistory.alert_id == alert_id).order_by(AlertHistory.id)))
            await audit.append(s, officer.id, "alert_history_open", f"alert:{alert_id}")
            return rows

    async def officers(self, officer: Officer) -> list[OfficerRow]:
        """Who an alert of this prison can be given to."""
        async with transaction(self.sessions, officer.prison_id) as s:
            return list(await s.scalars(select(OfficerRow).where(
                OfficerRow.prison_id == officer.prison_id, OfficerRow.active,
                OfficerRow.role.in_(("monitor", "supervisor"))).order_by(OfficerRow.name,
                                                                         OfficerRow.id)))

    # Raising

    async def process(self, officer: Officer, chosen: list[uuid.UUID] | None
                      ) -> tuple[list[uuid.UUID], int]:
        """Alerts for findings that await review and have none, such as findings older
        than this module. Returns the new alerts and how many findings were skipped."""
        async with transaction(self.sessions, officer.prison_id) as s:
            await lock(s, EVENTS, officer.prison_id)
            query = select(Detection).where(
                Detection.status == "pending_review",
                ~select(Alert.id).where(Alert.detection_id == Detection.id).exists())
            if chosen is not None:
                query = query.where(Detection.id.in_(chosen))
            found = list(await s.scalars(query.order_by(Detection.created_at, Detection.id)
                                         .limit(PROCESS_LIMIT)))
            created = [made for d in found if (made := await raise_alert(
                s, d, officer.id, uuid.UUID(officer.id))) is not None]
            return created, (len(set(chosen)) if chosen is not None else len(found)) - len(created)

    async def help(self, officer: Officer, call_id: uuid.UUID, event_id: uuid.UUID
                   ) -> tuple[Alert, bool]:
        """A prisoner on a live call asked for help. The same event raises one alert.
        It says that help was asked for and never what was said, on any call."""
        async with transaction(self.sessions, officer.prison_id) as s:
            await lock(s, EVENTS, officer.prison_id)
            live = await s.get(LiveSession, call_id)
            if live is None:
                raise missing()
            known = await s.scalar(select(Alert).where(Alert.source_event_id == event_id))
            if known is not None:
                if known.call_id != call_id:
                    raise ApiError(409, "This event ID was used for another call.",
                                   code="event_reused")
                return known, False
            if live.status in ("ending", "ended"):
                raise ApiError(409, "This call has ended.", code="call_ended")
            alert = Alert(prison_id=officer.prison_id, source="help_button", call_id=call_id,
                          source_event_id=event_id, category=HELP, severity="critical",
                          source_at=await now(s))
            s.add(alert)
            await s.flush()
            s.add(AlertHistory(alert_id=alert.id, prison_id=alert.prison_id,
                               actor="device:help_button", officer_id=uuid.UUID(officer.id),
                               action="created", to_status="open",
                               detail={"severity": "critical"}))
            await notify(s, alert.prison_id, "alert.created", **_event(alert))
            await audit.append(s, officer.id, "help_alert_created", f"alert:{alert.id}",
                               {"callId": str(call_id), "eventId": str(event_id)})
            return alert, True

    # Acting

    @asynccontextmanager
    async def _editing(self, officer: Officer, alert_id: uuid.UUID, active: bool = True
                       ) -> AsyncIterator[tuple[AsyncSession, Alert, datetime]]:
        async with transaction(self.sessions, officer.prison_id) as s:
            await lock(s, EVENTS, officer.prison_id)  # one change at a time in a prison
            alert = await s.get(Alert, alert_id)
            if alert is None:
                raise missing()
            if active and alert.status in CLOSED:
                raise ApiError(409, "This alert is closed.", code="alert_closed")
            yield s, alert, await now(s)

    async def _record(self, s: AsyncSession, alert: Alert, officer: Officer, action: str,
                      at: datetime, *, before: str | None = None, event: str | None = None,
                      note: str | None = None, **detail: Any) -> None:
        alert.updated_at = at
        await s.flush()
        s.add(AlertHistory(alert_id=alert.id, prison_id=alert.prison_id, actor=officer.id,
                           officer_id=uuid.UUID(officer.id), action=action, from_status=before,
                           to_status=alert.status if before else None, note=note, detail=detail))
        if event:
            await notify(s, alert.prison_id, event, change=action, **_event(alert))
        await audit.append(s, officer.id, f"alert_{action}", f"alert:{alert.id}",
                           {"callId": str(alert.call_id), "status": alert.status, **detail})

    @staticmethod
    def _expect(alert: Alert, *allowed: str) -> str:
        if alert.status not in allowed:
            raise ApiError(409, f"This alert is {alert.status.replace('_', ' ')}. "
                           "Refresh and try again.", code="invalid_transition")
        return alert.status

    @staticmethod
    def _mine(alert: Alert, officer: Officer) -> bool:
        return alert.assigned_to == uuid.UUID(officer.id)

    async def acknowledge(self, officer: Officer, alert_id: uuid.UUID) -> Alert:
        """The officer takes the alert. The second of two officers gets a 409."""
        async with self._editing(officer, alert_id) as (s, alert, at):
            before = self._expect(alert, "open")
            if alert.assigned_to is None:
                alert.assigned_to, alert.assigned_at = uuid.UUID(officer.id), at
            elif not self._mine(alert, officer):
                raise ApiError(403, "This alert is assigned to another officer.",
                               code="not_assigned")
            alert.status, alert.acknowledged_at = "acknowledged", at
            await self._record(s, alert, officer, "acknowledged", at, before=before,
                               event="alert.acknowledged", assignedTo=str(alert.assigned_to))
            return alert

    async def assign(self, officer: Officer, alert_id: uuid.UUID, to: uuid.UUID,
                     note: str | None) -> Alert:
        """A supervisor gives it to anyone here; a monitor may take one nobody has."""
        async with self._editing(officer, alert_id) as (s, alert, at):
            if officer.role != "supervisor" and not (
                    alert.assigned_to is None and to == uuid.UUID(officer.id)):
                raise ApiError(403, "Only a supervisor can assign an alert to someone else.",
                               code="needs_supervisor")
            target = await assignee(s, officer, to)
            if alert.assigned_to == to:
                raise ApiError(409, "This officer already has the alert.",
                               code="already_assigned")
            if alert.status == "escalated" and target.role != "supervisor":
                raise ApiError(422, "An escalated alert goes to a supervisor.",
                               code="needs_supervisor")
            previous = str(alert.assigned_to) if alert.assigned_to else None
            alert.assigned_to, alert.assigned_at = to, at
            await self._record(s, alert, officer, "assigned", at, event="alert.assigned",
                               note=note, assignedFrom=previous, assignedTo=str(to))
            return alert

    async def start_review(self, officer: Officer, alert_id: uuid.UUID) -> Alert:
        """The owner begins; a supervisor may take up an escalated alert."""
        async with self._editing(officer, alert_id) as (s, alert, at):
            before = self._expect(alert, "acknowledged", "escalated")
            detail: dict[str, Any] = {}
            if before == "escalated":
                if officer.role != "supervisor":
                    raise ApiError(403, "An escalated alert waits for a supervisor.",
                                   code="needs_supervisor")
                if not self._mine(alert, officer):
                    detail = {"assignedFrom": str(alert.assigned_to) if alert.assigned_to
                              else None, "assignedTo": officer.id}
                    alert.assigned_to, alert.assigned_at = uuid.UUID(officer.id), at
            elif not self._mine(alert, officer):
                raise ApiError(403, "Only the assigned officer can start the review.",
                               code="not_assigned")
            alert.status, alert.review_started_at = "under_review", at
            await self._record(s, alert, officer, "review_started", at, before=before,
                               event="alert.updated", **detail)
            return alert

    async def evidence_viewed(self, officer: Officer, alert_id: uuid.UUID) -> None:
        async with self._editing(officer, alert_id, active=False) as (s, alert, _):
            s.add(AlertHistory(alert_id=alert.id, prison_id=alert.prison_id, actor=officer.id,
                               officer_id=uuid.UUID(officer.id), action="evidence_viewed"))

    async def note(self, officer: Officer, alert_id: uuid.UUID, note: str) -> Alert:
        async with self._editing(officer, alert_id) as (s, alert, at):
            if officer.role != "supervisor" and not self._mine(alert, officer):
                raise not_yours("add notes")
            await self._record(s, alert, officer, "note", at, note=note)
            return alert

    async def escalate(self, officer: Officer, alert_id: uuid.UUID, reason: str) -> Alert:
        async with self._editing(officer, alert_id) as (s, alert, at):
            before = self._expect(alert, "open", "acknowledged", "under_review")
            if officer.role != "supervisor" and not self._mine(alert, officer):
                raise not_yours("escalate this alert")
            alert.status, alert.escalated_at = "escalated", at
            await self._record(s, alert, officer, "escalated", at, before=before,
                               event="alert.escalated", note=reason)
            return alert

    async def close(self, officer: Officer, alert_id: uuid.UUID, assessment: str, reason: str
                    ) -> Alert:
        """A person's decision about one alert. It is not a finding about anyone."""
        async with self._editing(officer, alert_id) as (s, alert, at):
            before = self._expect(alert, "under_review", "escalated")
            if before == "escalated" and officer.role != "supervisor":
                raise ApiError(403, "Only a supervisor can close an escalated alert.",
                               code="needs_supervisor")
            if before == "under_review" and not self._mine(alert, officer):
                raise ApiError(403, "Only the assigned officer can close this alert.",
                               code="not_assigned")
            if alert.detection_id is not None:
                newest = select(func.max(DetectionEvidence.created_at)).where(
                    DetectionEvidence.detection_id == alert.detection_id).scalar_subquery()
                if not await s.scalar(select(AlertHistory.id).where(
                        AlertHistory.alert_id == alert.id,
                        AlertHistory.action == "evidence_viewed",
                        AlertHistory.officer_id == uuid.UUID(officer.id),
                        or_(newest.is_(None), AlertHistory.created_at >= newest)).limit(1)):
                    raise ApiError(422, "Open the evidence, including its newest lines, before "
                                   "deciding.", code="evidence_not_reviewed")
            alert.status = "dismissed" if assessment == "false_alarm" else "resolved"
            alert.assessment, alert.closure_reason = assessment, reason
            alert.closed_at, alert.closed_by = at, uuid.UUID(officer.id)
            await self._record(s, alert, officer, alert.status, at, before=before,
                               event="alert.updated", note=reason, assessment=assessment)
            await self._review_finding(s, alert, officer, at)
            return alert

    async def _review_finding(self, s: AsyncSession, alert: Alert, officer: Officer,
                              at: datetime) -> None:
        """Module 3's one review of the finding, unless someone already gave it."""
        outcome = REVIEW.get(alert.assessment or "")
        if alert.detection_id is None or outcome is None:
            return
        done = await s.scalar(update(Detection).where(
            Detection.id == alert.detection_id, Detection.status == "pending_review").values(
            status="reviewed", review_outcome=outcome, reviewed_by=uuid.UUID(officer.id),
            reviewed_at=at, review_note=alert.closure_reason, updated_at=at)
            .returning(Detection.id))
        if done is not None:
            await audit.append(s, officer.id, "detection_reviewed", f"detection:{done}", {
                "callId": str(alert.call_id), "outcome": outcome, "category": alert.category,
                "severity": alert.severity, "alertId": str(alert.id)})
