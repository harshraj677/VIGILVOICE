"""File checks and the upload steps (docs: AUDIO_UPLOAD.md)."""

import asyncio
import hashlib
import json
import logging
from datetime import UTC, datetime
from typing import BinaryIO, Literal
from uuid import UUID, uuid4

from . import file_names
from .auth import Officer
from .errors import (KEY_REUSED, NO_AUTHORITY, NO_DECLARATION, NO_KEY, NOT_AUDIO, SAME_AUDIO,
                     ApiError)
from .queue import JobQueue
from .records import ApiCalls, CallRecord, SameAudio
from .storage import LocalAudioStore

log = logging.getLogger(__name__)
AudioKind = Literal["wav", "mp3", "m4a", "ogg"]
M4A_BRANDS = {b"M4A ", b"M4B ", b"mp41", b"mp42", b"isom", b"iso2"}
MAX_AUTHORITY = 200  # PROPOSED
SAVE_FAILED = "The recording could not be saved. Try again."


def sniff(head: bytes) -> AudioKind | None:
    """Identify the format from the first bytes. The name and MIME type are ignored.

    This does not prove the file is playable. The worker finds damaged files.
    """
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "wav"
    if head[:4] == b"OggS":
        return "ogg"
    if head[4:8] == b"ftyp" and head[8:12] in M4A_BRANDS:
        return "m4a"
    if head[:3] == b"ID3":
        return "mp3"
    # A bare MPEG audio frame: sync bits, a valid version, layer III, valid rates.
    if (len(head) >= 3 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0
            and head[1] & 0x18 != 0x08 and head[1] & 0x06 == 0x02
            and head[2] >> 4 not in (0, 15) and head[2] & 0x0C != 0x0C):
        return "mp3"
    return None


def check_declarations(authority_ref: str, not_legal_call: str) -> str:
    authority = authority_ref.strip()
    if not authority or len(authority) > MAX_AUTHORITY:
        raise ApiError(422, NO_AUTHORITY)
    if not_legal_call != "true":
        raise ApiError(422, NO_DECLARATION)
    return authority


def parse_key(value: str | None) -> UUID:
    try:
        return UUID(value or "")
    except ValueError:
        raise ApiError(422, NO_KEY) from None


def request_hash(sha256: str, authority: str, recorded_at: str | None, officer_id: str) -> str:
    """What a key stands for. A retry must send the same again."""
    payload = json.dumps([sha256, authority, recorded_at, officer_id])
    return hashlib.sha256(payload.encode()).hexdigest()


def parse_recorded_at(value: str | None, now: datetime) -> datetime:
    if not value:
        return now
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        raise ApiError(422, "recordedAt must be an ISO 8601 date and time.") from None
    if when.tzinfo is None:
        raise ApiError(422, "recordedAt must include a time zone.")
    if when > now:
        raise ApiError(422, "recordedAt cannot be in the future.")
    return when.astimezone(UTC)


class UploadService:
    def __init__(self, store: LocalAudioStore, calls: ApiCalls, queue: JobQueue,
                 max_bytes: int) -> None:
        self.store, self.calls, self.queue, self.max_bytes = store, calls, queue, max_bytes

    async def accept(self, officer: Officer, file: BinaryIO, authority_ref: str,
                     not_legal_call: str, recorded_at: str | None, upload_key: UUID,
                     confirm_separate: bool, file_name: str | None = None) -> CallRecord:
        authority = check_declarations(authority_ref, not_legal_call)
        started_at = parse_recorded_at(recorded_at, datetime.now(UTC))
        try:
            problem = await self.calls.authority_problem(officer.prison_id, authority)
        except Exception:
            log.exception("the authority could not be checked")
            raise ApiError(503, SAVE_FAILED) from None
        if problem:
            raise ApiError(422, "This authority does not permit monitoring now.", code=problem)
        head = file.read(16)
        file.seek(0)
        if sniff(head) is None:
            raise ApiError(415, NOT_AUDIO)

        call_id = uuid4()
        key, sha256 = await self.store.save_original(call_id, file, self.max_bytes)
        record = CallRecord(
            id=call_id, prison_id=officer.prison_id, authority_ref=authority,
            started_at=started_at, audio_key=key, audio_sha256=sha256, upload_key=upload_key,
            request_hash=request_hash(sha256, authority, recorded_at, officer.id))
        try:
            used = await self.calls.create(record, officer.id, confirm_separate)
        except SameAudio as e:
            self.store.delete(key)
            raise ApiError(409, SAME_AUDIO, existingCallId=str(e.call_id)) from None
        except Exception:
            log.exception("upload %s could not be recorded", call_id)
            await self._discard_if_unrecorded(officer.prison_id, call_id, key)
            raise ApiError(503, SAVE_FAILED) from None
        if used is None:
            await asyncio.to_thread(file_names.save, self.store, call_id, file_name)
            await self.enqueue(record, officer)
            return record
        return await self._again(officer, used, record)

    async def _again(self, officer: Officer, existing: CallRecord,
                     sent: CallRecord) -> CallRecord:
        """A retry with a used key. `sent` is this attempt, holding a fresh copy."""
        assert sent.audio_key
        try:
            if existing.request_hash != sent.request_hash:
                raise ApiError(409, KEY_REUSED)
            await self._repair(officer, existing, sent.audio_key)
            if existing.status == "failed" and await self.calls.retry(existing, officer.id):
                existing = existing.model_copy(update={
                    "status": "queued", "failure_reason": None, "failed_at": None})
            else:
                await self.calls.note(officer.prison_id, existing.id, officer.id,
                                      "upload_duplicate")
        except ApiError:
            raise
        except Exception:
            log.exception("repeat upload could not be handled")
            raise ApiError(503, SAVE_FAILED) from None
        finally:
            self.store.delete(sent.audio_key)  # nothing to do if the repair used it
        if existing.status == "queued":  # also repairs a call that lost its job
            await self.enqueue(existing, officer)
        return existing

    async def _repair(self, officer: Officer, existing: CallRecord, new_key: str) -> None:
        """Keep the new copy if the stored original is missing or damaged.

        The request hash matched, so the new bytes are the ones first uploaded.
        """
        if existing.audio_key is None or existing.audio_sha256 is None:
            return
        if await asyncio.to_thread(self.store.intact, existing.audio_key, existing.audio_sha256):
            return
        # Audited first, so a file is never changed without a record of it.
        await self.calls.note(officer.prison_id, existing.id, officer.id, "original_restore")
        self.store.replace(new_key, existing.audio_key)

    async def enqueue(self, record: CallRecord, officer: Officer) -> None:
        try:
            await self.queue.put(str(record.id))
        except Exception:
            log.exception("call %s could not be queued", record.id)
            try:
                await self.calls.mark_queue_failed(officer.prison_id, record.id, officer.id)
            except Exception:  # stays queued; the worker re-queues it at start
                log.exception("call %s could not be marked failed", record.id)
            raise ApiError(503, SAVE_FAILED) from None

    async def _discard_if_unrecorded(self, prison_id: str, call_id: UUID, key: str) -> None:
        """A spare file can be removed later. A lost original cannot be recovered."""
        try:
            if await self.calls.get(prison_id, call_id) is None:
                self.store.delete(key)
        except Exception:
            log.warning("kept the file for call %s: its record could not be checked", call_id)
