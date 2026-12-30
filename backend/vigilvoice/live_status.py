"""What really happens on one live call, part by part, for the officer's screen.

Each part is told from what was last observed, never from what was started: a side is
`receiving_audio` only if sound came in the last seconds, and `transcribing` only if words
came back. What nobody observes is `unknown`. No words and no sound are returned.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import distinct_on

from .auth import Officer, require_monitor
from .config import Settings
from .db import transaction
from .heartbeat import Beat, latest
from .live import OPEN
from .live_api import database, load, workers_of
from .livekit_service import SIDES
from .models import (DetectionJob, LiveEvent, LiveParticipant, LivePartial, LiveSession,
                     LiveSideStatus, Transcript, TranscriptionStream, TranscriptSegment)
from .providers import chosen, model_of, switched_on, usable

router = APIRouter(prefix="/v1/live-sessions")
WORDS_FRESH = timedelta(seconds=30)  # after this a side is heard, and not said to be transcribed
REPORT_FRESH = timedelta(seconds=8)  # the worker writes every 2 s
DELAYS = text("""
    SELECT count(*), percentile_cont(0.5) WITHIN GROUP (ORDER BY ms), max(ms), bool_or(rough)
    FROM (SELECT greatest(0, extract(epoch FROM g.created_at - l.capture_started_at) * 1000
                 - g.end_time_ms) AS ms, g.timing <> 'provider' AS rough
          FROM transcript_segments g JOIN transcripts t ON t.id = g.transcript_id
          JOIN live_sessions l ON l.call_id = t.call_id
          WHERE t.call_id = :c AND g.stream_id IS NOT NULL) x""")
ALERT_DELAYS = text("""
    SELECT count(*), percentile_cont(0.5) WITHIN GROUP (ORDER BY ms), max(ms)
    FROM (SELECT extract(epoch FROM a.created_at - max(g.created_at)) * 1000 AS ms
          FROM alerts a JOIN detection_evidence e ON e.detection_id = a.detection_id
          JOIN transcript_segments g ON g.id = e.segment_id
          WHERE a.call_id = :c AND a.source = 'ai' AND g.created_at <= a.created_at
          GROUP BY a.id, a.created_at) x""")


def side_stage(live: LiveSession, monitored: bool, party: LiveParticipant | None,
               row: LiveSideStatus | None, words_at: datetime | None, at: datetime,
               audio_warn_s: float) -> str:
    """One word for one side, from the first thing that is missing."""
    if not monitored:
        return "private"
    if live.status not in OPEN:
        return "session_ended"
    if not (live.notice_inmate_at and live.notice_outside_at):
        return "waiting_for_authorisation"
    if party is None or not party.connected:
        return "disconnected" if party and party.joins else "connecting"
    if row is None or at - row.updated_at > REPORT_FRESH:
        return "connecting" if row is None else "unknown"
    if row.last_audio_at is None or at - row.last_audio_at > timedelta(
            seconds=audio_warn_s) + REPORT_FRESH / 2:
        return "no_audio"
    if row.provider_state in ("off", "stopped"):
        return "provider_unavailable"
    if row.provider_state == "retrying":
        return "reconnecting"
    if words_at is not None and at - words_at <= WORDS_FRESH:
        return "transcribing"
    return "receiving_audio"


def why(row: LiveSideStatus | None, error: str | None) -> str | None:
    """A fixed code. The provider's own error says more than `transcription_unavailable`."""
    if row is None or row.provider_state in ("idle", "open"):
        return None
    if row.provider_reason in (None, "transcription_unavailable", "transcription_failed") and error:
        return error.partition(":")[0]
    return row.provider_reason


def carried(beat: Beat | None, call_id: UUID, stale_s: float) -> dict[str, Any]:
    """The SIP bridge, by its heartbeat file. It has none unless started with --state-path."""
    if beat is None:
        return {"state": "unknown", "exchange": None, "sides": {}}
    if not beat.alive(datetime.now(UTC), stale_s):
        return {"state": "offline", "exchange": None, "sides": {}}
    parties = beat.about.get("parties") or []
    return {"state": "running", "exchange": bool(beat.about.get("exchange")),
            "sides": {p["side"]: p.get("lastAudioAt") for p in parties
                      if isinstance(p, dict) and p.get("callId") == str(call_id)}}


def iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def delays(row: Any) -> dict[str, Any] | None:
    return {"count": row[0], "medianMs": round(row[1]), "maxMs": round(row[2])} if row[0] else None


def detector(cfg: Settings) -> str:
    if not switched_on(cfg, "detection"):
        return "switched_off"
    if not usable(cfg, "detection"):
        return "no_key"
    beat = latest(cfg.state_path, "detection", cfg.worker_stale_s)
    if beat is None:
        return "unknown"
    return "running" if beat.alive(datetime.now(UTC), cfg.worker_stale_s) else "offline"


@router.get("/{call_id}/pipeline")
async def pipeline(call_id: UUID, request: Request,
                   officer: Officer = Depends(require_monitor)) -> dict[str, Any]:
    cfg: Settings = request.app.state.settings
    live, monitored = await load(request, officer, call_id)
    workers, at, _ = await workers_of(request)
    async with database():
        async with transaction(request.app.state.sessions, officer.prison_id) as s:
            rows = {r.side: r for r in await s.scalars(select(LiveSideStatus).where(
                LiveSideStatus.call_id == call_id))}
            people = {p.side: p for p in await s.scalars(select(LiveParticipant).where(
                LiveParticipant.call_id == call_id))}
            errors = {t.channel: t.error_code for t in await s.scalars(
                select(TranscriptionStream).ext(distinct_on(TranscriptionStream.channel))
                .where(TranscriptionStream.call_id == call_id)
                .order_by(TranscriptionStream.channel, TranscriptionStream.id.desc()))}
            finals = dict((await s.execute(
                select(TranscriptSegment.channel, func.max(TranscriptSegment.created_at))
                .join(Transcript, Transcript.id == TranscriptSegment.transcript_id)
                .where(Transcript.call_id == call_id)
                .group_by(TranscriptSegment.channel))).all())
            partials = {p.channel: p.updated_at for p in await s.scalars(
                select(LivePartial).where(LivePartial.call_id == call_id))}
            last_event = await s.scalar(select(func.max(LiveEvent.created_at)).where(
                LiveEvent.call_id == call_id, LiveEvent.type.like("transcript.%")))
            jobs = (await s.execute(select(
                func.count().filter(DetectionJob.status.in_(("queued", "running"))),
                func.count().filter(DetectionJob.status.in_(("failed", "needs_review"))),
                func.max(DetectionJob.finished_at)).where(
                DetectionJob.call_id == call_id))).one()
            failing = await s.scalar(select(DetectionJob.error_code).where(
                DetectionJob.call_id == call_id, DetectionJob.error_code.is_not(None),
                DetectionJob.status != "done").order_by(DetectionJob.id.desc()).limit(1))
            lines = (await s.execute(DELAYS, {"c": call_id})).one()
            raised = (await s.execute(ALERT_DELAYS, {"c": call_id})).one()
    bridge = carried(latest(cfg.state_path, "bridge", cfg.worker_stale_s), call_id,
                     cfg.worker_stale_s)

    def side(name: str) -> dict[str, Any]:
        row = rows.get(name)
        heard = [x for x in (finals.get(name), partials.get(name)) if x]
        words_at = max(heard, default=None)
        return {"side": name,
                "stage": side_stage(live, monitored, people.get(name), row, words_at, at,
                                    cfg.audio_warn_s),
                "reason": why(row, errors.get(name)),
                "session": row.provider_state if row else None,
                "onBridge": name in bridge["sides"],
                "lastBridgeAudioAt": bridge["sides"].get(name),
                "framesReceived": row.frames if row else 0, "audioMs": row.audio_ms if row else 0,
                "framesDiscarded": row.discarded_frames if row else 0,
                "untranscribedMs": row.untranscribed_ms if row else 0,
                "waitingMs": row.waiting_ms if row else 0,
                "lastAudioAt": iso(row.last_audio_at if row else None),
                "lastSoundAt": iso(row.last_sound_at if row else None),
                "lastWordsAt": iso(words_at)}

    joined = bool(live.status == "active" and live.capture_confirmed_at
                  and live.lease_owner in workers)
    return {"callId": str(call_id), "checkedAt": at.isoformat(),
            "bridge": {"state": bridge["state"], "exchange": bridge["exchange"]},
            "room": "ended" if live.status not in OPEN else "private" if not monitored
            else "connected" if joined else "waiting" if live.status == "waiting"
            else "connecting" if workers else "no_worker",
            "provider": {"name": chosen(cfg, "live").lower(), "model": model_of(cfg, "live")},
            "sides": [side(x) for x in SIDES],
            "lastTranscriptEventAt": iso(last_event),
            "detection": {"state": detector(cfg), "waiting": jobs[0], "failed": jobs[1],
                          "lastFinishedAt": iso(jobs[2]), "reason": failing},
            "delays": {"lines": {**d, "estimated": bool(lines[3])} if (d := delays(lines)) else None,
                       "alerts": delays(raised)},
            "recordsAudio": cfg.live_recording_enabled}
