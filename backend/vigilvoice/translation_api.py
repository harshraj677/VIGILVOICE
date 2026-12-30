"""Module 3: a call's report in Kannada or Hindi, beside the report itself.

    GET  /v1/calls/{id}/report/translation?language=kn   the wording that there is, or hi
    POST /v1/calls/{id}/report/translation?language=kn   ask for what is missing

The report (intelligence.py) does not change with the language. This gives, for each English
text of it, the translation, by the exact English words, and for each quote its place in its line. The
page puts the two together. A text that is not here has no translation, and the page says so.
Neither call reads a transcript with a model or touches a finding, an alert or a decision.
"""
from __future__ import annotations

import logging
import re
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import audit
from .auth import Officer, require_reader
from .db import transaction
from .detection import place
from .detection_api import NOT_FOUND, database, why
from .detection_store import line_of
from .errors import ApiError
from .intelligence import Report, build
from .models import Call, Detection, DetectionEvidence, ReportTranslation, TranscriptSegment
from .translation import NOTE, Language, Need
from .translation_store import ask, needs, notes_of, quote_need, waiting
from .wording import fixed, part_of

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/calls")
FORGET = timedelta(hours=1)  # after this a failure of the service is worth another try
PART = re.compile(r"(?:^|\n\n)Part (\d+) of (\d+): ")
State = Literal["ready", "waiting", "missing", "partial", "unavailable"]


class Part(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Wording(Part):
    text: str
    uncertain: bool  # the model was not sure
    fixed: bool  # a sentence of the program, not the work of a model


class QuoteWording(Part):
    segment_id: str
    start: int  # as `mark` in the report, in UTF-16 units
    end: int
    text: str
    uncertain: bool


class Translation(Part):
    recording_id: str
    language: Language
    # waiting: asked for. missing: nobody has asked. partial, unavailable: tried, and some or
    # all of the AI's words have no translation.
    state: State
    reason: str | None  # a code: why the service gave none
    not_translated: int
    texts: dict[str, Wording]  # by the English text of the report
    quotes: list[QuoteWording]


def state_of(row: ReportTranslation | None, wanted: list[Need]) -> tuple[State, int]:
    have = row.texts if row else {}
    absent = [n for n in wanted if n.key not in have]
    if not absent:
        return "ready", 0
    if row is None:
        return "missing", len(absent)
    if waiting(row):
        return "waiting", len(absent)
    assert row.finished_at
    old = datetime.now(UTC) - row.finished_at > FORGET
    if (row.error_code and old) or (
            not row.error_code and any(n.key not in row.refused for n in absent)):
        return "missing", len(absent)  # the report has changed, or the service may be back
    return ("partial" if len(absent) < len(wanted) else "unavailable"), len(absent)


def kept(row: ReportTranslation | None, need: Need) -> dict[str, Any] | None:
    found: dict[str, Any] | None = row.texts.get(need.key) if row else None
    return found


def in_words(row: ReportTranslation | None, text: str, language: str) -> Wording | None:
    """One English text of the report in this language: from the model, or one of our sentences."""
    if found := kept(row, Need(NOTE, text)):
        return Wording(text=found["text"], uncertain=found["unsure"], fixed=False)
    if sentence := fixed(text, language):
        return Wording(text=sentence, uncertain=False, fixed=True)
    return None


def summary_of(row: ReportTranslation | None, text: str, language: str) -> Wording | None:
    """The summary of a long call is made of parts, each translated by itself. All or none."""
    split = PART.split(text)
    if len(split) == 1:
        return in_words(row, text, language)
    parts = [(split[i], split[i + 1], in_words(row, split[i + 2], language))
             for i in range(1, len(split), 3)]
    if any(p is None for _, _, p in parts):
        return None
    return Wording(text="\n\n".join(part_of(language, i, n) + p.text for i, n, p in parts if p),
                   uncertain=any(p.uncertain for *_, p in parts if p), fixed=False)


def said(r: Report) -> list[str]:
    """Every English text of a report but the summary."""
    texts = [r.overall_risk_reason, *r.uncertainty_notes, *r.recommended_review_actions]
    for f in r.findings:
        texts += [f.severity_reason, f.contextual_explanation, f.alternative_interpretation,
                  *f.uncertainty_notes, *f.recommended_review_actions]
    return texts


async def made(s: AsyncSession, call: Call, language: Language, content: bool) -> Translation:
    row = await s.get(ReportTranslation, (call.id, language), populate_existing=True)
    wanted = await needs(s, call, language)
    state, absent = state_of(row, wanted)
    texts: dict[str, Wording] = {}
    quotes: dict[tuple[str, int, int], QuoteWording] = {}
    if content:
        report = await build(s, call)
        if report.conversation_summary and (
                whole := summary_of(row, report.conversation_summary, language)):
            texts[report.conversation_summary] = whole
        every = said(report)
        if call.monitored:
            for d in await s.scalars(select(Detection).where(Detection.call_id == call.id)):
                every += [why(d), *notes_of(d)]  # an alert's page, also of an earlier transcript
            rows = await s.execute(select(DetectionEvidence, TranscriptSegment).join(
                TranscriptSegment, TranscriptSegment.id == DetectionEvidence.segment_id).join(
                Detection, Detection.id == DetectionEvidence.detection_id).where(
                Detection.call_id == call.id))
            for e, line in rows:
                need, found = quote_need(e, line, language), place(e.quote, line_of(line))
                if need and found and (own := kept(row, need)):
                    quotes[(str(line.id), found.start, found.end)] = QuoteWording(
                        segment_id=str(line.id), start=found.start, end=found.end,
                        text=own["text"], uncertain=own["unsure"])
        for text in every:
            if text not in texts and (own_text := in_words(row, text, language)):
                texts[text] = own_text
    return Translation(
        recording_id=str(call.id), language=language, state=state, not_translated=absent,
        reason=row.error_code if row and state in ("partial", "unavailable") else None,
        texts=texts, quotes=list(quotes.values()))


async def _call(s: AsyncSession, call_id: UUID) -> Call:
    call = await s.get(Call, call_id)
    if call is None:
        raise ApiError(404, NOT_FOUND)
    return call


@router.get("/{call_id}/report/translation", response_model=Translation)
async def translation(call_id: UUID, request: Request, language: Language = Query(),
                      content: bool = True,
                      officer: Officer = Depends(require_reader)) -> Translation:
    """`content=false`: only the state, for a page that waits. That is not audited."""
    async with database(), transaction(request.app.state.sessions, officer.prison_id) as s:
        found = await made(s, await _call(s, call_id), language, content)
        if content:  # no content is returned unless this entry is saved
            await audit.append(s, officer.id, "report_translation_open", f"call:{call_id}",
                               {"language": language, "state": found.state})
    return found


@router.post("/{call_id}/report/translation", response_model=Translation, status_code=202)
async def translate(call_id: UUID, request: Request, language: Language = Query(),
                    officer: Officer = Depends(require_reader)) -> Translation:
    """Asks only for what has no translation. When nothing is missing, or it was asked for
    already, nothing happens."""
    async with database(), transaction(request.app.state.sessions, officer.prison_id) as s:
        call = await _call(s, call_id)
        found = await made(s, call, language, content=False)
        if found.state in ("missing", "partial", "unavailable"):
            await ask(s, call, officer.id, language)
            found = found.model_copy(update={"state": "waiting", "reason": None})
    return found
