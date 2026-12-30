"""Live speech-to-text with Sarvam's Realtime API (Saaras v4).

One WebSocket per side of a call, so the sides are told apart as with Gemini. Audio goes out
as raw 16 kHz mono 16-bit PCM in 100 ms frames. Sarvam gives the times of the words it heard,
counted from the start of the session; they are turned into times in the call here.

As with Gemini, nothing here decides that a call may be transcribed: the database does, when
the session is recorded and each time more audio is reserved.
"""

import asyncio
import json
import logging
from time import monotonic
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from .config import Settings
from .gemini_live import StreamRecords, StreamStalled
from .live import StreamRefused
from .live_pipeline import (Answered, AudioChunk, LiveResult, LiveStream, Output, RateLimited,
                            Timing, TranscriptionStopped)
from .sarvam import KEY_HEADER, PROVIDER, has_key, kind_of, ms, one_language, timed
from .transcribe import InvalidResponse

log = logging.getLogger(__name__)
REALTIME = "wss://api.sarvam.ai/speech-to-text-realtime/ws"
PING_S = 10.0  # Sarvam ends a session after 60 s without a message
OPEN_S = 8.0
FINISH_WAIT_S = 8.0  # below the pipeline's limit of 10


def live_configured(cfg: Settings) -> bool:
    return cfg.sarvam_live_enabled and has_key(cfg)


class SarvamError(Exception):
    """An error event. It holds the status and the fixed code, never the message."""

    def __init__(self, status: int | None, code: str) -> None:
        super().__init__(code)
        self.status, self.code = status, code


def classify(error: BaseException) -> tuple[str, str]:
    """(kind, code), as gemini_live.classify."""
    if isinstance(error, SarvamError):
        return kind_of(error.status, error.code)
    if isinstance(error, InvalidStatus):
        return kind_of(error.response.status_code)
    if isinstance(error, ConnectionClosed) and error.rcvd is not None:
        code, words = error.rcvd.code, error.rcvd.reason.lower()  # matched, never stored
        if code == 1003:  # one code for a bad key, an empty balance and a rate limit
            if "key" in words:
                return "auth", "auth:1003"
            if "credit" in words or "quota" in words:
                return "auth", "credits:1003"
            return "rate", "rate_limited:1003"
        if code == 4000:
            return "refused", "refused:4000"
        return "transient", f"transient:{code}"
    return "transient", f"transient:{type(error).__name__}"


class SarvamLiveTranscriber:
    provider = PROVIDER
    ready = True

    def __init__(self, cfg: Settings, records: StreamRecords, url: str = REALTIME) -> None:
        self.cfg, self.records = cfg, records
        self.model_name = cfg.sarvam_stt_model
        self.url = f"{url}?" + urlencode({
            "language_code": one_language(cfg.live_language_codes, "auto"),
            "model": self.model_name, "mode": cfg.sarvam_stt_mode, "sample_rate": 16000,
            "encoding": "linear16", "stream_type": cfg.sarvam_stream_type, "return_timestamps": "true",
            "timestamp_granularity": "word"})
        # Shared by every call this worker carries, so one fault is not paid for per call.
        self.blocked_until, self.blocked_kind = 0.0, ""
        self._trusted = False  # until a session has worked, they open one at a time
        self._probe = asyncio.Lock()

    def raise_for(self, error: BaseException) -> None:
        """Turn a provider error into what the pipeline understands."""
        kind, code = classify(error)
        log.error("live transcription failed: %s", code)
        if kind == "transient":
            raise error
        rate = kind == "rate"
        self.blocked_until = monotonic() + (self.cfg.live_rate_limit_s if rate
                                            else self.cfg.live_auth_block_s)
        self.blocked_kind, self._trusted = kind, False
        if rate:
            raise RateLimited from None
        raise TranscriptionStopped("transcription_unavailable") from None

    async def open(self, call_id: str, side: str, start_ms: int) -> LiveStream:
        if self._trusted:
            return await self._open(call_id, side, start_ms)
        async with self._probe:
            stream = await self._open(call_id, side, start_ms)
            self._trusted = True
            return stream

    async def _open(self, call_id: str, side: str, start_ms: int) -> LiveStream:
        if monotonic() < self.blocked_until:  # also after waiting for another side
            if self.blocked_kind == "rate":
                raise RateLimited
            raise TranscriptionStopped("transcription_unavailable")
        budget_ms = int(self.cfg.live_daily_audio_minutes * 60_000)
        try:
            stream_id = await self.records.open_stream(
                UUID(call_id), side, PROVIDER, self.model_name, start_ms, budget_ms)
        except StreamRefused as e:
            raise TranscriptionStopped(e.reason) from None
        stream = SarvamLiveStream(self, stream_id, budget_ms, start_ms)
        try:
            await stream.connect()
        except BaseException as e:
            await stream.close(classify(e)[1])
            if isinstance(e, Exception):
                self.raise_for(e)
            raise
        return stream


class SarvamLiveStream:
    """One session. Its times are milliseconds from the start of capture."""

    def __init__(self, owner: SarvamLiveTranscriber, stream_id: int, budget_ms: int,
                 start_ms: int) -> None:
        self.owner, self.cfg = owner, owner.cfg
        self.stream_id, self.budget_ms = stream_id, budget_ms
        self.expired = self.cut_off = False
        self.opened = self._last_message = monotonic()
        self._ws: ClientConnection | None = None
        self._tasks: list[asyncio.Task[None]] = []
        self._results: list[Output] = []
        self._error: BaseException | None = None
        self._ended = asyncio.Event()  # Sarvam said that it is done
        self._closed = False
        self.audio_ms = self.reserved_ms = 0  # sent, and paid for; allowed so far
        self.sent_until = -1  # call time of the end of the last audio sent
        self._runs: list[tuple[int, int, int]] = []  # (session ms, call ms, length)
        self._answered_ms = start_ms
        self._waiting: dict[int, float] = {}  # utterances that ended and have no line yet
        self.finals = 0

    async def connect(self) -> None:
        key = self.cfg.sarvam_api_key.get_secret_value()
        async with asyncio.timeout(OPEN_S):
            self._ws = await connect(self.owner.url, additional_headers={KEY_HEADER: key})
            first = self._event(await self._ws.recv())  # a bad key is told here, not before
        if first.get("event") != "session.begin":
            raise InvalidResponse("the session did not begin")
        used = first.get("config")
        if isinstance(used, dict) and (used.get("sample_rate", 16000), used.get(
                "encoding", "linear16")) != (16000, "linear16"):
            raise InvalidResponse("the session has another sound format")
        request_id = first.get("request_id")
        await self.owner.records.stream_started(
            self.stream_id, request_id if isinstance(request_id, str) else None)
        self._tasks = [asyncio.create_task(self._receive()), asyncio.create_task(self._ping())]

    @staticmethod
    def _event(raw: str | bytes) -> dict[str, Any]:
        event = json.loads(raw)
        if not isinstance(event, dict):
            raise InvalidResponse("not an event")
        if event.get("event") == "error":
            # Also one that Sarvam calls not fatal: a piece of audio it refused is lost.
            status, code = event.get("status_code"), event.get("code")
            raise SarvamError(status if isinstance(status, int) else None,
                              code if isinstance(code, str) else "")
        return event

    async def _receive(self) -> None:
        assert self._ws
        try:
            async for raw in self._ws:
                self._last_message = monotonic()
                self._read(self._event(raw))
                if self._ended.is_set():
                    return
            raise ConnectionError("closed early")
        except BaseException as e:  # kept for the next send; never logged with its text
            self._error = self._error or e
            if isinstance(e, asyncio.CancelledError):
                raise

    async def _ping(self) -> None:
        """Keeps a quiet session open, and shows that Sarvam still answers."""
        assert self._ws
        try:
            while True:
                await asyncio.sleep(min(PING_S, self.cfg.live_stall_s / 3))
                await self._ws.send(json.dumps({"event": "ping"}))
        except ConnectionClosed:
            pass  # the receiver has it

    def _read(self, event: dict[str, Any]) -> None:
        kind, index = event.get("event"), event.get("utterance_idx")
        if kind == "session.end":
            self._ended.set()
        elif kind == "vad.speech_end" and isinstance(index, int):
            self._waiting[index] = monotonic()
        elif kind == "transcript.partial" and isinstance(event.get("text"), str):
            start = self._to_call(ms(event.get("speech_start_s")))
            start = max(self._answered_ms if start is None else start, 0)
            language = event.get("language")
            self._results.append(LiveResult(
                event["text"], False, start, max(self.sent_until, start),
                language if isinstance(language, str) else None, timing="estimated",
                stream_id=self.stream_id))
        elif kind == "transcript.final":
            if isinstance(index, int):
                self._waiting.pop(index, None)
            self._line(event)

    def _line(self, event: dict[str, Any]) -> None:
        text, language = event.get("text"), event.get("language")
        if not isinstance(text, str):
            raise InvalidResponse("a line without text")
        words = [w for w in timed(event.get("words") or []) if w[3]]
        first = words[0][1] if words else ms(event.get("start_s"))
        last = words[-1][2] if words else ms(event.get("end_s"))
        start, end = self._to_call(first), self._to_call(last)
        timing: Timing = "provider"
        if start is None or end is None or end < start:
            start, end = self._answered_ms, max(self.sent_until, self._answered_ms)
            timing = "estimated"
        # Up to where the speech ended. `end_s` goes further, into what the next line covers.
        heard = self._to_call(ms(event.get("speech_end_s")))
        self._answered_ms = max(self._answered_ms, end, heard or 0)
        if not text.strip():
            self._results.append(Answered(self._answered_ms))
            return
        self._results.append(LiveResult(
            text, True, start, end, language if isinstance(language, str) else None, timing,
            self.stream_id, self.finals, self._answered_ms))
        self.finals += 1

    def _to_call(self, at: int | None) -> int | None:
        """A time in this session's audio, as a time in the call."""
        if at is None:
            return None
        for session_ms, call_ms, length in self._runs:
            if session_ms <= at <= session_ms + length:
                return call_ms + at - session_ms
        if self._runs and at > sum(run[2] for run in self._runs):
            return self.sent_until  # rounded past the end
        return None

    def _take(self) -> list[Output]:
        results, self._results = self._results, []
        return results

    def _check(self) -> None:
        if self._error is None:
            now, limit = monotonic(), self.cfg.live_stall_s
            if now - self._last_message > limit \
                    or any(now - at > limit for at in self._waiting.values()):
                self._error = StreamStalled()
        if self._error is not None:
            if isinstance(self._error, Exception):
                self.owner.raise_for(self._error)
            raise self._error

    async def send(self, chunk: AudioChunk) -> list[Output]:
        self._check()
        assert self._ws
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
        if self._runs and self._runs[-1][1] + self._runs[-1][2] == chunk.start_ms:
            session_ms, call_ms, before = self._runs[-1]
            self._runs[-1] = (session_ms, call_ms, before + length)
        else:
            self._runs.append((sum(run[2] for run in self._runs), chunk.start_ms, length))
        try:
            for piece in chunk.pieces():
                await self._ws.send(piece.pcm)
                self.sent_until = piece.end_ms
        except ConnectionClosed:
            await self._why()
            raise
        self.audio_ms += length
        results = self._take()
        if monotonic() - self.opened > self.cfg.live_session_max_s:
            self.expired = True  # the pipeline opens the next one
            results += await self.finish()
        return results

    async def _why(self) -> None:
        """The session is closed. The receiver may still be reading why; that came before."""
        await asyncio.wait([self._tasks[0]], timeout=1)
        self._check()

    async def finish(self) -> list[Output]:
        """End the audio and wait for the last lines, until Sarvam says it is done."""
        self._check()
        assert self._ws
        try:
            await self._ws.send(json.dumps({"event": "end"}))
        except ConnectionClosed:
            await self._why()
            raise
        ended = asyncio.create_task(self._ended.wait())
        await asyncio.wait([ended, self._tasks[0]], timeout=FINISH_WAIT_S,
                           return_when=asyncio.FIRST_COMPLETED)
        ended.cancel()
        if not self._ended.is_set() and self._error is not None:
            self._check()  # it broke: a new session hears what is still owed
        self.cut_off = not self._ended.is_set()
        if not self.cut_off:  # also of noise it gave no line for
            self._answered_ms = max(self._answered_ms, self.sent_until)
        self._results.append(Answered(self._answered_ms))
        return self._take()

    async def close(self, error_code: str | None = None) -> None:
        if self._closed:
            return
        self._closed = True
        if error_code is None and self._error is not None \
                and not isinstance(self._error, asyncio.CancelledError):
            error_code = classify(self._error)[1]
        if error_code is None and not self._ended.is_set():
            error_code = "abandoned"  # closed in the middle, after a failure elsewhere
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        if self._ws is not None:
            try:
                async with asyncio.timeout(3):
                    await self._ws.close()
            except Exception:
                log.warning("stream %s did not close cleanly", self.stream_id)
        await self.owner.records.close_stream(self.stream_id, self.audio_ms, error_code,
                                              None, None)
