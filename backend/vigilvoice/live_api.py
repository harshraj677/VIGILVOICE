"""Live calls: create, join, record the notice, end and read back.

Only calls made through VIGILVOICE rooms exist here. Nothing intercepts a phone
network.
"""

import asyncio
import hashlib
import logging
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, insert, select
from sqlalchemy.exc import IntegrityError

from . import audit
from .auth import Officer, require_monitor
from .config import Settings
from .db import transaction
from .errors import ApiError
from .heartbeat import latest
from .live import ApiLive, monitoring
from .livekit_service import TOKEN_TTL, configured, room_token
from .models import LiveEvent, LiveSession, Transcript, TranscriptSegment, WsTicket
from .provider import explain
from .providers import stand_ins

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/live-sessions")
NOT_FOUND = "Not found"
OPEN_KEY = "live_sessions_open_inmate_key"


@asynccontextmanager
async def database() -> AsyncIterator[None]:
    """Turn a database failure into 503 without saying what failed."""
    try:
        yield
    except (ApiError, IntegrityError):
        raise
    except Exception:
        log.exception("live session request failed")
        raise ApiError(503, "The service is unavailable. Try again.") from None


def livekit_failed(e: Exception) -> ApiError:
    log.warning("LiveKit request failed: %s", type(e).__name__)
    return ApiError(503, "The call service is unavailable. Try again.")


def repo_of(request: Request) -> ApiLive:
    return ApiLive(request.app.state.sessions)


class NewSession(BaseModel):
    model_config = ConfigDict(extra="forbid")
    inmateId: UUID
    contactId: UUID
    authorityRef: str | None = Field(default=None, max_length=200)


class TokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["inmate", "outside", "listener"]


class Notice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    side: Literal["inmate", "outside"]


async def workers_of(request: Request) -> tuple[set[str], datetime, datetime | None]:
    async with database():
        return await repo_of(request).health(request.app.state.settings.worker_stale_s)


async def require_capture(request: Request) -> None:
    """A monitored call may not be opened or joined while nothing can capture it."""
    workers, _, _ = await workers_of(request)
    if not workers:
        raise ApiError(503, "Audio capture is unavailable, so a monitored call cannot "
                       "proceed.", code="no_worker")


def summary(live: LiveSession, monitored: bool, workers: set[str], at: datetime
            ) -> dict[str, Any]:
    def when(value: datetime | None) -> str | None:
        return value.isoformat() if value else None

    return {"sessionId": str(live.call_id), "callId": str(live.call_id), "status": live.status,
            "monitored": monitored, "inmateId": str(live.inmate_id),
            "createdAt": when(live.created_at), "expiresAt": when(live.expires_at),
            "notice": {"inmate": when(live.notice_inmate_at),
                       "outside": when(live.notice_outside_at)},
            "captureStartedAt": when(live.capture_started_at), "endedAt": when(live.ended_at),
            "endReason": live.end_reason, "transcription": live.transcription,
            "monitoring": monitoring(live, monitored, workers, at),
            "failure": live.failure_code, "failedAt": when(live.failed_at),
            "missingAudio": live.missing_audio.split(",") if live.missing_audio else []}


async def described(request: Request, live: LiveSession, monitored: bool) -> dict[str, Any]:
    workers, at, _ = await workers_of(request)
    async with database():
        more = await repo_of(request).overview(live.prison_id, [live.call_id])
    return {**summary(live, monitored, workers, at), **more[live.call_id]}


async def load(request: Request, officer: Officer, call_id: UUID, action: str | None = None
               ) -> tuple[LiveSession, bool]:
    """The session if this prison has it. With `action`, the access is audited."""
    async with database():
        found = await repo_of(request).get(officer.prison_id, call_id,
                                           officer.id if action else None, action or "")
    if found is None:
        raise ApiError(404, NOT_FOUND)
    return found


@router.post("", status_code=201)
async def create(body: NewSession, request: Request,
                 officer: Officer = Depends(require_monitor)) -> dict[str, Any]:
    cfg, rooms, repo = request.app.state.settings, request.app.state.rooms, repo_of(request)
    if not configured(cfg):
        raise ApiError(503, "Live calls are not set up.")

    async def refuse(status: int, reason: str, message: str) -> ApiError:
        async with database():
            await repo.refused(officer.id, body.inmateId, reason)
        return ApiError(status, message, code=reason)

    async with database():
        inmate, contact = await repo.people(officer.prison_id, body.inmateId, body.contactId)
    if inmate is None:
        raise await refuse(404, "unknown_inmate", NOT_FOUND)
    if contact is None or contact.inmate_id != inmate.id:
        raise await refuse(422, "not_a_contact", "That number is not an approved contact.")
    if contact.verified_at is None:
        raise await refuse(422, "contact_not_verified", "That contact is not verified yet.")
    async with database():
        decision = await repo.decide(officer.prison_id, contact)  # not certain: private
    monitored = decision.monitored
    if monitored and cfg.app_env != "development" and not cfg.contact_policy_ref.strip():
        raise await refuse(503, "no_contact_policy", "No approved rule for classifying contacts "
                           "is set, so monitored calls are switched off.")
    if monitored and not (await workers_of(request))[0]:
        raise await refuse(503, "no_worker",
                           "Audio capture is unavailable, so a monitored call cannot start.")
    if monitored and await asyncio.to_thread(request.app.state.uploads.store.full):
        raise await refuse(503, "storage_full",
                           "Storage is full, so a monitored call cannot be recorded or start.")
    authority = (body.authorityRef or "").strip() or None
    if monitored and authority is None:
        raise await refuse(422, "no_authority", "Enter the authority for monitoring this call.")
    if monitored:
        async with database():
            problem = await repo.authority_problem(officer.prison_id, authority)
        if problem:
            raise await refuse(422, problem, "This authority does not permit monitoring now.")

    call_id = uuid4()
    try:
        await rooms.create(str(call_id))
    except Exception as e:
        raise livekit_failed(e) from None
    try:
        async with database():
            await repo.create(officer.prison_id, call_id, inmate.id, contact.id,
                              authority if monitored else None, monitored, officer.id,
                              cfg.live_max_minutes, decision.reason)
    except BaseException as e:
        try:
            await rooms.delete(str(call_id))
        except Exception:
            log.warning("could not remove the room of call %s", call_id)
        if isinstance(e, IntegrityError):
            if OPEN_KEY in str(e.orig):
                raise await refuse(409, "already_in_call",
                                   "This inmate already has an open call.") from None
            log.error("call %s: the session could not be saved", call_id)
            raise ApiError(503, "The service is unavailable. Try again.") from None
        raise
    return {**await described(request, *await load(request, officer, call_id)),
            "classification": decision.reason}


@router.get("")
async def history(request: Request, limit: int = Query(50, ge=1, le=200),
                  cursor: str | None = None,
                  officer: Officer = Depends(require_monitor)) -> dict[str, Any]:
    before = None
    if cursor:
        try:
            at, call_id = cursor.split("|")
            moment = datetime.fromisoformat(at.replace(" ", "+"))
            if moment.tzinfo is None:
                raise ValueError
            before = (moment, UUID(call_id))
        except ValueError:
            raise ApiError(422, "The cursor is not valid.") from None
    async with database():
        rows = await repo_of(request).history(officer.prison_id, limit + 1, before)
        async with transaction(request.app.state.sessions) as s:
            await audit.append(s, officer.id, "live_history_viewed", f"prison:{officer.prison_id}")
    last = rows[limit - 1][0] if len(rows) > limit else None
    workers, clock, _ = await workers_of(request)
    async with database():
        more = await repo_of(request).overview(officer.prison_id,
                                               [row[0].call_id for row in rows[:limit]])
    return {"sessions": [{**summary(*row, workers, clock), **more[row[0].call_id]}
                         for row in rows[:limit]],
            "nextCursor": f"{last.created_at.isoformat()}|{last.call_id}" if last else None}


@router.get("/{call_id}")
async def status(call_id: UUID, request: Request,
                 officer: Officer = Depends(require_monitor)) -> dict[str, Any]:
    live, monitored = await load(request, officer, call_id, "live_session_opened")
    async with database():
        tracks, recorded = await repo_of(request).detail(officer.prison_id, call_id)
    return {**await described(request, live, monitored),
            "recorded": recorded,  # then /v1/recordings/{callId}/audio plays it
            "tracks": [{"side": t.side, "startedMs": t.started_ms, "endedMs": t.ended_ms,
                        "audioMs": t.audio_ms, "invalidFrames": t.invalid_frames}
                       for t in tracks]}


@router.post("/{call_id}/tokens")
async def token(call_id: UUID, body: TokenRequest, request: Request,
                officer: Officer = Depends(require_monitor)) -> dict[str, Any]:
    cfg = request.app.state.settings
    if not configured(cfg):
        raise ApiError(503, "Live calls are not set up.")
    live, monitored = await load(request, officer, call_id)
    if live.status in ("ending", "ended") or live.expires_at <= datetime.now(UTC):
        raise ApiError(409, "This call has ended.")
    if monitored:
        await require_capture(request)
    if body.role == "listener":
        if not monitored:
            raise ApiError(403, "This call is private.")
        if live.status not in ("ready", "active"):
            raise ApiError(409, "Record the notice to both sides first.")
        identity = f"officer-{officer.id}"
    else:
        # The devices have no sign-in of their own (gap G7). The signed-in officer who
        # asks for this token vouches for whoever is given it, for this call and side.
        identity = body.role
    listener = body.role == "listener"
    value = room_token(cfg, str(call_id), identity, publish=not listener, hidden=listener)
    async with database():
        async with transaction(request.app.state.sessions) as s:
            await audit.append(s, officer.id, "live_token_issued", f"call:{call_id}",
                               {"role": body.role})
    return {"token": value, "url": cfg.livekit_url, "room": str(call_id), "identity": identity,
            "expiresInSeconds": int(TOKEN_TTL.total_seconds())}


@router.post("/{call_id}/notice")
async def notice(call_id: UUID, body: Notice, request: Request,
                 officer: Officer = Depends(require_monitor)) -> dict[str, Any]:
    """The officer states that this side heard the notice. It does not prove it."""
    _, monitored = await load(request, officer, call_id)
    if not monitored:
        raise ApiError(409, "This call is private and is not monitored.")
    async with database():
        live = await repo_of(request).notice(officer.prison_id, call_id, body.side, officer.id)
    if live is None:
        raise ApiError(409, "This call has ended.")
    return await described(request, live, monitored)


@router.post("/{call_id}/end")
async def end(call_id: UUID, request: Request,
              officer: Officer = Depends(require_monitor)) -> dict[str, Any]:
    """Safe to repeat. The room is deleted, which disconnects everyone."""
    async with database():
        live = await repo_of(request).end(officer.prison_id, call_id, officer.id)
    if live is None:
        raise ApiError(404, NOT_FOUND)
    try:
        await request.app.state.rooms.delete(str(call_id))
    except Exception as e:  # the record is closing; say the room may still be open
        raise livekit_failed(e) from None
    return await described(request, *await load(request, officer, call_id))


@router.get("/{call_id}/events")
async def events(call_id: UUID, request: Request, after: int = Query(0, ge=0),
                 limit: int = Query(200, ge=1, le=500),
                 officer: Officer = Depends(require_monitor)) -> dict[str, Any]:
    """Stored events. They carry segment IDs, not words; see /transcript."""
    await load(request, officer, call_id, "live_events_read")
    async with database():
        async with transaction(request.app.state.sessions, officer.prison_id) as s:
            rows = list(await s.scalars(select(LiveEvent).where(
                LiveEvent.call_id == call_id, LiveEvent.seq > after)
                .order_by(LiveEvent.seq).limit(limit)))
    return {"events": [{**r.payload, "type": r.type, "eventId": r.seq, "callId": str(r.call_id),
                        "at": r.created_at.isoformat()} for r in rows]}


@router.get("/{call_id}/transcript")
async def transcript(call_id: UUID, request: Request, after_index: int = Query(
                         -1, alias="afterIndex", ge=-1, le=2_147_483_646),
                     limit: int = Query(200, ge=1, le=500),
                     officer: Officer = Depends(require_monitor)) -> dict[str, Any]:
    """The lines so far, during a call or after it, in the order they were saved."""
    _, monitored = await load(request, officer, call_id)
    if not monitored:
        raise ApiError(404, "This call is private and has no transcript.")
    async with database():
        async with transaction(request.app.state.sessions, officer.prison_id) as s:
            run = await s.scalar(select(Transcript).where(Transcript.call_id == call_id)
                                 .order_by(Transcript.version.desc()).limit(1))
            rows = [] if run is None else list(await s.scalars(select(TranscriptSegment).where(
                TranscriptSegment.transcript_id == run.id,
                TranscriptSegment.segment_index > after_index)
                .order_by(TranscriptSegment.segment_index).limit(limit)))
            gaps = list(await s.scalars(select(LiveEvent.payload).where(
                LiveEvent.call_id == call_id, LiveEvent.type == "transcript.gap")
                .order_by(LiveEvent.seq)))
            # No content is returned unless this entry is saved.
            await audit.append(s, officer.id, "transcript_open", f"call:{call_id}",
                               {"via": "live"})
    return {"callId": str(call_id), "machineTranscript": True,
            "status": run.status if run else None,
            "segments": [{"id": str(g.id), "index": g.segment_index, "startMs": g.start_time_ms,
                          "endMs": g.end_time_ms, "channel": g.channel, "language": g.lang,
                          "text": g.text, "timing": g.timing} for g in rows],
            "gaps": gaps, "nextAfterIndex": rows[-1].segment_index if rows else after_index}


# Not about one session: /v1/live/...
general = APIRouter(prefix="/v1/live")


def ticket_hash(ticket: str) -> str:
    return hashlib.sha256(ticket.encode()).hexdigest()


@general.post("/ws-tickets", status_code=201)
async def ws_ticket(request: Request,
                    officer: Officer = Depends(require_monitor)) -> dict[str, Any]:
    """A browser cannot send headers on a WebSocket. It signs in here over HTTP and
    sends this ticket as the first message. One use, for a few seconds."""
    seconds = request.app.state.settings.ws_ticket_s
    ticket = secrets.token_urlsafe(32)
    async with database():
        async with transaction(request.app.state.sessions) as s:
            await s.execute(delete(WsTicket).where(WsTicket.expires_at < func.clock_timestamp()))
            await s.execute(insert(WsTicket).values(
                token_hash=ticket_hash(ticket), officer_id=UUID(officer.id),
                expires_at=func.clock_timestamp() + timedelta(seconds=seconds)))
    return {"ticket": ticket, "expiresInSeconds": seconds}


@general.get("/contacts")
async def contacts(request: Request,
                   officer: Officer = Depends(require_monitor)) -> dict[str, Any]:
    """Whom an officer may start a call to. Numbers are cut to their last four digits."""
    async with database():
        rows = await repo_of(request).contacts(officer.prison_id, officer.id)
    return {"contacts": [{"inmateId": str(inmate.id), "prisonerNo": inmate.prisoner_no,
                          "inmateName": inmate.name, "contactId": str(contact.id),
                          "relation": contact.relation, "phoneEnd": contact.phone_e164[-4:],
                          "private": private} for inmate, contact, private in rows]}


def faults(cfg: Settings) -> list[dict[str, str]]:
    """What a worker cannot do because of its setup, such as a refused key (heartbeat.py)."""
    found = []
    for kind, service in (("live", "Live transcription"), ("detection", "AI analysis"),
                          ("upload", "Transcription of recordings")):
        beat = latest(cfg.state_path, kind, cfg.worker_stale_s)
        if beat and beat.fault and beat.alive(datetime.now(UTC), cfg.worker_stale_s):
            found.append({"service": service, "code": beat.fault, "detail": explain(beat.fault)})
    return found


@general.get("/health")
async def health(request: Request,
                 officer: Officer = Depends(require_monitor)) -> dict[str, Any]:
    workers, _, last = await workers_of(request)
    return {"captureAvailable": bool(workers), "workers": len(workers),
            "lastHeartbeatAt": last.isoformat() if last else None,
            "standIns": stand_ins(request.app.state.settings),
            "storageFull": await asyncio.to_thread(request.app.state.uploads.store.full),
            "faults": await asyncio.to_thread(faults, request.app.state.settings)}
