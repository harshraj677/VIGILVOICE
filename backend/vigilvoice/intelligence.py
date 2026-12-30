"""Module 3: the conversation intelligence report of one call.

    GET  /v1/calls/{id}/report    everything found in the current transcript, in one answer
    POST /v1/calls/{id}/analyse   ask the worker to analyse a finished transcript once more

The report stores nothing: it is put together from the summary, the findings, the officers'
decisions and the transcript as they are now. Each quote is looked up in its stored line
again, and one that is not there is left out and counted. The names of its fields are those
of the team's specification. Times are seconds from the start of the call.

A report describes what an automatic analysis noticed. It is never proof, and nothing here
acts on anyone.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import audit
from .auth import Officer, require_reader
from .db import Sessions, transaction
from .detection import (FOUND_CATEGORIES, SEVERITIES, Certainty, Explicitness, FoundCategory,
                        Immediacy, Level, Severity, language_of, place)
from .detection_api import NOT_FOUND, NOTICE, database, overall, repo, why
from .detection_store import latest_jobs, line_of, not_found_again, shown_transcript
from .errors import ApiError
from .models import (Alert, Call, Detection, DetectionEvidence, ReportTranslation,
                     TranscriptSegment)
from .translation import NOTE, Need
from .translation_store import quote_need
from .voice_report import FindingVoice, Voice, fit_of, voice_of

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/calls")
AROUND = 2  # lines of context before the first quote and after the last

Timing = Literal["word", "provider", "estimated"]
Verdict = Literal["not_verified", "officer_confirmed", "officer_unclear", "officer_false_alarm"]


class Part(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Mark(Part):
    """Where the quote stands in its line, in UTF-16 units as JavaScript counts."""

    start: int
    end: int


class Quoted(Part):
    segment_id: str
    evidence_text: str
    language: str | None
    translated_evidence: str | None
    translation_uncertain: bool
    speaker_id: str | None  # a side of a live call, or the speech service's label
    start_time: float
    end_time: float
    timing: Timing  # word: the quote itself. provider, estimated: the whole line
    mark: Mark

    @model_validator(mode="after")
    def forward(self) -> Quoted:
        if not (0 <= self.start_time <= self.end_time and 0 <= self.mark.start < self.mark.end):
            raise ValueError("a quote ends before it starts")
        return self


class ContextLine(Part):
    segment_id: str
    speaker_id: str | None
    start_time: float
    language: str | None
    text: str


class Found(Part):
    finding_id: str
    alert_id: str | None
    review_status: str  # of its alert; pending_review or reviewed when it has none
    assigned_officer: str | None
    verdict: Verdict
    not_found_again: bool  # by the newest analysis of the whole call. It stays open
    also_flagged_as: list[FoundCategory]  # the same words, in another finding
    threat_category: FoundCategory
    risk_severity: Severity
    severity_reason: str
    explicitness: Explicitness | None
    specificity: Level
    immediacy: Immediacy
    certainty: Certainty
    mentioned_target: str | None
    time_reference: str | None
    evidence: list[Quoted]
    context_before: list[ContextLine]
    context_after: list[ContextLine]
    contextual_explanation: str
    alternative_interpretation: str
    uncertainty_notes: list[str]
    recommended_review_actions: list[str]
    voice: FindingVoice | None = None  # how it sounded. It changes nothing above


class CategoryCount(Part):
    category: FoundCategory
    findings: int
    highest_severity: Severity


class Report(Part):
    notice: str
    recording_id: str
    transcript_id: str | None
    transcript_version: int | None
    analysis: Literal["not_analysed", "not_started", "in_progress", "incomplete", "done"]
    can_analyse_again: bool
    outdated: bool  # written by an earlier version of the analysis, which gave less detail
    language: list[str]
    duration: float | None
    conversation_summary: str | None
    overall_risk: Severity | None
    overall_risk_reason: str
    requires_human_review: bool
    threat_categories: list[CategoryCount]
    findings: list[Found]
    uncertainty_notes: list[str]
    recommended_review_actions: list[str]
    quotes_left_out: int
    voice: Voice


def speaker(s: TranscriptSegment) -> str | None:
    return s.channel if s.channel in ("inmate", "outside") else s.speaker_label


def quote_of(e: DetectionEvidence, s: TranscriptSegment) -> Quoted | None:
    """The stored quote, found again in the stored line. None: the line does not say it."""
    found = place(e.quote, line_of(s))
    if found is None:
        return None
    return Quoted(
        segment_id=str(s.id), evidence_text=found.text, language=language_of(found.text, s.lang),
        translated_evidence=e.translation, translation_uncertain=e.translation_unsure,
        speaker_id=speaker(s), start_time=found.start_ms / 1000, end_time=found.end_ms / 1000,
        timing=found.timing,  # type: ignore[arg-type]
        mark=Mark(start=found.start, end=found.end))


def verdict(d: Detection, a: Alert | None) -> Verdict:
    said = a.assessment if a and a.assessment else {
        "concern": "confirmed", "no_concern": "false_alarm"}.get(d.review_outcome or "")
    return f"officer_{said}" if said else "not_verified"  # type: ignore[return-value]


def notes_on(d: Detection, quotes: list[Quoted]) -> list[str]:
    notes = [d.uncertainty] if d.uncertainty else []
    if any(q.translation_uncertain for q in quotes):
        notes.append("The translation is uncertain. Rely on the original words.")
    if any(not q.translated_evidence and not (q.language or "").startswith("en")
           for q in quotes) and d.explicitness is None:
        notes.append("Found by an earlier version of the analysis, which gave no translation.")
    if d.certainty == "low":
        notes.append("The AI was not sure of this reading.")
    if d.incomplete:
        notes.append("Words are missing near this passage, or the transcript is unfinished.")
    if any(q.timing == "estimated" for q in quotes):
        notes.append("The time is an estimate for the whole line, not for the quoted words.")
    elif any(q.timing == "provider" for q in quotes):
        notes.append("The time is that of the whole line: the words have no times of their own.")
    if any(q.speaker_id is None for q in quotes):
        notes.append("Who spoke was not identified.")
    elif any(q.speaker_id not in ("inmate", "outside") for q in quotes):
        notes.append("The speaker label comes from the speech service and names no one.")
    return notes


def steps_for(d: Detection, quotes: list[Quoted]) -> list[str]:
    steps = ["Listen to the passage, with what comes before and after it."]
    if d.category == "distress":
        steps.insert(0, "Check now that the person is safe and well.")
    if any(not (q.language or "").startswith("en") for q in quotes):
        steps.append("Have someone who speaks the language confirm the translation.")
    return [*steps, *(x for x in d.review_steps if x not in steps)]


NOT_AGAIN = ("The newest analysis of the whole call did not find this again. It stays open until "
             "an officer decides.")


def same_words(a: Found, b: Found) -> bool:
    return any(x.segment_id == y.segment_id and x.mark.start < y.mark.end
               and y.mark.start < x.mark.end for x in a.evidence for y in b.evidence)


def top(levels: list[str]) -> Any:
    return max(levels, key=SEVERITIES.index) if levels else None


def risk(state: str, findings: list[Found]) -> tuple[Any, str]:
    """The highest severity of what an officer has not called a false alarm. No average and
    no score: one critical finding counts whole."""
    counted = [f for f in findings if f.verdict != "officer_false_alarm"]
    aside = len(findings) - len(counted)
    unfinished = {"in_progress": " The analysis is still running.",
                  "incomplete": " Part of the transcript could not be analysed, so this may be "
                                "too low."}.get(state, "")
    if not counted:
        if state == "done":
            return None, ("Officers called every finding a false alarm." if aside
                          else "The analysis found no potential threat. It can miss things.")
        return None, "Not assessed." + unfinished
    level = top([f.risk_severity for f in counted])
    first = next(f for f in counted if f.risk_severity == level)
    text = (f"The highest of {len(counted)} finding{'s' if len(counted) > 1 else ''}: "
            f"{first.severity_reason}")
    if aside:
        text += f" {aside} called a false alarm by an officer {'is' if aside == 1 else 'are'} not counted."
    return level, text + unfinished


async def build(s: AsyncSession, call: Call, listens: bool = False) -> Report:
    """`listens`: whether the emotion worker is switched on."""
    run = await shown_transcript(s, call)
    every = await latest_jobs(s, call.id) if call.monitored else []
    jobs = [j for j in every if run is not None and j.transcript_id == run.id]
    full = [j for j in jobs if j.kind == "full"]
    state = overall(call, jobs)
    findings: list[Found] = []
    left_out = 0
    segments: dict[int, TranscriptSegment] = {}
    order: list[TranscriptSegment] = []
    if run is not None:
        order = list(await s.scalars(select(TranscriptSegment).where(
            TranscriptSegment.transcript_id == run.id).order_by(
            TranscriptSegment.start_time_ms, TranscriptSegment.segment_index)))
        segments = {x.id: x for x in order}
        index = {x.id: i for i, x in enumerate(order)}
        rows = (await s.execute(select(Detection, Alert).outerjoin(
            Alert, Alert.detection_id == Detection.id).where(
            Detection.transcript_id == run.id))).all()
        proof: dict[uuid.UUID, list[DetectionEvidence]] = {}
        for e in await s.scalars(select(DetectionEvidence).where(
                DetectionEvidence.detection_id.in_([d.id for d, _ in rows]))
                .order_by(DetectionEvidence.start_ms, DetectionEvidence.id)):
            proof.setdefault(e.detection_id, []).append(e)
        gone = await not_found_again(s, [d for d, _ in rows])
        for d, a in rows:
            quotes = []
            for e in proof.get(d.id, []):
                line = segments.get(e.segment_id)
                quote = quote_of(e, line) if line else None
                if quote:
                    quotes.append(quote)
                else:
                    left_out += 1
                    log.error("finding %s: a quote is not in its line", d.id)
            if not quotes:
                continue
            quotes.sort(key=lambda q: q.start_time)
            at = [index[int(q.segment_id)] for q in quotes]

            def lines(rows: list[TranscriptSegment]) -> list[ContextLine]:
                return [ContextLine(segment_id=str(x.id), speaker_id=speaker(x), text=x.text,
                                    start_time=x.start_time_ms / 1000, language=x.lang)
                        for x in rows]

            findings.append(Found(
                finding_id=str(d.id), alert_id=str(a.id) if a else None,
                review_status=a.status if a else d.status,
                assigned_officer=str(a.assigned_to) if a and a.assigned_to else None,
                verdict=verdict(d, a), also_flagged_as=[],
                not_found_again=d.id in gone and verdict(d, a) == "not_verified", threat_category=d.category,  # type: ignore[arg-type]
                risk_severity=d.severity, severity_reason=why(d),  # type: ignore[arg-type]
                explicitness=d.explicitness, specificity=d.specificity,  # type: ignore[arg-type]
                immediacy=d.immediacy, certainty=d.certainty,  # type: ignore[arg-type]
                mentioned_target=d.target, time_reference=d.time_reference, evidence=quotes,
                context_before=lines(order[max(0, min(at) - AROUND):min(at)]),
                context_after=lines(order[max(at) + 1:max(at) + 1 + AROUND]),
                contextual_explanation=d.explanation,
                alternative_interpretation=d.innocent_reading,
                uncertainty_notes=notes_on(d, quotes),
                recommended_review_actions=steps_for(d, quotes)))
    for f in findings:
        if f.not_found_again:
            f.uncertainty_notes.insert(0, NOT_AGAIN)
        f.also_flagged_as = sorted({
            g.threat_category for g in findings if g.threat_category != f.threat_category
            and g.verdict != "officer_false_alarm" and same_words(f, g)})
    findings.sort(key=lambda f: (-SEVERITIES.index(f.risk_severity), f.evidence[0].start_time))
    voice = await voice_of(s, call, run, order, {q.segment_id for f in findings for q in f.evidence
                                           if f.verdict != "officer_false_alarm"}, listens)
    if voice.state == "done":
        heard = {x.segment_id: x for x in voice.lines}
        for f in findings:
            f.voice = fit_of(f.threat_category, [heard[i].emotion for i in dict.fromkeys(
                q.segment_id for q in f.evidence) if i in heard])
    level, reason = risk(state, findings)
    if run is None:
        reason = ("A private call is never analysed." if not call.monitored
                  else "There is no transcript to assess yet.")

    groups: list[CategoryCount] = []
    for c in FOUND_CATEGORIES:
        if of := [f.risk_severity for f in findings
                  if f.threat_category == c and f.verdict != "officer_false_alarm"]:
            groups.append(CategoryCount(category=c,  # type: ignore[arg-type]
                                        findings=len(of), highest_severity=top(list(of))))

    notes = [j.limits for j in full if j.limits]
    if run is not None:
        if run.status == "partial":
            notes.append("Part of this call was not transcribed.")
        elif run.gaps:
            notes.append(f"Words are missing in {len(run.gaps)} "
                         f"place{'s' if len(run.gaps) > 1 else ''}.")
        if any(x.channel == "unknown" for x in order):
            notes.append("This recording does not show which voice is the prisoner's. Speaker "
                         "numbers are the speech service's guess. Where the AI's text says who "
                         "spoke, listen before relying on it.")
        if any(x.timing == "estimated" for x in order):
            notes.append("The times of the lines are estimates: the speech service gave none.")
    if state == "incomplete":
        notes.append("Part of the transcript could not be analysed. Ask for it again.")
    if rejected := sum(j.rejected for j in full):
        notes.append(f"{rejected} further finding{'s were' if rejected > 1 else ' was'} dropped "
                     "because the words quoted are not in the transcript.")
    if len({j.transcript_id for j in every}) > 1:
        notes.append("An earlier transcript of this call was analysed too. Its alerts are in "
                     "the alert list and not in this report.")

    parts = [j for j in sorted(full, key=lambda j: j.first_index) if j.summary]
    summary = parts[0].summary if len(parts) == 1 and len(full) == 1 else "\n\n".join(
        f"Part {full.index(j) + 1} of {len(full)}: {j.summary}" for j in parts) or None
    actions = list(dict.fromkeys(x for f in findings if f.verdict == "not_verified"
                                 for x in f.recommended_review_actions))
    return Report(
        notice=NOTICE, recording_id=str(call.id), transcript_id=str(run.id) if run else None,
        transcript_version=run.version if run else None, analysis=state,  # type: ignore[arg-type]
        can_analyse_again=bool(run and run.is_current and full and state in ("done", "incomplete")),
        outdated=bool(full) and state == "done" and any(not j.summary for j in full),
        language=sorted({x.lang for x in order if x.lang}),
        duration=(run.audio_duration_ms / 1000 if run and run.audio_duration_ms
                  else max(x.end_time_ms for x in order) / 1000 if order else None),
        conversation_summary=summary, overall_risk=level, overall_risk_reason=reason,
        requires_human_review=any(f.verdict == "not_verified" for f in findings),
        threat_categories=groups, findings=findings, uncertainty_notes=notes,
        recommended_review_actions=actions, quotes_left_out=left_out, voice=voice)


@router.get("/{call_id}/report", response_model=Report)
async def report(call_id: UUID, request: Request,
                 officer: Officer = Depends(require_reader)) -> Report:
    async with database(), transaction(request.app.state.sessions, officer.prison_id) as s:
        call = await s.get(Call, call_id)
        if call is None:
            raise ApiError(404, NOT_FOUND)
        made = await build(s, call, request.app.state.settings.emotion_enabled)
        # No content is returned unless this entry is saved.
        await audit.append(s, officer.id, "intelligence_report_open", f"call:{call_id}",
                           {"findings": len(made.findings), "transcriptId": made.transcript_id})
    return made


REFUSED = {
    "not_monitored": (409, "A private call is never analysed."),
    "no_transcript": (409, "There is no finished transcript to analyse."),
    "waiting": (409, "This call is already waiting to be analysed."),
}


@router.post("/{call_id}/analyse", status_code=202)
async def analyse(call_id: UUID, request: Request,
                  officer: Officer = Depends(require_reader)) -> dict[str, str]:
    """After a failure, or for a call analysed by an earlier version. What officers have
    decided stays: the same words are not raised again."""
    async with database():
        result = await repo(request).ask_again(officer.prison_id, officer.id, call_id)
    if result == "missing":
        raise ApiError(404, NOT_FOUND)
    if result != "ok":
        status, text = REFUSED[result]
        raise ApiError(status, text, code=f"analysis_{result}")
    return {"callId": str(call_id), "analysis": "in_progress"}


async def previews(sessions: Sessions, officer: Officer, alerts: list[Alert],
                   language: str | None = None) -> dict[uuid.UUID, dict[str, Any]]:
    """The words quoted for each alert's finding, for lists and banners. The first quote is
    at the top level and every quote, in order of time, in `words`. Audited by alert, as these
    are words from a call. Opening the evidence is still needed before a decision.
    `language`: also the translations that are already kept (`localized`, or None). A list never
    asks for one."""
    wanted = {a.detection_id: a.id for a in alerts if a.detection_id}
    if not wanted:
        return {}
    shown: dict[uuid.UUID, dict[str, Any]] = {}
    async with transaction(sessions, officer.prison_id) as s:
        rows = (await s.execute(
            select(Detection, DetectionEvidence, TranscriptSegment)
            .join(DetectionEvidence, DetectionEvidence.detection_id == Detection.id)
            .join(TranscriptSegment, TranscriptSegment.id == DetectionEvidence.segment_id)
            .where(Detection.id.in_(wanted))
            .order_by(DetectionEvidence.start_ms, DetectionEvidence.id))).all()
        gone = await not_found_again(s, list({d.id: d for d, _, _ in rows}.values()))
        closed = {a.detection_id for a in alerts if a.assessment}
        kept: dict[uuid.UUID, dict[str, Any]] = {} if language is None else {
            r.call_id: r.texts for r in await s.scalars(select(ReportTranslation).where(
                ReportTranslation.call_id.in_({a.call_id for a in alerts}),
                ReportTranslation.language == language))}

        def translated(d: Detection, need: Need | None) -> dict[str, Any]:
            if language is None:
                return {}
            return {"localized": kept.get(d.call_id, {}).get(need.key) if need else None}

        for d, e, line in rows:
            quote = quote_of(e, line)
            if quote is None:
                continue
            part = {
                "quote": quote.evidence_text, "language": quote.language,
                "translation": quote.translated_evidence,
                "translationUnsure": quote.translation_uncertain,
                "speaker": quote.speaker_id, "startMs": round(quote.start_time * 1000),
                "endMs": round(quote.end_time * 1000), "timing": quote.timing,
                **translated(d, quote_need(e, line, language) if language else None)}
            if d.id not in shown:
                about = translated(d, Need(NOTE, d.explanation)).get("localized")
                shown[d.id] = {**part, "quotes": 0, "words": [], "target": d.target,
                               **({} if language is None else {"explanationLocalized": about}),
                               "explanation": d.explanation, "severityReason": why(d),
                               "notFoundAgain": d.id in gone and d.id not in closed}
            shown[d.id]["quotes"] += 1
            shown[d.id]["words"].append(part)
        await audit.append(s, officer.id, "alert_quotes_shown", f"prison:{officer.prison_id}",
                           {"alertIds": sorted(str(wanted[i]) for i in shown)})
    return shown
