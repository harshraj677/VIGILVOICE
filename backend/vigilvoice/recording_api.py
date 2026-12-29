"""A recording's audio, a check that it is unchanged, and transcribing it again.

GET  /v1/recordings/{id}/audio      the original as uploaded, or a live call's
                                    recording; Range requests work, so a browser
                                    <audio> element can seek. Each request is
                                    audited before any byte is sent.
GET  /v1/recordings/{id}/integrity  hash the stored file again and compare it with
                                    the hash taken when it was saved.
POST /v1/recordings/{id}/reprocess  supervisors only: queue a recording whose
                                    transcription failed. The worker makes the
                                    next transcript version; earlier ones stay.

Own prison only, through the database's row security: another prison's call is
simply not found.
"""

import asyncio
import base64
import logging
from datetime import UTC, datetime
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


@router.get("/integrity")
async def integrity(call_id: UUID, request: Request,
                    officer: Officer = Depends(require_reader)) -> dict[str, Any]:
    """`intact: false` means the file is not the one that was saved, or is gone. It
    does not say who changed it. The stored hash is also in the audit log."""
    store = request.app.state.uploads.store
    try:
        async with transaction(request.app.state.sessions, officer.prison_id) as s:
            call = await s.get(Call, call_id)
            if call is None:
                raise ApiError(404, NOT_FOUND)
            key, stored = call.audio_key, call.audio_sha256
        if key is None or stored is None:
            raise ApiError(404, "This call has no recording.", code="no_audio")
        found: str | None = None
        async with request.app.state.hashing:  # large files: a few at a time
            try:
                found = await asyncio.to_thread(store.sha256, key)
            except FileNotFoundError:
                pass
        problem = "missing" if found is None else None if found == stored else "changed"
        if problem:
            log.error("call %s: its recording is %s", call_id, problem)
        async with transaction(request.app.state.sessions) as s:
            await audit.append(s, officer.id, "recording_integrity_checked",
                               f"call:{call_id}", {"intact": problem is None,
                                                   "problem": problem, "sha256": found})
    except ApiError:
        raise
    except Exception:
        log.exception("integrity request failed")
        raise unavailable() from None
    return {"callId": str(call_id), "intact": problem is None, "problem": problem,
            "storedSha256": stored, "computedSha256": found,
            "checkedAt": datetime.now(UTC).isoformat()}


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
