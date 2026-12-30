"""Transcripts in PostgreSQL.

ApiTranscripts reads one prison. WorkerTranscripts records every paid request
before it is made, so attempts and spending survive a crash.
"""

import random
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from . import audit
from .assembly import PartResult, assemble, gaps
from .db import Sessions, transaction
from .models import Call, Transcript, TranscriptionPart, TranscriptSegment
from .records import WAITING, lock
from .transcribe import Transcription, Word

OPEN = ("pending", "processing")
SHOWN = ("completed", "partial")
SENT_LAST_DAY = text("""
    SELECT coalesce(sum((end_time_ms - start_time_ms)::bigint *
        (SELECT count(*) FROM unnest(sent_at) s WHERE s > now() - interval '24 hours')), 0)
    FROM transcription_parts""")


@dataclass(frozen=True)
class Limits:
    max_attempts: int = 5
    retry_base_s: float = 30
    lease_s: float = 900
    daily_audio_ms: int = 120 * 60_000


@dataclass(frozen=True)
class Claim:
    attempt: int
    previous_error: str | None


def backoff(base_s: float, attempt: int) -> timedelta:
    """30 s, 1, 2, 4 minutes, each with up to 20% extra."""
    return timedelta(seconds=base_s * 2 ** (attempt - 1) * (1 + random.random() * 0.2))


async def _now(s: AsyncSession) -> datetime:
    value: datetime = (await s.execute(text("SELECT clock_timestamp()"))).scalar_one()
    return value


class WorkerTranscripts:
    ACTOR = "system:upload-worker"

    def __init__(self, sessions: Sessions, limits: Limits) -> None:
        self.sessions, self.limits = sessions, limits

    async def open_or_latest(self, call_id: UUID, prison_id: str, provider: str,
                             model: str, again_after: datetime | None = None) -> Transcript:
        """The run to work on. A run is made if the call has none, or if a supervisor
        asked again (`again_after`) after the latest one failed."""
        async with transaction(self.sessions) as s:
            await lock(s, 3, str(call_id))
            run = await s.scalar(select(Transcript).where(Transcript.call_id == call_id)
                                 .order_by(Transcript.version.desc()).limit(1))
            again = (run is not None and run.status == "failed" and again_after is not None
                     and run.created_at < again_after)
            if run is None or again:
                version = 1 if run is None else run.version + 1
                run = Transcript(call_id=call_id, prison_id=prison_id, version=version,
                                 provider=provider, model_name=model)
                s.add(run)
                await s.flush()
                await s.refresh(run)
            return run

    async def waiting(self, run: Transcript) -> bool:
        """True while an earlier unexpected failure is still backing off."""
        async with transaction(self.sessions) as s:
            return run.next_attempt_at > await _now(s)

    async def parts(self, transcript_id: UUID) -> list[TranscriptionPart]:
        async with transaction(self.sessions) as s:
            return list(await s.scalars(select(TranscriptionPart).where(
                TranscriptionPart.transcript_id == transcript_id)
                .order_by(TranscriptionPart.part_index)))

    async def add_parts(self, transcript_id: UUID, duration_ms: int,
                        ranges: list[tuple[int, int]]) -> list[TranscriptionPart]:
        """Saved once. Later runs reuse them, so a part is the same every time."""
        async with transaction(self.sessions) as s:
            await lock(s, 3, str(transcript_id))
            exists = await s.scalar(select(func.count()).select_from(TranscriptionPart).where(
                TranscriptionPart.transcript_id == transcript_id))
            if not exists:
                await s.execute(update(Transcript).where(Transcript.id == transcript_id)
                                .values(audio_duration_ms=duration_ms))
                s.add_all([TranscriptionPart(transcript_id=transcript_id, part_index=i,
                                             start_time_ms=a, end_time_ms=b)
                           for i, (a, b) in enumerate(ranges)])
        return await self.parts(transcript_id)

    async def can_send(self, parts: list[TranscriptionPart]) -> bool:
        """Cheap check made before converting audio."""
        async with transaction(self.sessions) as s:
            now = await _now(s)
            used = (await s.execute(SENT_LAST_DAY)).scalar_one()
        return any(used + p.end_time_ms - p.start_time_ms <= self.limits.daily_audio_ms
                   for p in parts if self._due(p, now) and p.attempts < self.limits.max_attempts)

    def _due(self, part: TranscriptionPart, now: datetime) -> bool:
        if part.status == "pending":
            return part.next_attempt_at <= now
        return part.status == "sending" and part.lease_until is not None and part.lease_until < now

    async def fail_exhausted(self, transcript_id: UUID) -> None:
        """A worker that died during the last attempt leaves its part sending."""
        async with transaction(self.sessions) as s:
            await s.execute(update(TranscriptionPart).where(
                TranscriptionPart.transcript_id == transcript_id,
                TranscriptionPart.status == "sending",
                TranscriptionPart.lease_until < func.clock_timestamp(),
                TranscriptionPart.attempts >= self.limits.max_attempts)
                .values(status="failed", lease_until=None, error_code="attempts_spent"))

    async def claim(self, run: Transcript, index: int) -> Claim | None:
        """Count the request and the audio before it is sent. None: do not send."""
        async with transaction(self.sessions) as s:
            await lock(s, 4, "transcription-budget")
            part = await s.get(TranscriptionPart, (run.id, index))
            now = await _now(s)
            if part is None or not self._due(part, now) or part.attempts >= self.limits.max_attempts:
                return None
            used = (await s.execute(SENT_LAST_DAY)).scalar_one()
            if used + part.end_time_ms - part.start_time_ms > self.limits.daily_audio_ms:
                return None
            claim = Claim(part.attempts + 1, part.error_code)
            part.status, part.attempts = "sending", claim.attempt
            part.sent_at = [*part.sent_at, now]
            part.lease_until = now + timedelta(seconds=self.limits.lease_s)
            started = await s.scalar(update(Transcript).where(
                Transcript.id == run.id, Transcript.status == "pending")
                .values(status="processing", processing_started_at=now).returning(Transcript.id))
            if started:
                await audit.append(s, self.ACTOR, "transcription_started", f"call:{run.call_id}",
                                   {"transcriptId": str(run.id), "version": run.version,
                                    "model": run.model_name})
            return claim

    async def _settle_part(self, run_id: UUID, index: int, attempt: int,
                           **values: object) -> None:
        """Only the holder of this attempt may write its result."""
        async with transaction(self.sessions) as s:
            await s.execute(update(TranscriptionPart).where(
                TranscriptionPart.transcript_id == run_id, TranscriptionPart.part_index == index,
                TranscriptionPart.attempts == attempt, TranscriptionPart.status == "sending")
                .values(lease_until=None, **values))

    async def succeeded(self, run_id: UUID, index: int, attempt: int,
                        result: Transcription, provider: str, model: str) -> None:
        async with transaction(self.sessions) as s:
            await lock(s, 3, str(run_id))
            run = await s.get(Transcript, run_id)
            part = await s.scalar(select(TranscriptionPart).where(
                TranscriptionPart.transcript_id == run_id, TranscriptionPart.part_index == index))
            current = part and part.status == "sending" and part.attempts == attempt
            if run is not None and run.status in OPEN and current \
                    and provider not in run.provider.split("+"):
                # Another provider than the run was opened for: a fallback, or a new setting.
                done = await s.scalar(select(func.count()).select_from(TranscriptionPart).where(
                    TranscriptionPart.transcript_id == run_id,
                    TranscriptionPart.status == "done"))
                run.provider = f"{run.provider}+{provider}" if done else provider
                run.model_name = f"{run.model_name}+{model}" if done else model
        await self._settle_part(run_id, index, attempt, status="done", error_code=None,
                                provider_request_id=result.request_id,
                                response=[w.model_dump() for w in result.words])

    async def part_failed(self, run_id: UUID, index: int, attempt: int, code: str,
                          retry: bool, wait: timedelta | None = None) -> None:
        if retry and attempt < self.limits.max_attempts:
            delay = wait or backoff(self.limits.retry_base_s, attempt)
            await self._settle_part(run_id, index, attempt, status="pending", error_code=code,
                                    next_attempt_at=func.clock_timestamp() + delay)
        else:
            await self._settle_part(run_id, index, attempt, status="failed", error_code=code)

    async def release(self, run_id: UUID, index: int, attempt: int, code: str | None = None,
                      wait: timedelta = timedelta(0)) -> None:
        """The service refused us, not the audio. Give the attempt back, and the audio too:
        a refused request is not billed."""
        await self._settle_part(run_id, index, attempt, status="pending", attempts=attempt - 1,
                                error_code=code, sent_at=func.trim_array(
                                    TranscriptionPart.sent_at, 1),
                                next_attempt_at=func.clock_timestamp() + wait)

    async def run_failed(self, run_id: UUID) -> bool:
        """Count an unexpected error. True once the run has no attempts left."""
        async with transaction(self.sessions) as s:
            run = await s.get(Transcript, run_id)
            if run is None or run.status not in OPEN:
                return False
            run.failures += 1
            run.next_attempt_at = await _now(s) + backoff(self.limits.retry_base_s, run.failures)
            return run.failures >= self.limits.max_attempts

    async def give_up(self, run_id: UUID, call_id: UUID, code: str) -> None:
        async with transaction(self.sessions) as s:
            await lock(s, 3, str(call_id))
            run = await s.get(Transcript, run_id)
            if run is None or run.status not in OPEN:
                return
            run.status, run.error_code, run.completed_at = "failed", code, await _now(s)
            await s.execute(update(TranscriptionPart).where(
                TranscriptionPart.transcript_id == run_id)
                .values(response=None))
            await self._finish_call(s, run, "failed")

    async def finish(self, run_id: UUID, call_id: UUID) -> str | None:
        """Save everything in one transaction once every part is settled."""
        async with transaction(self.sessions) as s:
            await lock(s, 3, str(call_id))
            run = await s.get(Transcript, run_id)
            parts = list(await s.scalars(select(TranscriptionPart).where(
                TranscriptionPart.transcript_id == run_id)))
            if (run is None or run.status not in OPEN or not parts
                    or any(p.status not in ("done", "failed") for p in parts)):
                return None
            results = [PartResult(p.part_index, p.start_time_ms, p.end_time_ms,
                                  [Word.model_validate(w) for w in p.response or []]
                                  if p.status == "done" else None) for p in parts]
            now = await _now(s)
            count = 0
            if all(r.words is None for r in results):
                codes = {p.error_code for p in parts}  # one shared reason says more
                run.status, run.completed_at = "failed", now
                run.error_code = (codes.pop() if len(codes) == 1 else None) or "all_parts_failed"
            else:
                if run.status == "pending":
                    run.status, run.processing_started_at = "processing", now
                await s.flush()
                segments = assemble(results)
                count = len(segments)
                s.add_all([TranscriptSegment(
                    transcript_id=run.id, prison_id=run.prison_id, segment_index=i,
                    start_time_ms=g.start_ms, end_time_ms=g.end_ms, text=g.text, lang=g.lang,
                    speaker_label=g.speaker_label, provider_speaker=g.provider_speaker,
                    part_index=g.part_index,
                    words=[{"text": w.text, "startMs": w.start_ms, "endMs": w.end_ms}
                           for w in g.words]) for i, g in enumerate(segments)])
                await s.flush()  # segments are accepted only while processing
                replaced = await s.scalar(update(Transcript).where(
                    Transcript.call_id == call_id, Transcript.is_current)
                    .values(is_current=False).returning(Transcript.id))
                if replaced:
                    await audit.append(s, self.ACTOR, "transcript_replaced", f"call:{call_id}",
                                       {"old": str(replaced), "new": str(run.id)})
                missing = gaps(results)
                run.status = "partial" if missing else "completed"
                run.full_text = "\n".join(g.text for g in segments)
                run.detected_languages = sorted(
                    {w.language for g in segments for w in g.words if w.language})
                run.gaps, run.completed_at, run.is_current = missing, now, True
            await s.flush()
            await s.execute(update(TranscriptionPart).where(
                TranscriptionPart.transcript_id == run_id).values(response=None))
            await self._finish_call(s, run, run.status, count, len(parts))
            return run.status

    async def _finish_call(self, s: AsyncSession, run: Transcript, status: str,
                           segments: int = 0, parts: int = 0) -> None:
        await self.set_call(s, run.call_id, status)
        action = {"completed": "transcription_completed", "partial": "transcription_partial",
                  "failed": "transcription_failed"}[status]
        await audit.append(s, self.ACTOR, action, f"call:{run.call_id}",
                           {"transcriptId": str(run.id), "version": run.version,
                            "model": run.model_name, "segments": segments, "parts": parts})

    async def set_call(self, s: AsyncSession, call_id: UUID, status: str) -> None:
        """Detection is Module 3, so a transcribed call waits in `analysing`."""
        values: dict[str, object] = {"status": "analysing" if status == "completed" else status}
        if status == "failed":
            values.update(failure_reason="transcription_failed", failed_at=func.now())
        await s.execute(update(Call).where(Call.id == call_id, Call.status.in_(WAITING))
                        .values(**values))

    async def restore_call(self, run: Transcript) -> None:
        """A queued call whose run is already finished. No request is made."""
        async with transaction(self.sessions) as s:
            await self.set_call(s, run.call_id, run.status)


class ApiTranscripts:
    def __init__(self, sessions: Sessions) -> None:
        self.sessions = sessions

    async def status(self, prison_id: str, call_id: UUID
                     ) -> tuple[Call, Transcript | None, int | None] | None:
        async with transaction(self.sessions, prison_id) as s:
            call = await s.get(Call, call_id)
            if call is None:
                return None
            run = await s.scalar(select(Transcript).where(Transcript.call_id == call_id)
                                 .order_by(Transcript.version.desc()).limit(1))
            current = await s.scalar(select(Transcript.version).where(
                Transcript.call_id == call_id, Transcript.is_current))
            return call, run, current

    async def find(self, s: AsyncSession, call_id: UUID, version: int | None,
                   transcript_id: UUID | None) -> Transcript | None:
        query = select(Transcript).where(Transcript.call_id == call_id)
        if transcript_id:
            query = query.where(Transcript.id == transcript_id)
        elif version is not None:
            query = query.where(Transcript.version == version)
        else:
            query = query.where(Transcript.is_current)
        row: Transcript | None = await s.scalar(query)
        return row
