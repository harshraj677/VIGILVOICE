"""Module 3 API: findings, their evidence, analysis status and human review.

Monitors and supervisors, their own prison only. Every read of a finding or its
evidence is audited. A finding is a preliminary indicator for a person to review;
nothing here acts on it, and a review records a person's judgement only.
"""
from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from .auth import Officer, require_reader
from .code_words import CATEGORY as CODE_WORD
from .db import transaction
from .detection import (FOUND_CATEGORIES, NO_ALTERNATIVE, PRIORITY, SEVERITIES, assess, language_of,
                        place, strength)
from .detection_store import ApiDetections, line_of, shown_transcript
from .errors import ApiError
from .models import Call, Detection, DetectionEvidence, DetectionJob, TranscriptSegment
from .voice_report import state_now

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/detections")
calls_router = APIRouter(prefix="/v1/calls")
NOTICE = ("Preliminary indicator from automatic analysis of an automatic transcript. "
          "Not proof of anything. A person must review the evidence; no action follows "
          "from it automatically.")
NOT_FOUND = "Not found"


@asynccontextmanager
async def database() -> AsyncIterator[None]:
    try:
        yield
    except ApiError:
        raise
    except Exception:
        log.exception("detection request failed")
        raise ApiError(503, "The service is unavailable. Try again.") from None


def repo(request: Request) -> ApiDetections:
    return ApiDetections(request.app.state.sessions)


def why(d: Detection) -> str:
    """The rule that gave the severity, in words."""
    if d.category == CODE_WORD:
        return "Set by the officer who listed these words."
    kinds = {i["kind"] for i in (d.details or {}).get("indicators", [])}
    level, reason = assess(d.category, d.specificity, d.immediacy, d.certainty, d.incomplete,
                           d.explicitness, strength(d.category, kinds))
    if level != d.severity:  # a later window added doubt, or the rules have changed since
        reason = "Set when the passage was first read. It is never lowered automatically"
    return f"{reason}."


def summary(d: Detection) -> dict[str, Any]:
    """No words of the call here: they are in the evidence, whose opening is audited."""
    more = d.details or {}
    return {
        "detectionId": str(d.id), "callId": str(d.call_id), "prisonId": d.prison_id,
        "category": d.category, "severity": d.severity, "explanation": d.explanation,
        "innocentReading": None if d.innocent_reading == NO_ALTERNATIVE else d.innocent_reading,
        "innocentReadingSupported": bool(more.get("alternative")),
        "interpretation": more.get("interpretation") or None,
        "indicators": sorted({i["kind"] for i in more.get("indicators", [])}),
        "spokenLanguage": more.get("language"), "scripts": more.get("scripts", []),
        "foundBy": more.get("source", "model"), "reviewPriority": PRIORITY[d.severity],
        "startMs": d.start_ms, "endMs": d.end_ms,
        "channels": d.channels, "languages": d.languages,
        "certainty": d.certainty, "specificity": d.specificity, "immediacy": d.immediacy,
        # Null in a finding made before migration 0017.
        "explicitness": d.explicitness, "target": d.target, "timeReference": d.time_reference,
        "uncertainty": d.uncertainty, "reviewSteps": d.review_steps, "severityReason": why(d),
        "transcriptIncomplete": d.incomplete, "timesSeen": d.times_seen,
        "model": {"provider": d.provider, "name": d.model_name,
                  "promptVersion": d.prompt_version},
        "status": d.status, "requiresHumanReview": d.status == "pending_review",
        "review": None if d.status == "pending_review" else {
            "outcome": d.review_outcome, "reviewedBy": str(d.reviewed_by),
            "reviewedAt": d.reviewed_at.isoformat() if d.reviewed_at else None,
            "note": d.review_note},
        "createdAt": d.created_at.isoformat(), "updatedAt": d.updated_at.isoformat(),
    }


def evidence(e: DetectionEvidence) -> dict[str, Any]:
    return {"segmentId": str(e.segment_id), "quote": e.quote, "channel": e.channel,
            "startMs": e.start_ms, "endMs": e.end_ms, "language": e.lang,
            "timing": e.timing, "translation": e.translation,
            "translationUnsure": e.translation_unsure}


def placed(e: DetectionEvidence, around: Sequence[TranscriptSegment]) -> dict[str, Any]:
    """A quote with where it stands in its line, and its own time if the words have one."""
    found = next((place(e.quote, line_of(s)) for s in around if s.id == e.segment_id), None)
    if found is None:
        return {**evidence(e), "mark": None}
    return {**evidence(e), "startMs": found.start_ms, "endMs": found.end_ms,
            "timing": found.timing, "language": language_of(found.text, e.lang),
            "mark": {"start": found.start, "end": found.end}}


def marks(d: Detection) -> dict[str, Any]:
    """The exact words behind each indicator, and behind the harmless reading if any."""
    more = d.details or {}
    return {"indicators": more.get("indicators", []), "innocentEvidence": more.get("alternative")}


def line(s: TranscriptSegment) -> dict[str, Any]:
    return {"segmentId": str(s.id), "index": s.segment_index, "channel": s.channel,
            "startMs": s.start_time_ms, "endMs": s.end_time_ms, "text": s.text,
            "language": s.lang, "timing": s.timing}


def cursor_of(value: str | None) -> tuple[datetime, UUID] | None:
    if not value:
        return None
    try:
        at, found = value.split("|")
        moment = datetime.fromisoformat(at.replace(" ", "+"))
        if moment.tzinfo is None:
            raise ValueError
        return moment, UUID(found)
    except ValueError:
        raise ApiError(422, "The cursor is not valid.") from None


@router.get("")
async def listing(request: Request, limit: int = Query(50, ge=1, le=200),
                  cursor: str | None = None,
                  category: Literal[FOUND_CATEGORIES] | None = None,  # type: ignore[valid-type]
                  severity: Literal[SEVERITIES] | None = None,  # type: ignore[valid-type]
                  status: Literal["pending_review", "reviewed"] | None = None,
                  call_id: UUID | None = Query(None, alias="callId"),
                  officer: Officer = Depends(require_reader)) -> dict[str, Any]:
    filters = {"category": category, "severity": severity, "status": status,
               "call_id": call_id}
    async with database():
        rows = await repo(request).listing(officer.prison_id, officer.id, filters, limit + 1,
                                           cursor_of(cursor))
    last = rows[limit - 1] if len(rows) > limit else None
    return {"notice": NOTICE, "detections": [summary(d) for d in rows[:limit]],
            "nextCursor": f"{last.created_at.isoformat()}|{last.id}" if last else None}


@router.get("/{detection_id}")
async def detail(detection_id: UUID, request: Request,
                 officer: Officer = Depends(require_reader)) -> dict[str, Any]:
    async with database():
        found = await repo(request).one(officer.prison_id, officer.id, detection_id)
    if found is None:
        raise ApiError(404, NOT_FOUND)
    d, quotes, _ = found
    return {"notice": NOTICE, **summary(d), "evidence": [evidence(e) for e in quotes],
            "indicatorEvidence": marks(d)}


@router.get("/{detection_id}/evidence")
async def supporting(detection_id: UUID, request: Request,
                     context: int = Query(2, ge=0, le=10),
                     officer: Officer = Depends(require_reader)) -> dict[str, Any]:
    """Each quote, with the final lines around it as stored, so a reviewer can
    judge the quote in its context."""
    async with database():
        found = await repo(request).one(officer.prison_id, officer.id, detection_id, context)
    if found is None:
        raise ApiError(404, NOT_FOUND)
    d, quotes, around = found
    quoted = {e.segment_id for e in quotes}
    return {"notice": NOTICE, "detectionId": str(d.id), "callId": str(d.call_id),
            "evidence": [placed(e, around) for e in quotes], "indicatorEvidence": marks(d),
            "context": [{**line(s), "quoted": s.id in quoted} for s in around]}


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: Literal["concern", "no_concern"]
    note: str = Field(min_length=3, max_length=2000)


@router.post("/{detection_id}/review")
async def review(detection_id: UUID, body: Review, request: Request,
                 officer: Officer = Depends(require_reader)) -> dict[str, Any]:
    """Records a person's judgement. It starts no action: alerts and incidents
    are Module 4, and any decision about a person stays with the prison."""
    note = body.note.strip()
    if len(note) < 3:
        raise ApiError(422, "Write a note of at least 3 characters.")
    async with database():
        result, found = await repo(request).review(officer.prison_id, officer.id, detection_id,
                                                   body.outcome, note)
    if result == "missing" or found is None:
        raise ApiError(404, NOT_FOUND)
    if result == "reviewed":
        raise ApiError(409, "This finding has already been reviewed.", code="already_reviewed")
    return {"notice": NOTICE, **summary(found)}


def job(j: DetectionJob) -> dict[str, Any]:
    return {"jobId": str(j.id), "kind": j.kind, "firstIndex": j.first_index,
            "lastIndex": j.last_index, "run": j.run, "status": j.status, "attempts": j.attempts,
            "invalidOutputs": j.invalid_outputs, "errorCode": j.error_code,
            "findings": j.findings, "rejectedQuotes": j.rejected,
            "model": {"provider": j.provider, "name": j.model_name,
                      "promptVersion": j.prompt_version},
            "providerRequestId": j.provider_request_id,
            "createdAt": j.created_at.isoformat(),
            "finishedAt": j.finished_at.isoformat() if j.finished_at else None}


def overall(call: Call, jobs: Sequence[DetectionJob]) -> str:
    """Where the analysis of a call stands. Once the whole transcript is analysed, the
    windows read while the call was going on no longer count."""
    jobs = [j for j in jobs if j.kind == "full"] or jobs
    asked = call.analysis_requested_at
    states = {j.status for j in jobs}
    if not call.monitored:
        return "not_analysed"  # private: never transcribed, never analysed
    if not jobs:
        return "not_started"
    if states & {"queued", "running"} or (asked and all(j.created_at < asked for j in jobs)):
        return "in_progress"
    return "incomplete" if states & {"failed", "needs_review"} else "done"


@calls_router.get("/{call_id}/analysis")
async def analysis(call_id: UUID, request: Request,
                   officer: Officer = Depends(require_reader)) -> dict[str, Any]:
    async with database():
        found = await repo(request).analysis(officer.prison_id, call_id)
        if found is None:
            raise ApiError(404, NOT_FOUND)
        call, jobs, counts = found
        async with transaction(request.app.state.sessions, officer.prison_id) as s:
            voice = await state_now(s, call, await shown_transcript(s, call),
                                    request.app.state.settings.emotion_enabled)
    states = {s: sum(j.status == s for j in jobs)
              for s in ("queued", "running", "done", "failed", "needs_review")}
    return {"callId": str(call_id), "monitored": call.monitored, "callStatus": call.status,
            "analysis": overall(call, jobs), "voice": voice, "jobs": [job(j) for j in jobs], "jobCounts": states,
            "detections": {"pendingReview": counts.get("pending_review", 0),
                           "reviewed": counts.get("reviewed", 0)}}
