"""Module 3 worker: how the voice sounds in each line of a finished, monitored call.

    python -m vigilvoice.worker emotion

It runs beside the detection worker and waits for nothing but the transcript and the recording.
It opens the recording on this machine, listens to one line at a time and stores what it heard
for the report. No audio is sent anywhere and no finding is changed. A live call is heard once it
has ended, from its recording, each side by itself.
"""
from __future__ import annotations

import asyncio
import logging
import tempfile
import uuid
import wave
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert as upsert

from .config import Settings
from .db import WORKER_ROLE, Sessions, make_app_engine, make_sessions, transaction, verify
from .emotion import RATE, Listener, ModelProblem, Sound, hear, load
from .heartbeat import fault
from .models import Call, Transcript, TranscriptSegment, VoiceEmotions
from .processing import DEMUXER, AudioDecodeError, ToolMissing, run_ffmpeg
from .recording_crypto import Damaged, KeyProblem
from .storage import LocalAudioStore, audio_store
from .upload import sniff

log = logging.getLogger(__name__)
IDLE_S = 2.0
RETRY_S = 30.0
BLOCKED_S = 60.0
RENEW_EVERY = 25  # lines
TEMP_PREFIX = "vigilvoice-work-"  # cleanup.py removes any left by a crash
SIDES = {"inmate": 0, "outside": 1}  # of the stereo recording of a live call


@dataclass(frozen=True)
class Line:
    id: int
    start_ms: int
    end_ms: int
    channel: str
    language: str | None


@dataclass(frozen=True)
class Task:
    transcript_id: uuid.UUID
    attempts: int
    audio_key: str
    audio_sha256: str | None
    live: bool


class WorkerVoices:
    def __init__(self, sessions: Sessions, cfg: Settings) -> None:
        self.sessions, self.cfg = sessions, cfg

    async def schedule(self) -> None:
        """A row for each finished transcript of a monitored call that has a recording."""
        async with transaction(self.sessions) as s:
            due = await s.execute(
                select(Transcript.id, Transcript.prison_id).join(Call, Call.id == Transcript.call_id)
                .outerjoin(VoiceEmotions, VoiceEmotions.transcript_id == Transcript.id)
                .where(Transcript.is_current, Transcript.status.in_(("completed", "partial")),
                       Call.monitored, Call.audio_key.is_not(None),
                       VoiceEmotions.transcript_id.is_(None))
                .order_by(Transcript.completed_at.desc()).limit(50))
            for transcript_id, prison_id in due.all():
                await s.execute(upsert(VoiceEmotions).values(
                    transcript_id=transcript_id, prison_id=prison_id).on_conflict_do_nothing())

    async def _until(self, s: Any, seconds: float) -> Any:
        return (await s.execute(select(func.clock_timestamp()))).scalar_one() + timedelta(
            seconds=seconds)

    async def claim(self, owner: str) -> Task | None:
        """The newest call first: someone may be looking at it."""
        v = VoiceEmotions
        async with transaction(self.sessions) as s:
            row = (await s.execute(
                select(v, Call.audio_key, Call.audio_sha256, Call.source)
                .join(Transcript, Transcript.id == v.transcript_id)
                .join(Call, Call.id == Transcript.call_id)
                .where(or_((v.status == "queued") & (v.next_attempt_at <= func.now()),
                           (v.status == "running") & (v.lease_until < func.now())),
                       Call.audio_key.is_not(None))
                .order_by(Transcript.completed_at.desc()).limit(1)
                .with_for_update(of=v, skip_locked=True))).first()
            if row is None:
                return None
            voice, key, sha256, source = row
            assert key is not None  # the query asked for it
            until = await self._until(s, self.cfg.emotion_lease_s)
            voice.status, voice.lease_owner, voice.lease_until = "running", owner, until
            voice.attempts += 1
            return Task(voice.transcript_id, voice.attempts, key, sha256, source == "live")

    async def lines(self, transcript_id: uuid.UUID) -> list[Line]:
        s_ = TranscriptSegment
        async with transaction(self.sessions) as s:
            rows = await s.execute(select(s_.id, s_.start_time_ms, s_.end_time_ms, s_.channel, s_.lang)
                                   .where(s_.transcript_id == transcript_id)
                                   .order_by(s_.start_time_ms, s_.segment_index))
            return [Line(*r) for r in rows.all()]

    async def _own(self, s: Any, transcript_id: uuid.UUID, owner: str) -> VoiceEmotions | None:
        row: VoiceEmotions | None = await s.get(VoiceEmotions, transcript_id, with_for_update=True)
        return row if row and row.lease_owner == owner else None

    async def renew(self, transcript_id: uuid.UUID, owner: str) -> bool:
        async with transaction(self.sessions) as s:
            row = await self._own(s, transcript_id, owner)
            if row is None:
                return False  # the lease ran out and another worker has it
            row.lease_until = await self._until(s, self.cfg.emotion_lease_s)
            return True

    async def save(self, transcript_id: uuid.UUID, owner: str, model_name: str,
                   lines: dict[str, Any]) -> None:
        async with transaction(self.sessions) as s:
            if row := await self._own(s, transcript_id, owner):
                now = await self._until(s, 0)
                row.lines, row.model_name, row.error_code = lines, model_name, None
                row.status, row.finished_at = "done", now
                row.lease_owner = row.lease_until = None

    async def failed(self, transcript_id: uuid.UUID, owner: str, code: str, *, retry: bool,
                     refund: bool = False) -> None:
        async with transaction(self.sessions) as s:
            if row := await self._own(s, transcript_id, owner):
                now, after = await self._until(s, 0), await self._until(s, RETRY_S)
                row.error_code = code
                row.lease_owner = row.lease_until = None
                if refund:  # the setup is at fault, not this recording
                    row.attempts = max(0, row.attempts - 1)
                if refund or (retry and row.attempts < self.cfg.emotion_max_attempts):
                    row.status, row.next_attempt_at = "queued", after
                else:
                    row.status, row.finished_at = "failed", now


async def prepare(cfg: Settings, store: LocalAudioStore, task: Task, folder: Path) -> Path:
    """The recording as 16 kHz WAV: both sides of a live call, everything else mixed to one."""
    try:
        if task.audio_sha256 != await asyncio.to_thread(store.sha256, task.audio_key):
            raise AudioDecodeError("original_hash_mismatch")
        source = await asyncio.to_thread(store.readable, task.audio_key, folder)
    except FileNotFoundError:
        raise AudioDecodeError("original_missing") from None
    except Damaged:
        raise AudioDecodeError("original_hash_mismatch") from None
    with source.open("rb") as f:
        kind = sniff(f.read(16))
    if kind is None:
        raise AudioDecodeError("unsupported_format")
    wav = folder / "voice.wav"
    await run_ffmpeg(cfg.ffmpeg_path, [
        "-protocol_whitelist", "file,pipe", "-f", DEMUXER[kind], "-i", str(source), "-vn",
        "-ar", str(RATE), "-ac", "2" if task.live else "1", "-c:a", "pcm_s16le", str(wav)],
        cfg.ffmpeg_timeout_s)
    return wav


def cut(wav: Path, line: Line) -> Sound:
    """The sound of one line, from its own side when the call has two."""
    with wave.open(str(wav)) as f:
        channels, total = f.getnchannels(), f.getnframes()
        start = min(total, max(0, line.start_ms * RATE // 1000))
        end = min(total, max(start, line.end_ms * RATE // 1000))
        f.setpos(start)
        data = np.frombuffer(f.readframes(end - start), "<i2").reshape(-1, channels)
    side = SIDES.get(line.channel) if channels == 2 else 0
    sound = data.mean(axis=1) if side is None else data[:, side]
    return sound.astype(np.float32) / 32768


class EmotionWorker:
    def __init__(self, cfg: Settings, store: LocalAudioStore, voices: WorkerVoices,
                 listener: Listener) -> None:
        self.cfg, self.store, self.voices, self.listener = cfg, store, voices, listener
        self.owner = f"listener-{uuid4().hex[:12]}"
        self.blocked = False

    async def run_once(self) -> bool:
        """Listen to one call. False when there was nothing to do now."""
        self.blocked = False
        await self.voices.schedule()
        task = await self.voices.claim(self.owner)
        if task is None:
            return False
        try:
            lines = await self._listen(task)
        except (ToolMissing, KeyProblem) as e:  # nothing is wrong with the recording
            code = "no_tool" if isinstance(e, ToolMissing) else "no_recording_key"
            log.error("voices cannot be heard: %s", code)
            fault("emotion", code)
            self.blocked = True
            await self.voices.failed(task.transcript_id, self.owner, code, retry=True, refund=True)
            return False
        except AudioDecodeError as e:
            log.error("transcript %s: %s", task.transcript_id, e)
            code = str(e) if str(e).startswith(("original_", "unsupported_")) else "unreadable_audio"
            await self.voices.failed(task.transcript_id, self.owner, code, retry=False)
            return True
        except Exception as e:
            log.exception("transcript %s: its voices were not heard", task.transcript_id)
            await self.voices.failed(task.transcript_id, self.owner,
                                     f"error_{type(e).__name__}"[:60], retry=True)
            return True
        fault("emotion", None)
        if lines is not None:
            await self.voices.save(task.transcript_id, self.owner, self.listener.name, lines)
            log.info("transcript %s: %d lines heard", task.transcript_id, len(lines))
        return True

    async def _listen(self, task: Task) -> dict[str, Any] | None:
        found: dict[str, Any] = {}
        lines = await self.voices.lines(task.transcript_id)
        with tempfile.TemporaryDirectory(prefix=TEMP_PREFIX) as folder:  # copies are removed afterwards
            wav = await prepare(self.cfg, self.store, task, Path(folder))
            for i, line in enumerate(lines):
                if i and i % RENEW_EVERY == 0 and not await self.voices.renew(
                        task.transcript_id, self.owner):
                    return None
                sound = await asyncio.to_thread(cut, wav, line)
                heard = await asyncio.to_thread(hear, self.listener, sound, line.language)
                found[str(line.id)] = heard.stored()
        return found

    async def run(self, stop: asyncio.Event,
                  sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        while not stop.is_set():
            try:
                busy = await self.run_once()
            except Exception:
                log.exception("emotion step failed")
                busy = False
            if not busy:
                await sleep(BLOCKED_S if self.blocked else IDLE_S)


async def main() -> int:
    cfg = Settings()
    if not cfg.emotion_enabled:
        raise SystemExit("Set EMOTION_ENABLED=true to run the emotion worker.")
    try:
        listener = await asyncio.to_thread(load, cfg.emotion_model_path, cfg.emotion_threads)
    except ModelProblem as e:
        raise SystemExit(str(e)) from None
    engine = make_app_engine(cfg.worker_database_url, WORKER_ROLE)
    try:
        await verify(engine)
        log.warning("voice emotion: %s. A guess from the sound, for a person to check, never proof",
                    listener.name)
        await EmotionWorker(cfg, audio_store(cfg), WorkerVoices(make_sessions(engine), cfg),
                            listener).run(asyncio.Event())
    finally:
        await engine.dispose()
    return 0
