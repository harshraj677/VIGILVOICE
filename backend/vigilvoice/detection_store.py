"""Module 3 storage: analysis jobs, findings and their evidence.

The worker role schedules and runs jobs and writes findings awaiting review. The
API role reads its own prison's rows and records reviews. Row-level security and
column grants in migration 0007 enforce the same split.
"""
from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, exists, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from . import audit
from .alerts import CLOSED, EVENTS, follow_finding, raise_alert
from .code_words import CATEGORY, MODEL, PROVIDER, VERSION, Entry, Match, entry_of, explanation
from .config import Settings
from .db import Sessions, transaction
from .detection import (SEVERITIES, Analysis, Checked, Classifier, Gap, Line, Proof, Reply,
                        Window, norm)
from .models import (Alert, Call, CodeWord, Detection, DetectionEvidence, DetectionJob, LiveEvent, Transcript,
                     TranscriptSegment)
from .records import lock
from .same_threat import (Said, Statement, already_judged, different_targets, overlap, said,
                          same_statement)

ACTOR = "system:detection-worker"
LOCK = 8  # with the call ID: one writer of a call's findings at a time
ALWAYS = ("distress",)  # raises an alert however mild
OVERLAP = 40  # lines shared by neighbouring windows of a long call
FINISHED = ("done", "failed", "needs_review")
LIVE, FULL = "live_window", "full"
KINDS = (LIVE, FULL)
SUPERSEDED = "superseded"  # a later request reads the same lines, so this one was never made
DETAILS = ("explicitness", "target", "time_reference", "uncertainty", "review_steps")


@dataclass(frozen=True)
class Job:
    id: int
    call_id: uuid.UUID
    prison_id: str
    transcript_id: uuid.UUID
    kind: str
    first_index: int
    last_index: int
    attempts: int
    invalid_outputs: int
    run: int = 1
    error_code: str | None = None  # why it was queued again


async def _now(s: AsyncSession) -> datetime:
    value: datetime = (await s.execute(text("SELECT now()"))).scalar_one()
    return value


def line_of(r: TranscriptSegment) -> Line:
    return Line(r.id, r.channel, r.start_time_ms, r.end_time_ms, r.text, r.lang, r.timing,
                r.speaker_label, tuple((str(w["text"]), int(w["startMs"]), int(w["endMs"]))
                                       for w in r.words))


def full_windows(total: int, size: int) -> list[tuple[int, int]]:
    """Index ranges covering a whole transcript, neighbours sharing OVERLAP lines."""
    if total <= 0:
        return []
    step = max(1, size - OVERLAP)
    ranges, first = [], 0
    while True:
        last = min(total - 1, first + size - 1)
        ranges.append((first, last))
        if last == total - 1:
            return ranges
        first += step


class WorkerDetections:
    def __init__(self, sessions: Sessions, cfg: Settings, classifier: Classifier) -> None:
        self.sessions, self.cfg, self.classifier = sessions, cfg, classifier

    def _job(self, call_id: uuid.UUID, prison_id: str, transcript_id: uuid.UUID, kind: str,
             first: int, last: int, run: int = 1) -> Any:
        return upsert(DetectionJob).values(
            call_id=call_id, prison_id=prison_id, transcript_id=transcript_id, kind=kind,
            first_index=first, last_index=last, run=run, provider=self.classifier.provider,
            model_name=self.classifier.model_name,
            prompt_version=self.classifier.prompt_version,
            # Not now(): that is when this transaction began, perhaps before the request.
            created_at=func.clock_timestamp(),
        ).on_conflict_do_nothing(constraint="detection_jobs_window_key").returning(DetectionJob.id)

    async def schedule(self, kinds: Sequence[str] = KINDS) -> int:
        """Queue what is due: windows of live calls, then whole finished transcripts."""
        return (await self._schedule_live() if LIVE in kinds else 0) + (
            await self._schedule_full() if FULL in kinds else 0)

    async def _supersede(self, s: AsyncSession, transcript_id: uuid.UUID, first: int,
                         but: int | None) -> None:
        """A window still waiting, whose lines are all read by a newer request, is not sent.
        After an outage a call then costs one request and not one for every window missed."""
        query = update(DetectionJob).where(
            DetectionJob.transcript_id == transcript_id, DetectionJob.kind == LIVE,
            DetectionJob.status == "queued", DetectionJob.first_index >= first)
        if but is not None:
            query = query.where(DetectionJob.id != but)
        await s.execute(query.values(status="done", error_code=SUPERSEDED, finished_at=func.now())
                        .execution_options(synchronize_session=False))

    async def _schedule_live(self) -> int:
        created = 0
        async with transaction(self.sessions) as s:
            now = await _now(s)
            live = await s.execute(
                select(Transcript.id, Transcript.call_id, Transcript.prison_id,
                       func.max(TranscriptSegment.segment_index))
                .join(Call, Call.id == Transcript.call_id)
                .join(TranscriptSegment, TranscriptSegment.transcript_id == Transcript.id)
                .where(Transcript.status == "processing", Call.monitored, Call.source == "live")
                .group_by(Transcript.id, Transcript.call_id, Transcript.prison_id))
            for transcript_id, call_id, prison_id, last in live.all():
                done = (await s.execute(
                    select(func.max(DetectionJob.last_index), func.max(DetectionJob.created_at))
                    .where(DetectionJob.transcript_id == transcript_id,
                           DetectionJob.kind == "live_window"))).one()
                if done[0] is not None and (last <= done[0] or now - done[1] < timedelta(
                        seconds=self.cfg.detection_debounce_s)):
                    continue
                first = max(0, last - self.cfg.detection_window_lines + 1)
                made = await s.scalar(self._job(call_id, prison_id, transcript_id, LIVE, first,
                                                last))
                if made is not None:
                    await self._supersede(s, transcript_id, first, made)
                    created += 1
        return created

    async def _schedule_full(self) -> int:
        created = 0
        async with transaction(self.sessions) as s:
            finished = await s.execute(
                select(Transcript.id, Transcript.call_id, Transcript.prison_id)
                .join(Call, Call.id == Transcript.call_id)
                .where(Transcript.is_current, Transcript.status.in_(("completed", "partial")),
                       Call.monitored,
                       # Never analysed, or an officer asked again since.
                       ~select(DetectionJob.id).where(
                           DetectionJob.transcript_id == Transcript.id,
                           DetectionJob.kind == "full",
                           or_(Call.analysis_requested_at.is_(None),
                               DetectionJob.created_at >= Call.analysis_requested_at)).exists()))
            for transcript_id, call_id, prison_id in finished.all():
                earlier = await s.scalar(select(func.max(DetectionJob.run)).where(
                    DetectionJob.transcript_id == transcript_id, DetectionJob.kind == "full"))
                total = await s.scalar(select(func.count()).select_from(TranscriptSegment)
                                       .where(TranscriptSegment.transcript_id == transcript_id))
                windows = full_windows(total or 0, self.cfg.detection_full_lines)
                await self._supersede(s, transcript_id, 0, None)  # the whole call is read now
                if not windows:  # nothing was said: nothing to analyse
                    await self._call_analysed(s, call_id, 0)
                for first, last in windows:
                    if await s.scalar(self._job(call_id, prison_id, transcript_id, "full",
                                                first, last, (earlier or 0) + 1)) is not None:
                        created += 1
        return created

    async def used_today(self) -> int:
        async with transaction(self.sessions) as s:
            return int(await s.scalar(
                select(func.coalesce(func.sum(DetectionJob.attempts), 0)).where(
                    DetectionJob.last_attempt_at > func.now() - text("interval '1 day'"))) or 0)

    async def claim(self, owner: str, kinds: Sequence[str] = KINDS) -> Job | None:
        """The next due job, leased to `owner`. Each claim counts as a provider request.
        A call still going on comes first: a recording can wait, a person on a call cannot."""
        while True:
            async with transaction(self.sessions) as s:
                due = (select(DetectionJob.id).where(DetectionJob.kind.in_(kinds), or_(
                    and_(DetectionJob.status == "queued",
                         DetectionJob.next_attempt_at <= func.now()),
                    and_(DetectionJob.status == "running",
                         DetectionJob.lease_until < func.now())))
                    .order_by((DetectionJob.kind == LIVE).desc(), DetectionJob.next_attempt_at,
                              DetectionJob.id)
                    .limit(1).with_for_update(skip_locked=True).scalar_subquery())
                row = await s.scalar(
                    update(DetectionJob).where(DetectionJob.id == due).values(
                        status="running", lease_owner=owner, attempts=DetectionJob.attempts + 1,
                        last_attempt_at=func.now(),
                        lease_until=func.now() + timedelta(seconds=self.cfg.detection_lease_s))
                    .returning(DetectionJob))
                if row is None:
                    return None
                if row.attempts > self.cfg.detection_max_attempts:
                    # Taken before and never settled: a worker died with it.
                    await self._settle(s, row, "failed", row.error_code or "attempts_spent")
                    continue
                return Job(row.id, row.call_id, row.prison_id, row.transcript_id, row.kind,
                           row.first_index, row.last_index, row.attempts, row.invalid_outputs,
                           row.run, row.error_code)

    async def window(self, job: Job) -> Window:
        """Final lines only: interim captions are never read here."""
        async with transaction(self.sessions) as s:
            run = await s.get(Transcript, job.transcript_id)
            assert run is not None
            rows = list(await s.scalars(
                select(TranscriptSegment).where(
                    TranscriptSegment.transcript_id == job.transcript_id,
                    TranscriptSegment.segment_index.between(job.first_index, job.last_index))
                .order_by(TranscriptSegment.start_time_ms, TranscriptSegment.segment_index)))
            gaps: set[tuple[str, int, int]] = {
                (str(g.get("channel", "unknown")), int(g["startMs"]), int(g["endMs"]))
                for g in run.gaps}
            for payload in await s.scalars(select(LiveEvent.payload).where(
                    LiveEvent.call_id == job.call_id, LiveEvent.type == "transcript.gap")):
                gaps.add((payload["channel"], int(payload["startMs"]), int(payload["endMs"])))
        lines = tuple(line_of(r) for r in rows)
        if lines:
            low, high = lines[0].start_ms, max(x.end_ms for x in lines)
            gaps = {g for g in gaps if g[1] <= high and g[2] >= low}
        return Window(str(job.call_id), lines,
                      tuple(Gap(c, a, b) for c, a, b in sorted(gaps, key=lambda g: g[1])),
                      complete=run.status != "partial", full=job.kind == "full")

    async def code_words(self, prison_id: str) -> list[Entry]:
        """The list of this prison only, as it is now."""
        async with transaction(self.sessions) as s:
            return [entry_of(r) for r in await s.scalars(select(CodeWord).where(
                CodeWord.prison_id == prison_id, CodeWord.active).order_by(CodeWord.id))]

    async def unmatched(self, after: int) -> list[Job]:
        """Jobs whose lines were not yet compared with the list, whoever will analyse them."""
        async with transaction(self.sessions) as s:
            rows = await s.scalars(select(DetectionJob).where(
                DetectionJob.id > after, DetectionJob.status.in_(("queued", "running")))
                .order_by(DetectionJob.id).limit(50))
            return [Job(r.id, r.call_id, r.prison_id, r.transcript_id, r.kind, r.first_index,
                        r.last_index, r.attempts, r.invalid_outputs, r.run, r.error_code)
                    for r in rows]

    async def matched(self, job: Job, window: Window, matches: list[Match]) -> int:
        """Store words of the list that were said, each line once. Returns how many new
        findings. Safe to repeat, and for windows that share lines."""
        lines = {x.segment_id: x for x in window.lines}
        by_word: dict[str, list[Match]] = {}
        for m in matches:
            by_word.setdefault(m.entry.id, []).append(m)
        merge, new = int(self.cfg.detection_merge_s * 1000), 0
        async with transaction(self.sessions) as s:
            await lock(s, LOCK, str(job.call_id))
            word = Detection.details["codeWordId"].astext
            for word_id, said in by_word.items():
                known = set(await s.scalars(select(DetectionEvidence.segment_id).join(
                    Detection, Detection.id == DetectionEvidence.detection_id).where(
                    Detection.call_id == job.call_id, word == word_id)))
                for m in (m for m in said if m.segment_id not in known):
                    line, entry = lines[m.segment_id], m.entry
                    await lock(s, EVENTS, job.prison_id)
                    found = await s.scalar(select(Detection).where(
                        Detection.call_id == job.call_id, word == word_id,
                        Detection.status == "pending_review",
                        ~select(Alert.id).where(Alert.detection_id == Detection.id,
                                                Alert.status.in_(CLOSED)).exists(),
                        Detection.start_ms <= line.end_ms + merge,
                        Detection.end_ms >= line.start_ms - merge).limit(1).with_for_update())
                    fresh = found is None
                    if found is None:
                        found = Detection(
                            call_id=job.call_id, prison_id=job.prison_id,
                            transcript_id=job.transcript_id, job_id=job.id, last_job_id=job.id,
                            category=CATEGORY, severity=entry.severity, specificity="none",
                            immediacy="none", certainty="high", explanation=explanation(entry),
                            innocent_reading="The words may have been meant in their usual sense.",
                            start_ms=line.start_ms, end_ms=line.end_ms, channels=[line.channel],
                            languages=[line.lang] if line.lang else [], incomplete=False,
                            provider=PROVIDER, model_name=MODEL, prompt_version=VERSION,
                            details={"source": "dictionary", "codeWordId": word_id,
                                     "phrase": entry.phrase, "meaning": entry.meaning})
                        s.add(found)
                    else:
                        found.start_ms = min(found.start_ms, line.start_ms)
                        found.end_ms = max(found.end_ms, line.end_ms)
                        found.channels = sorted({*found.channels, line.channel})
                        found.languages = sorted({*found.languages,
                                                  *([line.lang] if line.lang else [])})
                        found.times_seen += 1
                        found.updated_at = await _now(s)
                    await s.flush()
                    s.add(DetectionEvidence(
                        detection_id=found.id, prison_id=job.prison_id, segment_id=line.segment_id,
                        job_id=job.id, quote=m.quote, channel=line.channel, start_ms=line.start_ms,
                        end_ms=line.end_ms, lang=line.lang, timing=line.timing))
                    await s.flush()
                    if not fresh:
                        await follow_finding(s, found, ACTOR)
                        continue
                    await audit.append(s, ACTOR, "detection_created", f"call:{job.call_id}",
                                       {"detectionId": str(found.id), "category": CATEGORY,
                                        "severity": entry.severity, "codeWordId": word_id})
                    await raise_alert(s, found, ACTOR)
                    new += 1
        return new

    def _alerts(self, category: str, severity: str) -> bool:
        return category in ALWAYS or SEVERITIES.index(severity) >= SEVERITIES.index(
            self.cfg.alert_min_severity)

    async def _settle(self, s: AsyncSession, job: DetectionJob, status: str,
                      code: str | None, **values: Any) -> None:
        now = await _now(s)  # before any change: a query here would flush half of it
        job.status, job.error_code, job.lease_owner, job.lease_until = status, code, None, None
        job.finished_at = now if status in FINISHED else None
        for key, value in values.items():
            setattr(job, key, value)
        await s.flush()
        if status in ("failed", "needs_review"):
            await audit.append(s, ACTOR, f"detection_job_{status}", f"call:{job.call_id}",
                               {"jobId": job.id, "code": code or "", "kind": job.kind})

    async def _owned(self, s: AsyncSession, job: Job, owner: str) -> DetectionJob | None:
        row = await s.get(DetectionJob, job.id, with_for_update=True)
        if row is None or row.status != "running" or row.lease_owner != owner:
            return None  # the lease ran out and another worker has it
        return row

    async def failed(self, job: Job, owner: str, code: str, retry_s: float | None,
                     review: bool = False, invalid: bool = False, refund: bool = False) -> None:
        """retry_s None: never retry. review: a person must look at the window.
        refund: the request was refused before any work (a rate limit), so it does
        not count toward the job's attempts or the daily limit."""
        async with transaction(self.sessions) as s:
            row = await self._owned(s, job, owner)
            if row is None:
                return
            if refund:
                row.attempts -= 1
            if invalid:
                row.invalid_outputs += 1
            spent = row.attempts >= self.cfg.detection_max_attempts
            if review or (invalid and spent):
                await self._settle(s, row, "needs_review", code)
            elif retry_s is None or spent:
                await self._settle(s, row, "failed", code)
            else:
                await self._settle(s, row, "queued", code, next_attempt_at=await _now(s)
                                   + timedelta(seconds=retry_s))

    async def save(self, job: Job, owner: str, analysis: Analysis, reply: Reply,
                   again: bool = False, by: Classifier | None = None) -> int:
        """Store checked findings, merged with ones awaiting review. Returns how many new.
        again: keep what was checked, and queue the window for one more request.
        by: who answered, if not the one the job was queued for."""
        async with transaction(self.sessions) as s:
            await lock(s, LOCK, str(job.call_id))
            row = await self._owned(s, job, owner)
            if row is None:
                return 0
            if by and (row.provider, row.model_name, row.prompt_version) != (
                    by.provider, by.model_name, by.prompt_version):
                row.provider, row.model_name = by.provider, by.model_name
                row.prompt_version = by.prompt_version
            if analysis.findings:  # each may raise an alert: events before the audit log
                await lock(s, EVENTS, job.prison_id)
            new = 0
            for finding in analysis.findings:
                new += await self._store(s, row, finding)
            if again:
                await self._settle(s, row, "queued", "quote_not_found",
                                   rejected=analysis.rejected, next_attempt_at=await _now(s)
                                   + timedelta(seconds=self.cfg.detection_retry_s))
                return new
            await self._settle(s, row, "done", None, findings=len(analysis.findings),
                               rejected=analysis.rejected, summary=analysis.summary,
                               limits=analysis.limits,
                               provider_request_id=reply.request_id,
                               input_tokens=reply.input_tokens, output_tokens=reply.output_tokens)
            if job.kind == "full" and not await s.scalar(select(DetectionJob.id).where(
                    DetectionJob.transcript_id == job.transcript_id, DetectionJob.kind == "full",
                    DetectionJob.run == job.run, DetectionJob.status != "done").limit(1)):
                count = await s.scalar(select(func.count()).select_from(Detection).where(
                    Detection.transcript_id == job.transcript_id)) or 0
                await self._call_analysed(s, job.call_id, count)
            return new

    async def _call_analysed(self, s: AsyncSession, call_id: uuid.UUID, findings: int) -> None:
        done = await s.scalar(update(Call).where(Call.id == call_id, Call.status == "analysing")
                              .values(status="complete").returning(Call.id))
        if done is not None:
            await audit.append(s, ACTOR, "analysis_completed", f"call:{call_id}",
                               {"findings": findings})

    async def _held(self, s: AsyncSession, job: DetectionJob, category: str, closed: bool
                    ) -> list[tuple[Detection, Statement]]:
        """This transcript's findings of one category, with what each is about: those that
        still wait for an officer, or (`closed`) those that an officer has decided."""
        over = exists().where(Alert.detection_id == Detection.id, Alert.status.in_(CLOSED))
        query = (
            select(Detection, DetectionEvidence, TranscriptSegment.text)
            .join(DetectionEvidence, DetectionEvidence.detection_id == Detection.id)
            .join(TranscriptSegment, TranscriptSegment.id == DetectionEvidence.segment_id)
            .where(Detection.transcript_id == job.transcript_id, Detection.category == category,
                   # An alert closed as unclear is over: what comes later is a new finding.
                   or_(Detection.status == "reviewed", over) if closed
                   else and_(Detection.status == "pending_review", ~over))
            .order_by(Detection.created_at, Detection.id, DetectionEvidence.id))
        if not closed:  # an officer who decides at this moment comes before or after us
            query = query.with_for_update(of=Detection)
        rows = (await s.execute(query)).all()
        quotes: dict[uuid.UUID, list[Said]] = {}
        found: dict[uuid.UUID, Detection] = {}
        for d, e, line in rows:
            found[d.id] = d
            quotes.setdefault(d.id, []).append(
                said(e.segment_id, e.channel, e.quote, line, e.start_ms, e.end_ms))
        return [(d, Statement(d.target, tuple(quotes[i]))) for i, d in found.items()]

    async def _store(self, s: AsyncSession, job: DetectionJob, f: Checked) -> int:
        about = Statement(f.target, tuple(
            said(p.line.segment_id, p.line.channel, p.quote, p.line.text, p.start_ms, p.end_ms)
            for p in f.proofs))
        if await self._judged(s, job, f, about):
            return 0
        near = int(self.cfg.detection_merge_s * 1000)
        held = [(d, old) for d, old in await self._held(s, job, f.category, closed=False)
                if same_statement(about, old, near, one_reply=d.last_job_id == job.id)]
        # Near in time is not enough: another target, or other words, is another finding.
        same = max(held, key=lambda h: (not different_targets(about.target, h[1].target),
                                        overlap(about, h[1])))[0] if held else None
        if same is None:
            found = Detection(
                call_id=job.call_id, prison_id=job.prison_id, transcript_id=job.transcript_id,
                job_id=job.id, last_job_id=job.id, category=f.category, severity=f.severity,
                specificity=f.specificity, immediacy=f.immediacy, certainty=f.certainty,
                explanation=f.explanation, innocent_reading=f.innocent_reading,
                **{name: getattr(f, name) for name in DETAILS},
                start_ms=f.start_ms, end_ms=f.end_ms, channels=f.channels,
                languages=f.languages, incomplete=f.incomplete, provider=job.provider,
                model_name=job.model_name, prompt_version=job.prompt_version,
                details=f.details)
            s.add(found)
            await s.flush()
            await self._evidence(s, job, found, f.proofs)
            await audit.append(s, ACTOR, "detection_created", f"call:{job.call_id}",
                               {"detectionId": str(found.id), "category": f.category,
                                "severity": f.severity, "jobId": job.id,
                                "model": job.model_name, "promptVersion": job.prompt_version})
            if self._alerts(f.category, f.severity):
                await raise_alert(s, found, ACTOR)  # Module 4: asks a person to look
            return 1
        # Words that another open finding already holds stay there.
        others = {(q.segment_id, q.words) for d, old in held if d is not same for q in old.quotes}
        kept = [p for p in f.proofs if (p.line.segment_id, norm(p.quote)) not in others] or f.proofs
        added = await self._evidence(s, job, same, kept)
        raised = SEVERITIES.index(f.severity) > SEVERITIES.index(same.severity)
        if raised:  # never lowered automatically
            before = same.severity
            same.severity, same.specificity = f.severity, f.specificity
            same.immediacy, same.certainty = f.immediacy, f.certainty
        # The reason shown must be the reason for this severity. A finding made before such
        # details were kept gets them when the same is found again.
        explained = raised or (f.severity == same.severity
                               and (same.details is None or same.explicitness is None))
        if explained:
            for name in ("explanation", "innocent_reading", "details", *DETAILS):
                setattr(same, name, getattr(f, name))
            same.provider, same.model_name = job.provider, job.model_name
            same.prompt_version = job.prompt_version
        same.start_ms = min(same.start_ms, *(p.start_ms for p in kept))
        same.end_ms = max(same.end_ms, *(p.end_ms for p in kept))
        same.channels = sorted(set(same.channels) | set(f.channels))
        same.languages = sorted(set(same.languages) | set(f.languages))
        same.incomplete = same.incomplete or f.incomplete
        same.times_seen += 1
        same.last_job_id = job.id
        same.updated_at = await _now(s)
        await s.flush()
        if added or explained:
            await audit.append(s, ACTOR, "detection_updated", f"call:{job.call_id}",
                               {"detectionId": str(same.id), "jobId": job.id,
                                "evidenceAdded": added,
                                "severity": same.severity if raised else "",
                                "severityBefore": before if raised else "",
                                "promptVersion": same.prompt_version if explained else ""})
        await follow_finding(s, same, ACTOR, new_words=added > 0)
        if raised and self._alerts(same.category, same.severity):
            await raise_alert(s, same, ACTOR)  # if it was too mild for one until now
        for d, _ in held:  # read again, though the words of another were nearer
            if d is not same:
                d.last_job_id, d.times_seen, d.updated_at = job.id, d.times_seen + 1, same.updated_at
        await s.flush()
        return 0

    async def _judged(self, s: AsyncSession, job: DetectionJob, f: Checked,
                      about: Statement) -> bool:
        """An officer has already decided on these very words about the same target, so
        nothing new is raised. Other words of the same line, or another target, are new. The
        audit log says what was not raised, so that nothing is held back in silence."""
        decided = await self._held(s, job, f.category, closed=True)
        if not already_judged(about, [old for _, old in decided]):
            return False
        lines = {q.segment_id for q in about.quotes}
        await audit.append(s, ACTOR, "detection_not_raised_again", f"call:{job.call_id}", {
            "jobId": job.id, "category": f.category, "decided": sorted(
                str(d.id) for d, old in decided if lines & {q.segment_id for q in old.quotes})})
        return True

    async def _evidence(self, s: AsyncSession, job: DetectionJob, found: Detection,
                        proofs: Sequence[Proof]) -> int:
        added = 0
        for p in proofs:
            inserted = await s.scalar(upsert(DetectionEvidence).values(
                detection_id=found.id, prison_id=job.prison_id, segment_id=p.line.segment_id,
                job_id=job.id, quote=p.quote, channel=p.line.channel, start_ms=p.start_ms,
                end_ms=p.end_ms, lang=p.line.lang, timing=p.timing, translation=p.translation,
                translation_unsure=p.translation_unsure,
            ).on_conflict_do_nothing(constraint="detection_evidence_quote_key")
                .returning(DetectionEvidence.id))
            added += inserted is not None
            if inserted is None and p.translation:  # found before it had a translation
                await s.execute(update(DetectionEvidence).where(
                    DetectionEvidence.detection_id == found.id,
                    DetectionEvidence.segment_id == p.line.segment_id,
                    DetectionEvidence.quote == p.quote, DetectionEvidence.translation.is_(None))
                    .values(translation=p.translation, translation_unsure=p.translation_unsure))
        return added


async def latest_jobs(s: AsyncSession, call_id: uuid.UUID) -> list[DetectionJob]:
    """Every analysis of a call that still counts: not one that was asked for again since."""
    newer = aliased(DetectionJob)
    return list(await s.scalars(select(DetectionJob).where(
        DetectionJob.call_id == call_id,
        ~exists().where(newer.transcript_id == DetectionJob.transcript_id,
                        newer.kind == DetectionJob.kind, newer.run > DetectionJob.run))
        .order_by(DetectionJob.id)))


async def shown_transcript(s: AsyncSession, call: Call) -> Transcript | None:
    """The transcript that a call's report is about."""
    if not call.monitored:  # nothing that was said, not even a summary of it
        return None
    return await s.scalar(select(Transcript).where(
        Transcript.call_id == call.id, Transcript.status.in_(("processing", "completed", "partial")))
        .order_by(Transcript.is_current.desc(), Transcript.version.desc()).limit(1))


class ApiDetections:
    """Reads and reviews, in the signed-in officer's prison only."""

    def __init__(self, sessions: Sessions) -> None:
        self.sessions = sessions

    async def listing(self, prison_id: str, officer_id: str, filters: dict[str, Any],
                      limit: int, before: tuple[datetime, uuid.UUID] | None
                      ) -> list[Detection]:
        async with transaction(self.sessions, prison_id) as s:
            query = select(Detection)
            for name in ("category", "severity", "status", "call_id"):
                if filters.get(name) is not None:
                    query = query.where(getattr(Detection, name) == filters[name])
            if before is not None:
                query = query.where(or_(Detection.created_at < before[0], and_(
                    Detection.created_at == before[0], Detection.id < before[1])))
            rows = list(await s.scalars(query.order_by(
                Detection.created_at.desc(), Detection.id.desc()).limit(limit)))
            await audit.append(s, officer_id, "detections_list", f"prison:{prison_id}", {
                "count": len(rows), **{k: str(v) for k, v in filters.items() if v is not None}})
            return rows

    async def one(self, prison_id: str, officer_id: str, detection_id: uuid.UUID,
                  context: int | None = None
                  ) -> tuple[Detection, list[DetectionEvidence], list[TranscriptSegment]] | None:
        """A finding and its evidence; with `context`, the lines around each quote."""
        async with transaction(self.sessions, prison_id) as s:
            found = await s.get(Detection, detection_id)
            if found is None:
                return None
            evidence = list(await s.scalars(select(DetectionEvidence).where(
                DetectionEvidence.detection_id == detection_id)
                .order_by(DetectionEvidence.start_ms, DetectionEvidence.id)))
            around: list[TranscriptSegment] = []
            if context is not None:
                quoted = select(TranscriptSegment.segment_index).where(
                    TranscriptSegment.id.in_([e.segment_id for e in evidence]))
                indexes = [i for i in await s.scalars(quoted)]
                if indexes:
                    ranges = [TranscriptSegment.segment_index.between(i - context, i + context)
                              for i in indexes]
                    around = list(await s.scalars(select(TranscriptSegment).where(
                        TranscriptSegment.transcript_id == found.transcript_id, or_(*ranges))
                        .order_by(TranscriptSegment.start_time_ms,
                                  TranscriptSegment.segment_index)))
            await audit.append(s, officer_id,
                               "detection_open" if context is None else "detection_evidence_open",
                               f"detection:{detection_id}", {"callId": str(found.call_id)})
            return found, evidence, around

    async def analysis(self, prison_id: str, call_id: uuid.UUID
                       ) -> tuple[Call, list[DetectionJob], dict[str, int]] | None:
        async with transaction(self.sessions, prison_id) as s:
            call = await s.get(Call, call_id)
            if call is None:
                return None
            jobs = await latest_jobs(s, call_id)
            counts = dict((await s.execute(
                select(Detection.status, func.count()).where(Detection.call_id == call_id)
                .group_by(Detection.status))).tuples().all())
            return call, jobs, counts

    async def ask_again(self, prison_id: str, officer_id: str, call_id: uuid.UUID) -> str:
        """Ask the worker to analyse a finished transcript once more: 'ok', or why not."""
        async with transaction(self.sessions, prison_id) as s:
            await lock(s, LOCK, str(call_id))
            call = await s.get(Call, call_id, populate_existing=True)
            if call is None:
                return "missing"
            if not call.monitored:
                return "not_monitored"
            finished = await s.scalar(select(Transcript.id).where(
                Transcript.call_id == call_id, Transcript.is_current,
                Transcript.status.in_(("completed", "partial"))))
            if finished is None:
                return "no_transcript"
            jobs = [j for j in await latest_jobs(s, call_id)
                    if j.kind == "full" and j.transcript_id == finished]
            asked = call.analysis_requested_at
            if not jobs or any(j.status in ("queued", "running") for j in jobs) or (
                    asked and all(j.created_at < asked for j in jobs)):
                return "waiting"
            call.analysis_requested_at = await _now(s)
            await s.flush()
            await audit.append(s, officer_id, "analysis_requested", f"call:{call_id}",
                               {"previousRun": max(j.run for j in jobs)})
            return "ok"

    async def review(self, prison_id: str, officer_id: str, detection_id: uuid.UUID,
                     outcome: str, note: str) -> tuple[str, Detection | None]:
        """('ok', row), ('missing', None) or ('reviewed', row): reviewed once only."""
        async with transaction(self.sessions, prison_id) as s:
            # Read first: FOR UPDATE would apply the review policy and hide a reviewed row.
            found = await s.get(Detection, detection_id)
            if found is None:
                return "missing", None
            if found.status != "pending_review":
                return "reviewed", found
            now = await _now(s)
            done = await s.scalar(
                update(Detection).where(Detection.id == detection_id,
                                        Detection.status == "pending_review")
                .values(status="reviewed", review_outcome=outcome,
                        reviewed_by=uuid.UUID(officer_id), reviewed_at=now, review_note=note,
                        updated_at=now).returning(Detection.id))
            if done is None:  # reviewed by someone else a moment ago
                return "reviewed", found
            await s.refresh(found)
            await audit.append(s, officer_id, "detection_reviewed", f"detection:{detection_id}",
                               {"callId": str(found.call_id), "outcome": outcome,
                                "category": found.category, "severity": found.severity})
            return "ok", found


async def not_found_again(s: AsyncSession, found: Sequence[Detection]) -> set[uuid.UUID]:
    """Open findings that the newest finished analysis of the whole call did not make again.
    They stay open: only an officer closes a finding, and the analysis can miss things."""
    waiting = [d for d in found if d.status == "pending_review"]
    if not waiting:
        return set()
    runs: dict[uuid.UUID, dict[int, list[DetectionJob]]] = {}
    for j in await s.scalars(select(DetectionJob).where(
            DetectionJob.transcript_id.in_({d.transcript_id for d in waiting}),
            DetectionJob.kind == FULL)):
        runs.setdefault(j.transcript_id, {}).setdefault(j.run, []).append(j)
    gone = set()
    for d in waiting:
        if of := runs.get(d.transcript_id):
            newest = of[max(of)]
            if all(j.status == "done" for j in newest) and d.last_job_id not in {
                    j.id for j in newest}:
                gone.add(d.id)
    return gone
