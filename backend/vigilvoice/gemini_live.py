"""Live speech-to-text with Google's Gemini Live API (gemini-transcribe-live-1).

One provider session per side of a call, replaced before Google's 10 minute
limit. Audio is streamed as 16 kHz mono 16-bit PCM in 100 ms pieces.

Google documents no time on a live transcript. If a final line comes with
offsets they are used; otherwise its span is estimated from the audio we sent
and the line is stored with timing 'estimated'. See docs/LIVE_TRANSCRIPTION.md.

Nothing here decides that a call may be transcribed: the database does, when the
session is recorded and each time more audio is reserved.
"""

import asyncio
import logging
import re
from contextlib import AbstractAsyncContextManager
from time import monotonic
from typing import Any, Protocol
from uuid import UUID

from google import genai
from google.genai import errors, types
from websockets.exceptions import InvalidStatus

from .config import Settings
from .live import StreamRefused
from .live_pipeline import (BYTES_PER_MS, AudioChunk, LiveResult, LiveStream, Output,
                            RateLimited, Timing, TranscriptionStopped, loud)

log = logging.getLogger(__name__)
PROVIDER = "google"
PIECE_MS = 100  # Google recommends 100 ms of audio per message
MIME = "audio/pcm;rate=16000"
FINISH_WAIT_S = 5.0  # for the last line after the end of the audio
QUIET_AFTER_S = 1.0  # no message for this long after the end: nothing more is coming
DURATION = re.compile(r"^(\d+(?:\.\d+)?)s$")


class StreamStalled(Exception):
    """The session took audio with sound in it and has said nothing for too long."""


class StreamRecords(Protocol):
    async def open_stream(self, call_id: UUID, channel: str, provider: str, model: str,
                          first_ms: int, budget_ms: int) -> int: ...
    async def extend_stream(self, stream_id: int, audio_ms: int, budget_ms: int) -> int: ...
    async def stream_started(self, stream_id: int, provider_session_id: str | None) -> None: ...
    async def close_stream(self, stream_id: int, audio_ms: int, error_code: str | None,
                           input_tokens: int | None, output_tokens: int | None) -> None: ...


def gemini_configured(cfg: Settings) -> bool:
    return cfg.gemini_live_enabled and bool(cfg.gemini_api_key.get_secret_value())


def classify(error: BaseException) -> tuple[str, str]:
    """(kind, code). kind: auth, rate, refused or transient. Never the message text:
    it is only matched here, not stored or logged."""
    status: int | None = None
    text = ""
    if isinstance(error, errors.APIError):
        status = error.code if isinstance(error.code, int) else None
        text = f"{error.status or ''} {error.message or ''} {error.details or ''}"
    elif isinstance(error, InvalidStatus):
        status = error.response.status_code
    words = text.upper()
    if status == 429 or "RESOURCE_EXHAUSTED" in words or "QUOTA" in words \
            or "RATE LIMIT" in words:
        return "rate", f"rate_limited:{status}"
    if status in (401, 403) or "API KEY" in words or "API_KEY" in words \
            or "PERMISSION_DENIED" in words or "UNAUTHENTICATED" in words:
        return "auth", f"auth:{status}"
    # A bad request, an unknown model or a policy close: retrying will not help.
    if status in (400, 404, 1003, 1007, 1008) or "INVALID_ARGUMENT" in words:
        return "refused", f"refused:{status}"
    return "transient", f"transient:{status if status is not None else type(error).__name__}"


def seconds(value: str | None) -> float | None:
    """A protobuf Duration as JSON, such as '1.500s'."""
    match = DURATION.match(value or "")
    return float(match.group(1)) if match else None


class GeminiLiveTranscriber:
    provider = PROVIDER
    ready = True

    def __init__(self, cfg: Settings, records: StreamRecords,
                 client: genai.Client | None = None) -> None:
        self.cfg, self.records = cfg, records
        self.model_name = cfg.gemini_live_model
        self.client = client or genai.Client(
            api_key=cfg.gemini_api_key.get_secret_value(),
            http_options=types.HttpOptions(api_version="v1beta"))
        codes = [c.strip() for c in cfg.live_language_codes.split(",") if c.strip()]
        self.config = types.LiveConnectConfig(
            response_modalities=[types.Modality.TEXT],
            input_audio_transcription=types.AudioTranscriptionConfig(
                language_codes=codes, mode=types.AudioTranscriptionConfigMode.VERBATIM))
        # Shared by every call this worker carries, so one fault is not paid for per call.
        self.blocked_until = 0.0
        self.blocked_kind = ""
        self.connects = 0
        # Until a session has worked, sessions open one at a time, so that a bad key
        # or a limit costs one request and not one for every side of every call.
        self._trusted = False
        self._probe = asyncio.Lock()

    def block(self, kind: str, seconds_: float) -> None:
        self.blocked_until, self.blocked_kind = monotonic() + seconds_, kind
        self._trusted = False

    def check_blocked(self) -> None:
        if monotonic() < self.blocked_until:
            if self.blocked_kind == "rate":
                raise RateLimited
            raise TranscriptionStopped("transcription_unavailable")

    def raise_for(self, error: BaseException) -> None:
        """Turn a provider error into what the pipeline understands."""
        kind, code = classify(error)
        log.error("live transcription failed: %s", code)
        if kind == "rate":
            self.block("rate", self.cfg.live_rate_limit_s)
            raise RateLimited from None
        if kind in ("auth", "refused"):
            self.block(kind, self.cfg.live_auth_block_s)
            raise TranscriptionStopped("transcription_unavailable") from None
        raise error

    async def open(self, call_id: str, side: str, start_ms: int) -> LiveStream:
        if self._trusted:
            return await self._open(call_id, side, start_ms)
        async with self._probe:
            stream = await self._open(call_id, side, start_ms)
            self._trusted = True
            return stream

    async def _open(self, call_id: str, side: str, start_ms: int) -> LiveStream:
        self.check_blocked()  # also after waiting: another side may have found a fault
        budget_ms = int(self.cfg.live_daily_audio_minutes * 60_000)
        try:
            stream_id = await self.records.open_stream(
                UUID(call_id), side, PROVIDER, self.model_name, start_ms, budget_ms)
        except StreamRefused as e:
            raise TranscriptionStopped(e.reason) from None
        stream = GeminiLiveStream(self, stream_id, budget_ms)
        try:
            await stream.connect()
        except BaseException as e:
            await stream.close(classify(e)[1])
            if isinstance(e, Exception):
                self.raise_for(e)
            raise
        return stream


class GeminiLiveStream:
    """One provider session. Its times are milliseconds from the start of capture."""

    def __init__(self, owner: GeminiLiveTranscriber, stream_id: int, budget_ms: int) -> None:
        self.owner, self.stream_id, self.budget_ms = owner, stream_id, budget_ms
        self.cfg = owner.cfg
        self.expired = False
        self.opened = monotonic()
        self._context: AbstractAsyncContextManager[Any] | None = None
        self._session: Any = None
        self._receiver: asyncio.Task[None] | None = None
        self._results: list[Output] = []
        self._error: BaseException | None = None
        self._closed = False
        self.audio_ms = 0  # sent, and paid for
        self.reserved_ms = 0
        self.sent_until = -1  # call time of the end of the last audio sent
        self._runs: list[tuple[int, int, int]] = []  # (session ms, call ms, length)
        self.finals = 0
        self._utterance: int | None = None  # call time of the first sound since the last line
        self._last_sound = 0  # call time of the end of the last sound sent
        self._sound_pending: float | None = None  # when unanswered sound was first sent
        self._last_message = monotonic()
        self._ended = asyncio.Event()  # set by a message after the end of the audio
        self._finished = False  # the audio was ended properly
        self.input_tokens: int | None = None
        self.output_tokens: int | None = None

    async def connect(self) -> None:
        owner = self.owner
        owner.connects += 1
        self._context = owner.client.aio.live.connect(model=owner.model_name,
                                                      config=owner.config)
        self._session = await self._context.__aenter__()
        await owner.records.stream_started(self.stream_id, self._session.session_id)
        self._receiver = asyncio.create_task(self._receive())

    async def _receive(self) -> None:
        try:
            while True:  # the SDK's receive() stops at the end of each turn
                async for message in self._session.receive():
                    self._last_message = monotonic()
                    self._read(message)
        except BaseException as e:  # kept for the next send; never logged with its text
            self._error = e
            if isinstance(e, asyncio.CancelledError):
                raise

    def _read(self, message: types.LiveServerMessage) -> None:
        if message.usage_metadata:
            self.input_tokens = message.usage_metadata.prompt_token_count
            self.output_tokens = message.usage_metadata.response_token_count
        if message.go_away:
            self.expired = True  # Google is about to end this session
        content = message.server_content
        if content is None:
            return
        if content.interim_input_transcription and content.interim_input_transcription.text:
            start = self._utterance if self._utterance is not None else max(self.sent_until, 0)
            self._results.append(LiveResult(
                content.interim_input_transcription.text, False, start,
                max(self.sent_until, start), timing="estimated", stream_id=self.stream_id))
        final = content.input_transcription
        if final and final.text and final.text.strip():
            self._results.append(self._line(final))
        if content.turn_complete or content.generation_complete:
            self._ended.set()

    def _line(self, final: types.Transcription) -> LiveResult:
        start = self._to_call(seconds(final.start_offset))
        end = self._to_call(seconds(final.end_offset))
        timing: Timing
        if start is not None and end is not None and start <= end:
            timing = "provider"
        else:  # documented: no offsets. From the sound we sent since the last line.
            start = self._utterance if self._utterance is not None else self._last_sound
            end = max(self._last_sound, start)
            timing = "estimated"
        self._utterance, self._sound_pending = None, None
        self._ended.set()
        line = LiveResult(final.text or "", True, start, end, final.language_code,
                          timing, self.stream_id, self.finals)
        self.finals += 1
        return line

    def _to_call(self, offset_s: float | None) -> int | None:
        """A time in this session's audio, as a time in the call."""
        if offset_s is None:
            return None
        at = int(offset_s * 1000)
        for session_ms, call_ms, length in self._runs:
            if session_ms <= at <= session_ms + length:
                return call_ms + at - session_ms
        return None

    def _take(self) -> list[Output]:
        results, self._results = self._results, []
        return results

    def _check(self) -> None:
        if self._error is not None:
            error = self._error
            if isinstance(error, Exception):
                self.owner.raise_for(error)
            raise error
        if self._sound_pending is not None \
                and monotonic() - max(self._sound_pending, self._last_message) > \
                self.cfg.live_stall_s:
            self._error = StreamStalled()  # recorded when the session is closed
            raise self._error

    async def send(self, chunk: AudioChunk) -> list[Output]:
        self._check()
        if chunk.start_ms < self.sent_until:  # already sent to this session
            return self._take()
        length = chunk.end_ms - chunk.start_ms
        if self.audio_ms + length > self.reserved_ms:
            try:
                self.reserved_ms = await self.owner.records.extend_stream(
                    self.stream_id, self.audio_ms, self.budget_ms)
            except StreamRefused as e:
                await self.close(None)
                raise TranscriptionStopped(e.reason) from None
            if self.audio_ms + length > self.reserved_ms:
                raise TranscriptionStopped("budget_exhausted")
        session_at = sum(run[2] for run in self._runs)
        if self._runs and self._runs[-1][1] + self._runs[-1][2] == chunk.start_ms:
            s0, c0, n = self._runs[-1]
            self._runs[-1] = (s0, c0, n + length)
        else:
            self._runs.append((session_at, chunk.start_ms, length))
        piece = PIECE_MS * BYTES_PER_MS
        for i in range(0, len(chunk.pcm), piece):
            await self._session.send_realtime_input(
                audio=types.Blob(data=chunk.pcm[i:i + piece], mime_type=MIME))
        self.audio_ms += length
        self.sent_until = chunk.end_ms
        if loud(chunk.pcm):
            if self._utterance is None:
                self._utterance = chunk.start_ms
            self._last_sound = chunk.end_ms
            if self._sound_pending is None:
                self._sound_pending = monotonic()
        results = self._take()
        if not self.expired and monotonic() - self.opened > self.cfg.live_session_max_s:
            self.expired = True  # before Google's limit; the pipeline opens the next
        if self.expired:
            results += await self.finish()
        return results

    async def finish(self) -> list[Output]:
        """End the audio and wait briefly for the last line."""
        self._check()
        self._ended.clear()
        await self._session.send_realtime_input(audio_stream_end=True)
        deadline = monotonic() + FINISH_WAIT_S
        while monotonic() < deadline and self._error is None:
            if self._sound_pending is None:  # everything with sound has been answered
                break
            if self._ended.is_set() and monotonic() - self._last_message > QUIET_AFTER_S:
                break
            await asyncio.sleep(0.05)
        self._finished = True
        return self._take()

    async def close(self, error_code: str | None = None) -> None:
        if self._closed:
            return
        self._closed = True
        if error_code is None and self._error is not None \
                and not isinstance(self._error, asyncio.CancelledError):
            error_code = classify(self._error)[1]
        if error_code is None and not self._finished and self._session is not None:
            error_code = "abandoned"  # closed in the middle, after a failure elsewhere
        if self._receiver is not None:
            self._receiver.cancel()
            await asyncio.gather(self._receiver, return_exceptions=True)
        if self._context is not None:
            try:
                await self._context.__aexit__(None, None, None)
            except Exception:
                log.warning("stream %s did not close cleanly", self.stream_id)
        await self.owner.records.close_stream(
            self.stream_id, self.audio_ms, error_code, self.input_tokens, self.output_tokens)

