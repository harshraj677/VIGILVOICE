"""Module 3: how the voices sounded, as part of the conversation intelligence report.

What the emotion worker heard is put beside the findings and never into them. THE SEVERITY OF A
FINDING, ITS ALERT AND THE OVERALL RISK DO NOT DEPEND ON ANYTHING HERE. A threat said in a calm
voice is still a threat: planned harm often sounds calm. An angry voice is no threat by itself.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .emotion import Emotion, Heard, Unsure
from .models import (Call, Detection, DetectionEvidence, Transcript, TranscriptSegment,
                     VoiceEmotions)

STRAINED: tuple[Emotion, ...] = ("anger", "fear", "distress", "sadness", "disgust")
_HOSTILE: tuple[Emotion, ...] = ("anger", "disgust")
_LOW: tuple[Emotion, ...] = ("sadness", "fear", "distress")
# The emotions one would expect with the words of each category. PROPOSED, for an officer to weigh.
EXPECTED: dict[str, tuple[Emotion, ...]] = {
    "threat": _HOSTILE, "coercion": _HOSTILE, "planned_violence": _HOSTILE, "abuse": _HOSTILE,
    "distress": _LOW, "escape": ("fear", "distress", "anger"),
    "prohibited_activity": ("fear", "distress", "anger")}

Fit = Literal["fits", "other_emotion", "calm", "unclear"]
State = Literal["off", "no_recording", "not_started", "in_progress", "done", "failed"]


class Part(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VoiceLine(Part):
    segment_id: str
    speaker_id: str | None
    start_time: float
    end_time: float
    emotion: Emotion | None  # None: it could not be told, and `unsure` says why
    unsure: Unsure | None
    confidence: float  # of the emotion, from 0 to 1. Not a chance of being right
    scores: dict[str, float]
    flagged: bool  # a finding quotes this line


class Voice(Part):
    state: State
    error: str | None
    model: str | None
    lines: list[VoiceLine]


class FindingVoice(Part):
    """The voice in the lines that a finding quotes."""

    fit: Fit
    emotions: list[Emotion]


def fit_of(category: str, heard: list[Emotion | None]) -> FindingVoice | None:
    """Do the words and the voice point the same way? Any one line is enough for `fits`.
    None: a word of the prison's own list, which says nothing about how it should sound."""
    if category not in EXPECTED:
        return None
    emotions = list(dict.fromkeys(e for e in heard if e))
    if any(e in EXPECTED[category] for e in emotions):
        fit: Fit = "fits"
    elif any(e != "calm" for e in emotions):
        fit = "other_emotion"
    else:
        fit = "calm" if emotions else "unclear"
    return FindingVoice(fit=fit, emotions=emotions)


def state_of(row: VoiceEmotions | None, call: Call, run: Transcript | None, on: bool) -> State:
    if row is not None and row.status in ("done", "failed"):
        return row.status  # type: ignore[return-value]
    if not on:  # a row that waits for a worker that is switched off will never move
        return "off"
    if row is not None:
        return "in_progress"
    ended = run is not None and run.status in ("completed", "partial")
    return "no_recording" if ended and call.audio_key is None else "not_started"


async def voice_of(s: AsyncSession, call: Call, run: Transcript | None,
                   order: list[TranscriptSegment], quoted: set[str], on: bool) -> Voice:
    row = await s.get(VoiceEmotions, run.id) if run is not None else None
    state = state_of(row, call, run, on)
    if row is None:
        return Voice(state=state, error=None, model=None, lines=[])
    lines = []
    if state == "done":
        for x in order:
            if stored := row.lines.get(str(x.id)):
                heard = Heard.read(stored)
                lines.append(VoiceLine(
                    segment_id=str(x.id), start_time=x.start_time_ms / 1000,
                    end_time=x.end_time_ms / 1000, emotion=heard.emotion, unsure=heard.unsure,
                    speaker_id=x.channel if x.channel in ("inmate", "outside") else x.speaker_label,
                    confidence=heard.confidence, scores=heard.scores,
                    flagged=str(x.id) in quoted))
    return Voice(state=state, error=row.error_code, model=row.model_name, lines=lines)


async def of_detection(s: AsyncSession, d: Detection) -> FindingVoice | None:
    """For the page of its alert. None: the voices of its transcript were not heard."""
    row = await s.get(VoiceEmotions, d.transcript_id)
    if row is None or row.status != "done":
        return None
    ids: list[int] = list(await s.scalars(select(DetectionEvidence.segment_id).where(
        DetectionEvidence.detection_id == d.id).order_by(DetectionEvidence.start_ms)))
    heard = [Heard.read(row.lines[str(i)]) for i in dict.fromkeys(ids) if str(i) in row.lines]
    return fit_of(d.category, [x.emotion for x in heard])


async def state_now(s: AsyncSession, call: Call, run: Transcript | None, on: bool) -> State:
    return state_of(await s.get(VoiceEmotions, run.id) if run is not None else None, call, run, on)
