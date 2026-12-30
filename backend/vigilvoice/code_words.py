"""Code words that a prison's officers manage: the dictionary, and finding its words.

A match is exact: the listed phrase, or one of its approved aliases, stands in a final line as
whole words. Capitals and punctuation do not count; spelling does, so other spellings
and transliterations are added as aliases. A match says that these words were said. It does not
say that they were meant as code, and an unlisted phrase is never called a code word here.

The meaning is also sent to the AI model as a hint. What the model then finds is its own
finding, apart from the match.
"""
from __future__ import annotations

import unicodedata
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from . import audit
from .auth import Officer, require_monitor, require_supervisor
from .db import transaction
from .errors import ApiError
from .models import CodeWord, CodeWordHistory
from .threat_cues import norm

CATEGORY = "code_word"
PROVIDER, MODEL, VERSION = "dictionary", "officer-code-words", "exact"


@dataclass(frozen=True)
class Entry:
    id: str
    phrase: str
    meaning: str
    severity: str
    forms: tuple[str, ...]  # the phrase and its aliases


@dataclass(frozen=True)
class Match:
    entry: Entry
    segment_id: int
    quote: str  # as it stands in the line


def entry_of(row: CodeWord) -> Entry:
    return Entry(str(row.id), row.phrase, row.meaning, row.severity, (row.phrase, *row.aliases))


def spans(text: str) -> list[tuple[str, int, int]]:
    """Each word as `norm` writes it, with where it stands in the text."""
    found: list[tuple[str, int, int]] = []
    start: int | None = None
    for i, ch in enumerate([*text, " "]):
        kind = unicodedata.category(ch)
        inside = kind[0] in "LMN" or kind == "Cf"
        if inside and start is None:
            start = i
        elif not inside and start is not None:
            if word := norm(text[start:i]):
                found.append((word, start, i))
            start = None
    return found


def find(entries: Iterable[Entry], lines: Iterable[tuple[int, str]]) -> list[Match]:
    """Every entry said in every line, once for each line."""
    wanted = [(e, [norm(form).split() for form in e.forms]) for e in entries]
    matches = []
    for segment_id, text in lines:
        words = spans(text)
        plain = [w for w, _, _ in words]
        for entry, forms in wanted:
            for form in sorted((f for f in forms if f), key=len, reverse=True):
                at = next((i for i in range(len(plain) - len(form) + 1)
                           if plain[i:i + len(form)] == form), None)
                if at is not None:
                    matches.append(Match(entry, segment_id,
                                         text[words[at][1]:words[at + len(form) - 1][2]]))
                    break
    return matches


def explanation(entry: Entry) -> str:
    return (f"“{entry.phrase}” is in this prison's list of code words, where it "
            f"means: {entry.meaning}. The listed words, or an approved spelling of them, were "
            "said. This does not show that they were meant as code.")


# The officers' side

router = APIRouter(prefix="/v1/code-words")
Phrase = Field(min_length=2, max_length=100)
Language = Literal["hi-IN", "kn-IN", "en-IN", "mixed"]
Severity = Literal["low", "medium", "high"]


def cleaned(value: str) -> str:
    value = " ".join(value.split())
    if len(norm(value)) < 2:
        raise ValueError("needs at least two letters")
    return value


class Texts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("phrase", "meaning", check_fields=False)
    @classmethod
    def _text(cls, value: str | None) -> str | None:
        return None if value is None else cleaned(value)

    @field_validator("aliases", check_fields=False)
    @classmethod
    def _aliases(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        if any(len(v) > 100 for v in value):
            raise ValueError("each alias has at most 100 characters")
        return list({norm(v): cleaned(v) for v in value}.values())


class NewWord(Texts):
    phrase: str = Phrase
    aliases: list[str] = Field(default=[], max_length=20)
    language: Language
    meaning: str = Field(min_length=3, max_length=200)
    severity: Severity = "medium"


class Change(Texts):
    phrase: str | None = Field(default=None, min_length=2, max_length=100)
    aliases: list[str] | None = Field(default=None, max_length=20)
    language: Language | None = None
    meaning: str | None = Field(default=None, min_length=3, max_length=200)
    severity: Severity | None = None
    active: bool | None = None


FIELDS = ("phrase", "aliases", "language", "meaning", "severity", "active")


def shown(row: CodeWord) -> dict[str, Any]:
    return {"codeWordId": str(row.id), **{f: getattr(row, f) for f in FIELDS},
            "createdBy": str(row.created_by), "createdAt": row.created_at.isoformat(),
            "updatedBy": str(row.updated_by), "updatedAt": row.updated_at.isoformat()}


def listed_already(e: IntegrityError) -> ApiError:
    if "code_words_phrase_key" not in str(e.orig):
        raise e
    return ApiError(409, "This phrase is already in the list, perhaps switched off.",
                    code="already_listed")


@router.get("")
async def listing(request: Request, officer: Officer = Depends(require_monitor)
                  ) -> dict[str, Any]:
    async with transaction(request.app.state.sessions, officer.prison_id) as s:
        rows = list(await s.scalars(select(CodeWord).order_by(
            CodeWord.active.desc(), CodeWord.phrase_key)))
        await audit.append(s, officer.id, "code_words_viewed", f"prison:{officer.prison_id}")
    return {"codeWords": [shown(r) for r in rows], "canChange": officer.role == "supervisor"}


@router.post("", status_code=201)
async def create(body: NewWord, request: Request,
                 officer: Officer = Depends(require_supervisor)) -> dict[str, Any]:
    me = uuid.UUID(officer.id)
    try:
        async with transaction(request.app.state.sessions, officer.prison_id) as s:
            row = CodeWord(prison_id=officer.prison_id, phrase_key=norm(body.phrase),
                           created_by=me, updated_by=me, **body.model_dump())
            s.add(row)
            await s.flush()
            await s.refresh(row)
            s.add(CodeWordHistory(code_word_id=row.id, prison_id=row.prison_id, officer_id=me,
                                  action="created", detail=body.model_dump()))
            await s.flush()
            # The words themselves are in the history only, which stays inside the prison.
            await audit.append(s, officer.id, "code_word_created", f"code_word:{row.id}")
            return shown(row)
    except IntegrityError as e:
        raise listed_already(e) from None


@router.post("/{word_id}/update")
async def update(word_id: uuid.UUID, body: Change, request: Request,
                 officer: Officer = Depends(require_supervisor)) -> dict[str, Any]:
    wanted = body.model_dump(exclude_none=True)
    if not wanted:
        raise ApiError(422, "Send at least one field to change.")
    me = uuid.UUID(officer.id)
    try:
        async with transaction(request.app.state.sessions, officer.prison_id) as s:
            row = await s.get(CodeWord, word_id, with_for_update=True)
            if row is None:
                raise ApiError(404, "Not found")
            changed = {k: {"from": getattr(row, k), "to": v} for k, v in wanted.items()
                       if getattr(row, k) != v}
            if not changed:
                return shown(row)
            for name in changed:
                setattr(row, name, wanted[name])
            row.phrase_key, row.updated_by = norm(row.phrase), me
            row.updated_at = (await s.execute(select(func.clock_timestamp()))).scalar_one()
            action = "updated" if set(changed) != {"active"} else (
                "activated" if row.active else "deactivated")
            await s.flush()
            s.add(CodeWordHistory(code_word_id=row.id, prison_id=row.prison_id, officer_id=me,
                                  action=action, detail=changed))
            await s.flush()
            await audit.append(s, officer.id, f"code_word_{action}", f"code_word:{row.id}",
                               {"fields": sorted(changed)})
            return shown(row)
    except IntegrityError as e:
        raise listed_already(e) from None


@router.get("/{word_id}/history")
async def history(word_id: uuid.UUID, request: Request,
                  officer: Officer = Depends(require_monitor)) -> dict[str, Any]:
    async with transaction(request.app.state.sessions, officer.prison_id) as s:
        if await s.get(CodeWord, word_id) is None:
            raise ApiError(404, "Not found")
        rows = list(await s.scalars(select(CodeWordHistory).where(
            CodeWordHistory.code_word_id == word_id).order_by(CodeWordHistory.id)))
    return {"history": [{"action": r.action, "officerId": str(r.officer_id), "detail": r.detail,
                         "at": r.created_at.isoformat()} for r in rows]}
