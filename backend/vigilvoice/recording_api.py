"""A recording's audio, and asking for a failed one to be transcribed again.

GET  /v1/recordings/{id}/audio      the original as uploaded; Range requests work,
                                    so a browser <audio> element can seek. Each
                                    request is audited before any byte is sent.
POST /v1/recordings/{id}/reprocess  supervisors only: queue a recording whose
                                    transcription failed. The worker makes the
                                    next transcript version; earlier ones stay.

Own prison only, through the database's row security: another prison's call is
simply not found.
"""

import asyncio
import base64
import logging
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse
from sqlalchemy import func, update

from . import audit
from .auth import Officer, require_reader, require_supervisor
from .db import transaction
from .errors import ApiError
from .models import Call
from .records import CallRecord
from .upload import sniff

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/recordings/{call_id}")

MEDIA = {"wav": "audio/wav", "ogg": "audio/ogg", "m4a": "audio/mp4", "mp3": "audio/mpeg"}
# A failure that another attempt can fix. Unreadable or damaged files cannot.
AGAIN = ("transcription_failed", "queue_unavailable")
NOT_FOUND = "Not found"


def unavailable() -> ApiError:
    return ApiError(503, "The service is unavailable. Try again.")


def head(path: Path) -> bytes:
    with path.open("rb") as f:
        return f.read(16)


@router.get("/audio")
async def audio(call_id: UUID, request: Request,
                officer: Officer = Depends(require_reader)) -> FileResponse:
    store = request.app.state.uploads.store
    try:
        async with transaction(request.app.state.sessions, officer.prison_id) as s:
            call = await s.get(Call, call_id)
            if call is None:
                raise ApiError(404, NOT_FOUND)
            if not call.monitored or call.audio_key is None or call.audio_sha256 is None:
                raise ApiError(404, "This call has no recording.", code="no_audio")
            path = store.path(call.audio_key)
            try:
                first = await asyncio.to_thread(head, path)
            except FileNotFoundError:
                log.error("call %s: its original is missing", call_id)
                raise ApiError(404, "The recording file is missing. Tell an administrator.",
                               code="audio_missing") from None
            # No byte leaves unless this entry is saved.
            await audit.append(s, officer.id, "recording_audio_read", f"call:{call_id}",
                               {"range": (request.headers.get("range") or "")[:64]})
            digest = base64.b64encode(bytes.fromhex(call.audio_sha256)).decode()
    except ApiError:
        raise
    except Exception:
        log.exception("audio request failed")
        raise unavailable() from None
    kind = sniff(first)
    return FileResponse(
        path, media_type=MEDIA[kind] if kind else "application/octet-stream",
        content_disposition_type="inline",
        headers={"Repr-Digest": f"sha-256=:{digest}:",  # the whole file, as stored
                 "X-Content-Type-Options": "nosniff"})


@router.post("/reprocess", status_code=202)
async def reprocess(call_id: UUID, request: Request,
                    officer: Officer = Depends(require_supervisor)) -> dict[str, Any]:
    try:
        async with transaction(request.app.state.sessions, officer.prison_id) as s:
            call = await s.get(Call, call_id)
            if call is None:
                raise ApiError(404, NOT_FOUND)
            if call.source != "upload":
                raise ApiError(409, "Only an uploaded recording can be transcribed again.",
                               code="not_upload")
            if call.status != "failed":
                raise ApiError(409, "Only a recording whose transcription failed can be "
                                    "transcribed again.", code="not_failed")
            if call.failure_reason not in AGAIN:
                raise ApiError(409, "This file cannot be read or is damaged. Upload it again.",
                               code="cannot_retry")
            previous = {"previousReason": call.failure_reason,
                        "previousFailedAt": call.failed_at.isoformat() if call.failed_at
                        else None}
            won = await s.scalar(
                update(Call).where(Call.id == call_id, Call.status == "failed")
                .values(status="queued", failure_reason=None, failed_at=None,
                        reprocess_requested_at=func.now())
                .returning(Call.id))
            if won is None:  # someone else asked first
                raise ApiError(409, "This recording is already queued.", code="not_failed")
            await audit.append(s, officer.id, "recording_reprocess_requested",
                               f"call:{call_id}", previous)
            s.expire(call)
            await s.refresh(call)
            record = CallRecord.model_validate(call)
    except ApiError:
        raise
    except Exception:
        log.exception("reprocess request failed")
        raise unavailable() from None
    await request.app.state.uploads.enqueue(record, officer)
    return {"callId": str(call_id), "status": "queued"}
