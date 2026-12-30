"""Module 4 storage: incidents, which an officer opens from related alerts.

An incident groups alerts that a person has taken up. It points at their evidence
and copies none of it, so closing an incident leaves every finding as it was.
"""
from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import audit
from .alerts import EVENTS, assignee, missing, not_yours, notify, now
from .auth import Officer
from .db import Sessions, transaction
from .detection import FOUND_CATEGORIES, SEVERITIES
from .errors import ApiError
from .models import Alert, AlertHistory, DetectionEvidence, Incident, IncidentAlert, IncidentHistory
from .records import lock

INCIDENT_STATUSES = ("open", "in_progress", "resolved", "closed")
INCIDENT_CATEGORIES = (*FOUND_CATEGORIES, "help_request", "other")
MOVES = {"open": ("in_progress", "resolved", "closed"),
         "in_progress": ("resolved", "closed"),
         "resolved": ("in_progress", "closed"), "closed": ()}
MAX_ALERTS = 200  # in one incident


@dataclass
class IncidentDetail:
    incident: Incident
    alerts: list[Alert]
    evidence: list[DetectionEvidence]


def _event(incident: Incident) -> dict[str, Any]:
    return {"incidentId": str(incident.id), "category": incident.category,
            "severity": incident.severity, "status": incident.status,
            "assignedTo": str(incident.assigned_to)}


class ApiIncidents:
    def __init__(self, sessions: Sessions) -> None:
        self.sessions = sessions

    # Reading

    async def listing(self, officer: Officer, filters: dict[str, Any], limit: int,
                      before: tuple[datetime, uuid.UUID] | None) -> list[Incident]:
        query = select(Incident)
        for name in ("severity", "status"):
            if filters.get(name):
                query = query.where(getattr(Incident, name).in_(filters[name]))
        for name in ("category", "assigned_to"):
            if filters.get(name) is not None:
                query = query.where(getattr(Incident, name) == filters[name])
        if filters.get("alert_id") is not None:
            query = query.where(Incident.id.in_(select(IncidentAlert.incident_id).where(
                IncidentAlert.alert_id == filters["alert_id"])))
        if before is not None:
            query = query.where(or_(Incident.created_at < before[0], and_(
                Incident.created_at == before[0], Incident.id < before[1])))
        async with transaction(self.sessions, officer.prison_id) as s:
            rows = list(await s.scalars(query.order_by(
                Incident.created_at.desc(), Incident.id.desc()).limit(limit)))
            await audit.append(s, officer.id, "incidents_list", f"prison:{officer.prison_id}", {
                "count": len(rows), **{k: str(v) for k, v in filters.items() if v}})
            return rows

    async def _alerts(self, s: AsyncSession, incident_id: uuid.UUID) -> list[Alert]:
        return list(await s.scalars(select(Alert).join(
            IncidentAlert, IncidentAlert.alert_id == Alert.id).where(
            IncidentAlert.incident_id == incident_id)
            .order_by(IncidentAlert.linked_at, Alert.created_at, Alert.id)))

    async def detail(self, officer: Officer, incident_id: uuid.UUID,
                     action: str | None = "incident_open") -> IncidentDetail:
        async with transaction(self.sessions, officer.prison_id) as s:
            incident = await s.get(Incident, incident_id)
            if incident is None:
                raise missing()
            alerts = await self._alerts(s, incident_id)
            evidence = list(await s.scalars(select(DetectionEvidence).where(
                DetectionEvidence.detection_id.in_([a.detection_id for a in alerts
                                                    if a.detection_id is not None]))
                .order_by(DetectionEvidence.detection_id, DetectionEvidence.start_ms,
                          DetectionEvidence.id)))
            if action:
                await audit.append(s, officer.id, action, f"incident:{incident_id}")
            return IncidentDetail(incident, alerts, evidence)

    async def history(self, officer: Officer, incident_id: uuid.UUID) -> list[IncidentHistory]:
        async with transaction(self.sessions, officer.prison_id) as s:
            if await s.get(Incident, incident_id) is None:
                raise missing()
            rows = list(await s.scalars(select(IncidentHistory).where(
                IncidentHistory.incident_id == incident_id).order_by(IncidentHistory.id)))
            await audit.append(s, officer.id, "incident_history_open", f"incident:{incident_id}")
            return rows

    # Acting

    @asynccontextmanager
    async def _editing(self, officer: Officer, incident_id: uuid.UUID, what: str
                       ) -> AsyncIterator[tuple[AsyncSession, Incident, datetime]]:
        """The assigned officer or a supervisor, on an incident that is not closed."""
        async with transaction(self.sessions, officer.prison_id) as s:
            await lock(s, EVENTS, officer.prison_id)
            incident = await s.get(Incident, incident_id)
            if incident is None:
                raise missing()
            if officer.role != "supervisor" and incident.assigned_to != uuid.UUID(officer.id):
                raise not_yours(what)
            if incident.status == "closed":
                raise ApiError(409, "This incident is closed.", code="incident_closed")
            yield s, incident, await now(s)

    async def _record(self, s: AsyncSession, incident: Incident, officer: Officer, action: str,
                      at: datetime, *, before: str | None = None, event: str | None = None,
                      note: str | None = None, extra: dict[str, Any] | None = None,
                      **detail: Any) -> None:
        """`extra` is kept in the history only: officers' text stays out of the audit log."""
        incident.updated_at = at
        await s.flush()
        s.add(IncidentHistory(
            incident_id=incident.id, prison_id=incident.prison_id, actor=officer.id,
            officer_id=uuid.UUID(officer.id), action=action, from_status=before,
            to_status=incident.status if before else None, note=note,
            detail={**detail, **(extra or {})}))
        if event:
            await notify(s, incident.prison_id, event, change=action, **_event(incident))
        await audit.append(s, officer.id, f"incident_{action}", f"incident:{incident.id}",
                           {"status": incident.status, **detail})

    async def _linkable(self, s: AsyncSession, ids: Sequence[uuid.UUID]) -> list[Alert]:
        found = {a.id: a for a in await s.scalars(select(Alert).where(Alert.id.in_(ids)))}
        if len(found) != len(set(ids)):  # unknown, or another prison's: the same answer
            raise ApiError(422, "One or more alerts were not found.", code="unknown_alert")
        for alert in found.values():
            if alert.status == "open":
                raise ApiError(409, "An officer must take up each alert first.",
                               code="alert_not_acknowledged")
            if alert.status == "dismissed":
                raise ApiError(409, "A dismissed alert cannot join an incident.",
                               code="alert_dismissed")
        return [found[i] for i in dict.fromkeys(ids)]

    async def _link(self, s: AsyncSession, incident: Incident, alerts: list[Alert],
                    officer: Officer) -> None:
        actor = uuid.UUID(officer.id)
        for alert in alerts:
            s.add(IncidentAlert(incident_id=incident.id, alert_id=alert.id,
                                prison_id=incident.prison_id, linked_by=actor))
            s.add(AlertHistory(alert_id=alert.id, prison_id=alert.prison_id, actor=officer.id,
                               officer_id=actor, action="incident_linked",
                               detail={"incidentId": str(incident.id)}))
        await s.flush()

    async def create(self, officer: Officer, title: str, description: str,
                     alert_ids: list[uuid.UUID], category: str | None, severity: str | None,
                     assigned_to: uuid.UUID | None) -> uuid.UUID:
        """Only an officer opens an incident; no code does so by itself."""
        me = uuid.UUID(officer.id)
        async with transaction(self.sessions, officer.prison_id) as s:
            await lock(s, EVENTS, officer.prison_id)
            if assigned_to not in (None, me):
                if officer.role != "supervisor":
                    raise ApiError(403, "Only a supervisor can assign an incident to someone "
                                   "else.", code="needs_supervisor")
                assert assigned_to is not None
                await assignee(s, officer, assigned_to)
            alerts = await self._linkable(s, alert_ids)
            worst = max(alerts, key=lambda a: SEVERITIES.index(a.severity))
            incident = Incident(prison_id=officer.prison_id, title=title, description=description,
                                category=category or worst.category,
                                severity=severity or worst.severity,
                                assigned_to=assigned_to or me, created_by=me)
            s.add(incident)
            await s.flush()
            await self._link(s, incident, alerts, officer)
            await self._record(s, incident, officer, "created", await now(s),
                               event="incident.created",
                               alertIds=[str(a.id) for a in alerts],
                               assignedTo=str(incident.assigned_to))
            return incident.id

    async def update(self, officer: Officer, incident_id: uuid.UUID, changes: dict[str, str]
                     ) -> None:
        async with self._editing(officer, incident_id, "change this incident") as (s, row, at):
            before = {k: getattr(row, k) for k, v in changes.items() if getattr(row, k) != v}
            if not before:
                return
            for key in before:
                setattr(row, key, changes[key])
            await self._record(s, row, officer, "updated", at, event="incident.updated",
                               fields=sorted(before),
                               extra={"before": before, "after": {k: changes[k] for k in before}})

    async def link(self, officer: Officer, incident_id: uuid.UUID, alert_ids: list[uuid.UUID]
                   ) -> None:
        """Linking an alert twice changes nothing."""
        async with self._editing(officer, incident_id, "link alerts") as (s, row, at):
            linked = set(await s.scalars(select(IncidentAlert.alert_id).where(
                IncidentAlert.incident_id == incident_id)))
            fresh = [i for i in dict.fromkeys(alert_ids) if i not in linked]
            if not fresh:
                return
            if len(linked) + len(fresh) > MAX_ALERTS:
                raise ApiError(422, f"An incident holds at most {MAX_ALERTS} alerts.",
                               code="too_many_alerts")
            await self._link(s, row, await self._linkable(s, fresh), officer)
            await self._record(s, row, officer, "alert_linked", at, event="incident.updated",
                               alertIds=[str(i) for i in fresh])

    async def assign(self, officer: Officer, incident_id: uuid.UUID, to: uuid.UUID,
                     note: str | None) -> None:
        async with self._editing(officer, incident_id, "assign this incident") as (s, row, at):
            if officer.role != "supervisor":
                raise ApiError(403, "Only a supervisor can reassign an incident.",
                               code="needs_supervisor")
            await assignee(s, officer, to)
            if row.assigned_to == to:
                raise ApiError(409, "This officer already has the incident.",
                               code="already_assigned")
            previous, row.assigned_to = str(row.assigned_to), to
            await self._record(s, row, officer, "assigned", at, event="incident.updated",
                               note=note, assignedFrom=previous, assignedTo=str(to))

    async def note(self, officer: Officer, incident_id: uuid.UUID, note: str) -> None:
        async with self._editing(officer, incident_id, "add notes") as (s, row, at):
            await self._record(s, row, officer, "note", at, note=note)

    async def move(self, officer: Officer, incident_id: uuid.UUID, status: str,
                   reason: str | None) -> None:
        async with self._editing(officer, incident_id, "change its status") as (s, row, at):
            before = row.status
            if status not in MOVES[before]:
                raise ApiError(409, f"An incident cannot go from {before.replace('_', ' ')} to "
                               f"{status.replace('_', ' ')}.", code="invalid_transition")
            reopening = before == "resolved" and status == "in_progress"
            if (status == "closed" or reopening) and officer.role != "supervisor":
                raise ApiError(403, "Only a supervisor can close or reopen an incident.",
                               code="needs_supervisor")
            if reason is None and (status in ("resolved", "closed") or reopening):
                raise ApiError(422, "Give a reason.", code="reason_required")
            row.status = status
            if status == "in_progress":  # an earlier reason stays in the history
                row.closure_reason = row.resolved_at = None
            else:
                row.closure_reason = reason
                if status == "resolved":
                    row.resolved_at = at
                else:
                    row.closed_at = at
            await self._record(s, row, officer, "status_changed", at, before=before,
                               event="incident.status_changed", note=reason)
