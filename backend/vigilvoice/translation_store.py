"""Module 3 storage and work for reports in other languages: what needs a translation, and getting it.

An officer who opens a report in Kannada or Hindi asks for it (the API notes the time and no more). The
detection worker then translates what is missing, usually all of it in one request, and keeps it.
Opening the report again, or changing the language, asks for nothing.

Threat detection comes first. This lane waits while an analysis is due, stops while detection is
paused, and has a daily limit of its own inside that of detection. A failure here never pauses
detection. What cannot be translated now ends with a code, so that the page can say so at once.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable, Sequence
from datetime import timedelta
from time import monotonic
from typing import Any
from uuid import uuid4

from sqlalchemy import exists, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.ext.asyncio import AsyncSession

from . import audit
from .config import Settings
from .db import Sessions, transaction
from .detection import InvalidOutput, ProviderFailure, Reply, place
from .detection_store import FULL, latest_jobs, line_of, shown_transcript
from .detection_worker import DetectionWorker
from .models import (Alert, Call, Detection, DetectionEvidence, DetectionJob, ReportTranslation,
                     TranscriptSegment)
from .provider import Refusals
from .translation import NOTE, QUOTE, Need, Translator, check, readable

log = logging.getLogger(__name__)
ACTOR = "system:translation-worker"
Of = tuple[uuid.UUID, str]  # a call and a language: the key of its row
AROUND = 2  # lines beside a quote, for its meaning
IDLE_S = 1.0
BUSY_S = 2.0
AGAIN_S = 10  # between the end of one translation of a report and the start of the next
SHORT_WAIT_S = 60.0  # after a rate limit that does not say how long


def quote_need(e: DetectionEvidence, line: TranscriptSegment, language: str,
               around: Sequence[str] = ()) -> Need | None:
    """None: whoever reads this language can read it already, or its line does not say it."""
    found = place(e.quote, line_of(line))
    if found is None or readable(found.text, language, line.lang):
        return None
    return Need(QUOTE, found.text, line.lang, line.text, tuple(around), e.translation)


def notes_of(d: Detection) -> list[str]:
    """What the model wrote about a finding."""
    return [x for x in (d.explanation, (d.details or {}).get("interpretation"),
                        d.innocent_reading, d.uncertainty, *d.review_steps) if x]


async def needs(s: AsyncSession, call: Call, language: str) -> list[Need]:
    """Everything in this call's report and alerts that has no fixed translation, each once."""
    run = await shown_transcript(s, call)
    if run is None:
        return []
    found: dict[str, Need] = {}

    def add(need: Need | None) -> None:
        if need:
            found.setdefault(need.key, need)

    for j in await latest_jobs(s, call.id):
        if j.kind == FULL and j.transcript_id == run.id:
            for words in (j.summary, j.limits):
                add(Need(NOTE, words) if words else None)
    # An alert can be about an earlier transcript of the call. It has a page too.
    rows = list(await s.scalars(select(Detection).where(
        Detection.call_id == call.id, or_(Detection.transcript_id == run.id, exists().where(
            Alert.detection_id == Detection.id))).order_by(Detection.created_at, Detection.id)))
    for d in rows:
        for words in notes_of(d):
            add(Need(NOTE, words))
    if rows:
        segments: dict[uuid.UUID, list[TranscriptSegment]] = {}
        for x in await s.scalars(select(TranscriptSegment).where(
                TranscriptSegment.transcript_id.in_({d.transcript_id for d in rows}))
                .order_by(TranscriptSegment.start_time_ms, TranscriptSegment.segment_index)):
            segments.setdefault(x.transcript_id, []).append(x)
        place_of = {x.id: (of, i) for of in segments.values() for i, x in enumerate(of)}
        for e in await s.scalars(select(DetectionEvidence).where(
                DetectionEvidence.detection_id.in_([d.id for d in rows]))
                .order_by(DetectionEvidence.id)):
            of, i = place_of[e.segment_id]
            add(quote_need(e, of[i], language, [x.text for x in (
                *of[max(0, i - AROUND):i], *of[i + 1:i + 1 + AROUND])]))
    return list(found.values())


def waiting(row: ReportTranslation) -> bool:
    return row.finished_at is None or row.requested_at > row.finished_at


async def ask(s: AsyncSession, call: Call, officer_id: str, language: str) -> None:
    """Note that an officer wants this report in this language. The worker does the rest."""
    now = func.clock_timestamp()
    await s.execute(upsert(ReportTranslation).values(
        call_id=call.id, language=language, prison_id=call.prison_id)
        .on_conflict_do_update(index_elements=["call_id", "language"], set_={"requested_at": now}))
    await audit.append(s, officer_id, "report_translation_requested", f"call:{call.id}",
                       {"language": language})


class WorkerTranslations:
    def __init__(self, sessions: Sessions, cfg: Settings) -> None:
        self.sessions, self.cfg = sessions, cfg

    @staticmethod
    def _due() -> Any:
        r = ReportTranslation
        return (or_(r.finished_at.is_(None), r.requested_at > r.finished_at)
                & (r.next_attempt_at <= func.now())
                & or_(r.lease_until.is_(None), r.lease_until < func.now()))

    async def due(self) -> bool:
        async with transaction(self.sessions) as s:
            return bool(await s.scalar(select(exists().where(self._due()))))

    async def analysis_due(self) -> bool:
        async with transaction(self.sessions) as s:
            return bool(await s.scalar(select(exists().where(
                DetectionJob.status == "queued", DetectionJob.next_attempt_at <= func.now()))))

    async def used_today(self) -> int:
        """At least the requests of the last day: earlier ones of the same report count too."""
        async with transaction(self.sessions) as s:
            return int(await s.scalar(select(func.coalesce(func.sum(
                ReportTranslation.requests), 0)).where(
                ReportTranslation.last_request_at > func.now() - text("interval '1 day'"))) or 0)

    async def claim(self, owner: str) -> ReportTranslation | None:
        async with transaction(self.sessions) as s:
            row = await s.scalar(select(ReportTranslation).where(self._due()).order_by(
                ReportTranslation.requested_at).limit(1).with_for_update(skip_locked=True))
            if row is None:
                return None
            until = await self._in(s, self.cfg.detection_lease_s)
            row.lease_owner, row.lease_until = owner, until
            row.attempts += 1
            return row

    @staticmethod
    async def _in(s: AsyncSession, seconds: float) -> Any:
        """Read it before any change: a query would flush half of one."""
        return (await s.execute(select(func.clock_timestamp()))).scalar_one() + timedelta(
            seconds=seconds)

    async def _own(self, s: AsyncSession, of: Of, owner: str) -> ReportTranslation | None:
        row = await s.get(ReportTranslation, of, with_for_update=True)
        return row if row and row.lease_owner == owner else None

    async def missing(self, of: Of) -> list[Need]:
        async with transaction(self.sessions) as s:
            call, row = await s.get(Call, of[0]), await s.get(ReportTranslation, of)
            assert call and row
            return [n for n in await needs(s, call, of[1]) if n.key not in row.texts]

    async def spend(self, of: Of, owner: str, count: int = 1) -> bool:
        """Count a request before it is made. -1: it was refused before any work."""
        async with transaction(self.sessions) as s:
            row = await self._own(s, of, owner)
            if row is None:
                return False  # the lease ran out and another worker has it
            now, until = await self._in(s, 0), await self._in(s, self.cfg.detection_lease_s)
            row.requests, row.last_request_at, row.lease_until = row.requests + count, now, until
            return True

    async def keep(self, of: Of, owner: str, good: dict[str, Any], reply: Reply,
                   translator: Translator) -> None:
        async with transaction(self.sessions) as s:
            if row := await self._own(s, of, owner):
                row.texts = {**row.texts, **good}
                row.model_name, row.prompt_version = (translator.model_name,
                                                      translator.prompt_version)
                row.input_tokens += reply.input_tokens or 0
                row.output_tokens += reply.output_tokens or 0

    async def later(self, of: Of, owner: str, code: str, seconds: float) -> None:
        async with transaction(self.sessions) as s:
            if row := await self._own(s, of, owner):
                after = await self._in(s, seconds)
                row.error_code, row.next_attempt_at = code, after
                row.lease_owner = row.lease_until = None

    async def finish(self, of: Of, owner: str, code: str | None,
                     refused: dict[str, str]) -> None:
        """Done, or given up with a code. Words that the report no longer has are dropped."""
        async with transaction(self.sessions) as s:
            row = await self._own(s, of, owner)
            call = await s.get(Call, of[0])
            if row is None or call is None:
                return
            used = {n.key for n in await needs(s, call, of[1])}
            now, after = await self._in(s, 0), await self._in(s, AGAIN_S)
            row.texts = {k: v for k, v in row.texts.items() if k in used}
            row.refused = refused
            row.error_code, row.attempts = code, 0
            row.finished_at, row.next_attempt_at = now, after
            row.lease_owner = row.lease_until = None
            await s.flush()
            await audit.append(s, ACTOR, "report_translated", f"call:{of[0]}", {
                "language": of[1], "translated": len(row.texts), "notAccepted": len(refused),
                "code": code or "", "model": row.model_name or ""})


class TranslationLane:
    """Runs beside the lanes of the detection worker, in the same process."""

    def __init__(self, cfg: Settings, store: WorkerTranslations, translator: Translator,
                 detector: DetectionWorker, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 clock: Callable[[], float] = monotonic) -> None:
        self.cfg, self.store, self.translator, self.detector = cfg, store, translator, detector
        self.owner = f"translator-{uuid4().hex[:12]}"
        self.sleep, self.clock = sleep, clock
        self.until, self.code = 0.0, ""
        self.refusals = Refusals()

    def block(self, code: str, seconds: float) -> None:
        self.until, self.code = self.clock() + seconds, code
        log.warning("translation paused for %.0f s: %s", seconds, code)

    async def cannot(self) -> str | None:
        """Why no request may be made now."""
        if self.clock() < self.until:
            return self.code
        if self.detector.paused:
            return f"detection_paused:{self.detector.blocked_kind}"
        used = await self.store.used_today()
        if used >= self.cfg.translation_daily_requests or (
                used + await self.detector.store.used_today() >= self.cfg.detection_daily_requests):
            return "limit_spent"
        return None

    async def run_once(self) -> bool:
        """Translate one report. False when there was nothing to do now."""
        if not await self.store.due():
            return False
        if await self.cannot() is None and await self.store.analysis_due():
            await self.sleep(BUSY_S)  # finding threats comes first
            return False
        row = await self.store.claim(self.owner)
        if row is None:
            return False
        await self.translate((row.call_id, row.language), row.attempts)
        return True

    def _part(self, todo: list[Need]) -> list[Need]:
        """As many as fit in one request, and always one."""
        part: list[Need] = []
        size = 0
        for need in todo:
            size += len(need.text) + len(need.line) + sum(map(len, need.around))
            if part and size > self.cfg.translation_max_chars:
                break
            part.append(need)
        return part

    async def translate(self, of: Of, attempt: int) -> None:
        todo = await self.store.missing(of)
        again: dict[str, str] = {}
        refused: dict[str, str] = {}
        while todo:
            if code := await self.cannot():
                await self.store.finish(of, self.owner, code, refused)
                return
            part = self._part(todo)
            if not await self.store.spend(of, self.owner):
                return
            try:
                reply = await asyncio.wait_for(self.translator.translate(part, again, of[1]),
                                               self.cfg.translation_timeout_s + 5)
            except ProviderFailure as e:
                await self._failed(of, attempt, e, refused)
                return
            except TimeoutError:
                await self._failed(of, attempt, ProviderFailure(
                    "transient", "transient:timeout"), refused)
                return
            self.refusals.clear()
            try:
                good, bad = check(part, reply, of[1])
            except InvalidOutput:
                good, bad = {}, {n.key: "the reply could not be read" for n in part}
            await self.store.keep(of, self.owner, good, reply, self.translator)
            for key, why in bad.items():
                log.warning("call %s: a translation (%s) was not accepted: %s", *of, why)
                if key in again:  # twice is enough: the page shows the original
                    refused[key] = why
                again[key] = why
            todo = [n for n in todo if n.key not in good and n.key not in refused]
        await self.store.finish(of, self.owner, None, refused)

    async def _failed(self, of: Of, attempt: int, e: ProviderFailure,
                      refused: dict[str, str]) -> None:
        log.warning("call %s: translation (%s) failed: %s", *of, e.code)
        if e.kind in ("rate", "setup"):  # refused before any work
            await self.store.spend(of, self.owner, -1)
        if e.kind == "rate":
            day = e.code.endswith(":day")
            self.block(e.code, 3600.0 if day else (e.retry_s or SHORT_WAIT_S) + 1)
        elif e.kind == "setup":
            self.block(e.code, self.refusals.next_wait())
        elif e.kind == "transient" and attempt < self.cfg.translation_max_attempts:
            await self.store.later(of, self.owner, e.code, 5.0 * attempt)
            return
        await self.store.finish(of, self.owner, e.code, refused)

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                busy = await self.run_once()
            except Exception:
                log.exception("translation step failed")
                busy = False
            if not busy:
                await self.sleep(IDLE_S)
