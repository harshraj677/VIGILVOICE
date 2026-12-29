"""Call records in PostgreSQL.

ApiCalls runs as vigilvoice_api and sees one prison. WorkerCalls runs as
vigilvoice_worker and sees all prisons. Each change and its audit entry
share a transaction.
"""

from datetime import UTC, date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from . import audit, authorization
from .db import Sessions, transaction
from .models import Call

Status = Literal["queued", "live", "transcribing", "analysing", "complete", "partial", "failed"]
WAITING = ("queued", "transcribing")


class CallRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source: Literal["live", "upload"] = "upload"
    prison_id: str
    inmate_id: UUID | None = None
    contact_id: UUID | None = None
    authority_ref: str | None = None
    notice_played_at: datetime | None = None
    monitored: bool = True
    started_at: datetime
    ended_at: datetime | None = None
    audio_key: str | None = None
    audio_sha256: str | None = None
    delete_after: date | None = None  # PENDING: retention periods need counsel
    status: Status = "queued"
    failure_reason: str | None = None
    failed_at: datetime | None = None
    reprocess_requested_at: datetime | None = None
    upload_key: UUID | None = None
    request_hash: str | None = None


class SameAudio(Exception):
    """This prison already holds the recording, under another key."""

    def __init__(self, call_id: UUID) -> None:
        super().__init__(str(call_id))
        self.call_id = call_id


async def lock(session: AsyncSession, seed: int, value: str) -> None:
    """Held until the transaction ends."""
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:v, :s))"),
                          {"v": value, "s": seed})


class ApiCalls:
    def __init__(self, sessions: Sessions) -> None:
        self.sessions = sessions

    async def create(self, record: CallRecord, actor: str,
                     confirm_separate: bool = False) -> CallRecord | None:
        """Save a new call and return None.

        If the key was used before, return that call and save nothing. Raise
        SameAudio if the recording is already here and not confirmed as separate.
        """
        async with transaction(self.sessions, record.prison_id) as s:
            # Always key then audio, so two uploads cannot deadlock or both pass.
            if record.upload_key:
                await lock(s, 1, f"{record.prison_id}:{record.upload_key}")
                used = await s.scalar(select(Call).where(
                    Call.prison_id == record.prison_id, Call.upload_key == record.upload_key))
                if used:
                    return CallRecord.model_validate(used)
            same: list[UUID] = []
            if record.audio_sha256:
                await lock(s, 2, f"{record.prison_id}:{record.audio_sha256}")
                same = list(await s.scalars(select(Call.id).where(
                    Call.prison_id == record.prison_id, Call.source == "upload",
                    Call.audio_sha256 == record.audio_sha256).order_by(Call.started_at)))
            if same and not confirm_separate:
                raise SameAudio(same[0])
            s.add(Call(**record.model_dump()))
            await s.flush()
            await audit.append(s, actor, "upload", f"call:{record.id}")
            if same:
                await audit.append(s, actor, "upload_separate_confirmed", f"call:{record.id}",
                                   {"sameAudioAs": [str(i) for i in same]})
        return None

    async def authority_problem(self, prison_id: str, reference: str) -> str | None:
        async with transaction(self.sessions, prison_id) as s:
            return await authorization.authority_problem(s, reference)

    async def get(self, prison_id: str, call_id: UUID) -> CallRecord | None:
        async with transaction(self.sessions, prison_id) as s:
            row = await s.get(Call, call_id)
            return CallRecord.model_validate(row) if row else None

    async def note(self, prison_id: str, call_id: UUID, actor: str, action: str) -> None:
        async with transaction(self.sessions, prison_id) as s:
            await audit.append(s, actor, action, f"call:{call_id}")

    async def retry(self, record: CallRecord, actor: str) -> bool:
        """Move a failed call back to queued. Only one caller can win."""
        async with transaction(self.sessions, record.prison_id) as s:
            won = await s.scalar(update(Call).where(Call.id == record.id, Call.status == "failed")
                                 .values(status="queued", failure_reason=None, failed_at=None)
                                 .returning(Call.id))
            if won:
                previous = {"previousReason": record.failure_reason,
                            "previousFailedAt": record.failed_at.isoformat()
                            if record.failed_at else None}
                await audit.append(s, actor, "upload_retry", f"call:{record.id}", previous)
            return won is not None

    async def mark_queue_failed(self, prison_id: str, call_id: UUID, actor: str) -> None:
        async with transaction(self.sessions, prison_id) as s:
            # Only while still queued: a worker may have received the job after all.
            changed = await s.scalar(update(Call).where(Call.id == call_id, Call.status == "queued")
                                     .values(status="failed", failure_reason="queue_unavailable",
                                             failed_at=datetime.now(UTC)).returning(Call.id))
            if changed:
                await audit.append(s, actor, "upload_failed", f"call:{call_id}",
                                   {"reason": "queue_unavailable"})


class WorkerCalls:
    ACTOR = "system:upload-worker"

    def __init__(self, sessions: Sessions) -> None:
        self.sessions = sessions

    async def get(self, call_id: UUID) -> CallRecord | None:
        async with transaction(self.sessions) as s:
            row = await s.get(Call, call_id)
            return CallRecord.model_validate(row) if row else None

    async def set_waiting(self, call_id: UUID, status: Literal["queued", "transcribing"]) -> bool:
        """Change between queued and transcribing. False if the call moved on."""
        async with transaction(self.sessions) as s:
            return await s.scalar(update(Call).where(Call.id == call_id, Call.status.in_(WAITING))
                                  .values(status=status).returning(Call.id)) is not None

    async def fail(self, call_id: UUID, reason: str) -> None:
        async with transaction(self.sessions) as s:
            changed = await s.scalar(update(Call).where(Call.id == call_id, Call.status.in_(WAITING))
                                     .values(status="failed", failure_reason=reason,
                                             failed_at=datetime.now(UTC)).returning(Call.id))
            if changed:
                await audit.append(s, self.ACTOR, "processing_failed", f"call:{call_id}",
                                   {"reason": reason})

    async def waiting_uploads(self) -> list[UUID]:
        async with transaction(self.sessions) as s:
            return list(await s.scalars(select(Call.id).where(
                Call.source == "upload", Call.status.in_(WAITING))))
