"""Reading transcripts. Monitors and supervisors, their own prison only."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select

from . import audit
from .auth import Officer, require_reader
from .config import Settings
from .db import transaction
from .errors import ApiError
from .providers import usable
from .heartbeat import latest, problem
from .models import Call, Transcript, TranscriptSegment
from .records import WAITING
from .transcripts import OPEN, SHOWN, ApiTranscripts

router = APIRouter(prefix="/v1/recordings/{call_id}/transcript")
MAX_INT = 2_147_483_647
NOT_FOUND = "Not found"


def unavailable() -> ApiError:
    return ApiError(503, "The service is unavailable. Try again.")


def waiting_reason(cfg: Settings) -> str | None:
    """Why no worker will take a waiting recording now. None: one is at work, so the
    recording only waits for its turn or its next try."""
    beat = latest(cfg.state_path, "upload", cfg.worker_stale_s)
    if beat is not None and beat.alive(datetime.now(UTC), cfg.worker_stale_s) \
            and not beat.fault:
        return None
    if not usable(cfg, "file"):
        return "transcription_off"
    return problem(cfg.state_path, "upload") or "worker_not_running"


@router.get("/status")
async def status(call_id: UUID, request: Request,
                 officer: Officer = Depends(require_reader)) -> dict[str, Any]:
    repo = ApiTranscripts(request.app.state.sessions)
    try:
        found = await repo.status(officer.prison_id, call_id)
    except Exception:
        raise unavailable() from None
    if found is None:
        raise ApiError(404, NOT_FOUND)
    call, run, current = found
    waits = call.source == "upload" and call.status in WAITING
    return {"callId": str(call_id), "callStatus": call.status, "currentVersion": current,
            "failureReason": call.failure_reason,
            "waitingReason": waiting_reason(request.app.state.settings) if waits else None,
            "transcription": None if run is None else {
                "status": run.status, "version": run.version, "errorCode": run.error_code,
                "waitingToRetry": run.status in OPEN and run.failures > 0}}


async def _open(request: Request, officer: Officer, call_id: UUID, version: int | None,
                transcript_id: UUID | None, limit: int, from_index: int,
                from_ms: int | None, to_ms: int | None
                ) -> tuple[Transcript, int, list[TranscriptSegment]]:
    """Load a finished transcript and audit the reading in the same transaction."""
    sessions = request.app.state.sessions
    repo = ApiTranscripts(sessions)
    try:
        async with transaction(sessions, officer.prison_id) as s:
            if await s.get(Call, call_id) is None:
                raise ApiError(404, NOT_FOUND)
            run = await repo.find(s, call_id, version, transcript_id)
            if run is None or run.status not in SHOWN:
                asked = version is not None or transcript_id is not None
                if asked and run is None:
                    raise ApiError(404, NOT_FOUND)
                raise ApiError(404, "No transcript yet", code="no_transcript")
            total: int = await s.scalar(select(func.count()).select_from(TranscriptSegment)
                                        .where(TranscriptSegment.transcript_id == run.id)) or 0
            rows: list[TranscriptSegment] = []
            if limit:
                query = select(TranscriptSegment).where(
                    TranscriptSegment.transcript_id == run.id,
                    TranscriptSegment.segment_index >= from_index)
                if from_ms is not None:
                    query = query.where(TranscriptSegment.end_time_ms >= from_ms)
                if to_ms is not None:
                    query = query.where(TranscriptSegment.start_time_ms <= to_ms)
                rows = list(await s.scalars(
                    query.order_by(TranscriptSegment.segment_index).limit(limit + 1)))
            # No content is returned unless this entry is saved.
            await audit.append(s, officer.id, "transcript_open", f"call:{call_id}",
                               {"transcriptId": str(run.id), "version": run.version})
        return run, total, rows
    except ApiError:
        raise
    except Exception:
        raise unavailable() from None


@router.get("")
async def transcript(call_id: UUID, request: Request,
                     version: int | None = Query(None, ge=1, le=MAX_INT),
                     officer: Officer = Depends(require_reader)) -> dict[str, Any]:
    run, total, _ = await _open(request, officer, call_id, version, None, 0, 0, None, None)
    assert run.completed_at
    return {"callId": str(call_id), "transcriptId": str(run.id), "version": run.version,
            "status": run.status, "machineTranscript": True, "provider": run.provider,
            "modelName": run.model_name, "detectedLanguages": run.detected_languages,
            "durationMs": run.audio_duration_ms, "segmentCount": total, "gaps": run.gaps,
            "text": run.full_text, "completedAt": run.completed_at.isoformat()}


def parse_cursor(cursor: str) -> tuple[UUID, int]:
    try:
        transcript_id, index = cursor.split(":")
        number = int(index)
        if not 0 <= number <= MAX_INT:
            raise ValueError
        return UUID(transcript_id), number
    except ValueError:
        raise ApiError(422, "The cursor is not valid.") from None


@router.get("/segments")
async def segments(call_id: UUID, request: Request,
                   limit: int = Query(100, ge=1, le=500), cursor: str | None = None,
                   from_ms: int | None = Query(None, alias="fromMs", ge=0, le=MAX_INT),
                   to_ms: int | None = Query(None, alias="toMs", ge=0, le=MAX_INT),
                   version: int | None = Query(None, ge=1, le=MAX_INT),
                   officer: Officer = Depends(require_reader)) -> dict[str, Any]:
    if from_ms is not None and to_ms is not None and from_ms > to_ms:
        raise ApiError(422, "fromMs is after toMs.")
    transcript_id, start = parse_cursor(cursor) if cursor else (None, 0)
    if transcript_id and version is not None:
        raise ApiError(422, "Send a cursor or a version, not both.")
    run, _, rows = await _open(request, officer, call_id, version, transcript_id, limit, start,
                               from_ms, to_ms)
    more = rows[limit:]
    return {"transcriptId": str(run.id), "version": run.version,
            "segments": [{
                "id": str(g.id), "index": g.segment_index, "startMs": g.start_time_ms,
                "endMs": g.end_time_ms, "speaker": g.speaker_label, "channel": g.channel,
                "language": g.lang, "text": g.text, "words": g.words} for g in rows[:limit]],
            "nextCursor": f"{run.id}:{more[0].segment_index}" if more else None}
