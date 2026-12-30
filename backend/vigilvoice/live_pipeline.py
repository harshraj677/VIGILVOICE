"""One side of a live call: frames in, transcript events out.

Nothing here knows about LiveKit, Google or the database, and no audio is
written anywhere. The numbers are PROPOSED and untried on real speech.

A failure is never taken for silence. Audio that could not be transcribed is
reported as a gap, and audio sent to a provider session that failed before it
answered is sent again to the next one, within a limit.
"""

import asyncio
import logging
import math
import struct
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass
from time import monotonic
from typing import Literal, Protocol

from .transcribe import ServiceUnavailable

log = logging.getLogger("vigilvoice.live")

RATE = 16_000
BYTES_PER_MS = 32  # 16 kHz, 16 bit, mono
MAX_FRAME_BYTES = 1000 * BYTES_PER_MS
PIECE_MS = 100  # audio is sent, and listened to for sound, in pieces of this length
SLACK_MS = 500  # arrival jitter; a longer silence from the track is a gap
BUFFER_MS = 60_000
MAX_ATTEMPTS = 3  # for one chunk
LOST_IN_A_ROW = 3  # then wait before trying again, twice as long each time
MAX_PAUSE_S = 300.0
FINISH_S = 18.0  # for all attempts at the last lines. The worker allows 30 s, closing included
LOUD_RMS = 100  # about -50 dBFS. A heuristic: it never decides that nobody spoke
Health = Literal["ok", "degraded", "down"]
Timing = Literal["provider", "estimated"]


@dataclass(frozen=True)
class AudioChunk:
    start_ms: int
    pcm: bytes

    @property
    def end_ms(self) -> int:
        return self.start_ms + len(self.pcm) // BYTES_PER_MS

    def pieces(self) -> "Iterator[AudioChunk]":
        size = PIECE_MS * BYTES_PER_MS
        for i in range(0, len(self.pcm), size):
            yield AudioChunk(self.start_ms + i // BYTES_PER_MS, self.pcm[i:i + size])


def loud(pcm: bytes) -> bool:
    count = len(pcm) // 2
    if not count:
        return False
    samples = struct.unpack(f"<{count}h", pcm[:count * 2])
    return math.sqrt(sum(s * s for s in samples) / count) > LOUD_RMS


@dataclass(frozen=True)
class LiveResult:
    text: str
    final: bool  # False: may still change; never stored or analysed
    start_ms: int
    end_ms: int
    language: str | None = None
    timing: Timing = "provider"
    stream_id: int | None = None  # the provider session, and the line's number in it
    seq: int | None = None
    # Of a final line: sound before this is answered for. None: up to end_ms. Earlier
    # than end_ms when the line may not have covered all the sound in its span.
    answered_ms: int | None = None
    # Who heard it, if not the transcriber itself: see providers.FallbackLive.
    provider: str | None = None
    model_name: str | None = None


@dataclass(frozen=True)
class StreamGap:
    """Audio a provider session took but will never answer for."""
    start_ms: int
    end_ms: int
    reason: str


@dataclass(frozen=True)
class Answered:
    """The provider has nothing more to say about sound before this."""
    until_ms: int


Output = LiveResult | StreamGap | Answered


class TranscriptionStopped(Exception):
    """This side cannot be transcribed for the rest of the call."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class RateLimited(Exception):
    pass


class LiveStream(Protocol):
    """One provider session for one side. `expired`: open a new one next time.
    `cut_off`: finish() came back, but the last lines may be missing."""

    expired: bool
    cut_off: bool

    async def send(self, chunk: AudioChunk) -> list[Output]: ...
    async def finish(self) -> list[Output]: ...
    async def close(self) -> None: ...


class LiveTranscriber(Protocol):
    provider: str
    model_name: str
    ready: bool

    async def open(self, call_id: str, side: str, start_ms: int) -> LiveStream: ...


class PendingLiveTranscriber:
    provider = "none"
    model_name = "not-connected"
    ready = False

    def __init__(self, why: str = "switched_off") -> None:
        self.why = why  # switched_off or no_key: shown to the officer

    async def open(self, call_id: str, side: str, start_ms: int) -> LiveStream:
        raise ServiceUnavailable("live transcription is not connected")


class Sink(Protocol):
    async def partial(self, side: str, result: LiveResult) -> None: ...
    async def final(self, side: str, result: LiveResult) -> None: ...
    async def gap(self, side: str, start_ms: int, end_ms: int, reason: str) -> None: ...
    async def health(self, side: str, state: Health) -> None: ...


class SidePipeline:
    """push() never waits, so a slow provider cannot hold up the audio."""

    def __init__(self, call_id: str, side: str, transcriber: LiveTranscriber, sink: Sink,
                 chunk_ms: int = 1000, retry_s: float = 0.5, timeout_s: float = 10,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 replay_ms: int = 15_000, cooldown_s: float = 15, rate_limit_s: float = 30,
                 max_streams: int = 50, clock: Callable[[], float] = monotonic,
                 finish_s: float = FINISH_S) -> None:
        self.call_id, self.side, self.transcriber, self.sink = call_id, side, transcriber, sink
        self.chunk_bytes, self.retry_s, self.timeout_s = chunk_ms * BYTES_PER_MS, retry_s, timeout_s
        self.sleep, self.clock = sleep, clock
        self.replay_ms, self.cooldown_s, self.rate_limit_s = replay_ms, cooldown_s, rate_limit_s
        self.max_streams, self.finish_s = max_streams, finish_s
        self.clock_ms: int | None = None  # where the next sample belongs
        self.invalid_frames = 0
        self.frames = self.audio_ms = self.lost_ms = 0  # taken in, and reported as a gap
        self.streams_opened = 0
        self._buffer = bytearray()
        self._buffer_start = 0
        self._queue: asyncio.Queue[AudioChunk | tuple[int, int, str] | None] = asyncio.Queue()
        self._queued_ms = 0
        self._stream: LiveStream | None = None
        self._lost_in_a_row = 0
        self._paused: tuple[float, str] | None = None  # until, why
        self._pauses = 0  # in a row, without a success between
        self._stopped: str | None = None if transcriber.ready else "transcription_not_connected"
        # Each sound sent and not yet answered for, and the audio a new session must hear
        # again for it. That audio is kept for replay_ms only; the sounds until answered.
        self._owed: list[tuple[int, int]] = []
        self._unanswered: list[AudioChunk] = []
        self._gap: tuple[int, int, str] | None = None
        self._closed: list[tuple[int, int, str]] = []
        self._health: Health | None = None

    def provider_state(self) -> tuple[str, str | None]:
        """How the provider stands for this side, and why. `open` says that a session is
        there. It does not say that words come back: only the words themselves show that."""
        if self._stopped:
            if not self.transcriber.ready:
                return "off", getattr(self.transcriber, "why", None)
            return "stopped", self._stopped
        if self._paused and self.clock() < self._paused[0]:
            return "retrying", self._paused[1]
        if self._health == "degraded":
            return "retrying", None
        return ("open" if self._stream is not None else "idle"), None

    @property
    def waiting_ms(self) -> int:
        """Sound taken in and not yet sent."""
        return self._queued_ms

    # Audio side

    def push(self, pcm: bytes, at_ms: int) -> int | None:
        """Add one frame that arrived `at_ms` after capture started. Returns where it
        begins on the clock the transcript uses, or None if it is not a valid frame."""
        if not pcm or len(pcm) % 2 or len(pcm) > MAX_FRAME_BYTES:
            self.invalid_frames += 1
            return None
        arrived_start = max(at_ms - len(pcm) // BYTES_PER_MS, 0)
        if self.clock_ms is None:
            self.clock_ms = self._buffer_start = arrived_start
        elif arrived_start - self.clock_ms > SLACK_MS:  # nothing came for a while
            self._cut()
            self._queue.put_nowait((self.clock_ms, arrived_start, "audio_missing"))
            self.clock_ms = self._buffer_start = arrived_start
        self.frames += 1
        self.audio_ms += len(pcm) // BYTES_PER_MS
        start = self.clock_ms
        self.clock_ms += len(pcm) // BYTES_PER_MS
        self._buffer += pcm
        if len(self._buffer) >= self.chunk_bytes:
            self._cut()
        return start

    def _cut(self) -> None:
        if not self._buffer:
            return
        chunk = AudioChunk(self._buffer_start, bytes(self._buffer))
        self._buffer.clear()
        self._buffer_start = chunk.end_ms
        if self._stopped:
            self._queue.put_nowait((chunk.start_ms, chunk.end_ms, self._stopped))
        elif self._queued_ms >= BUFFER_MS:  # over a minute behind
            self._queue.put_nowait((chunk.start_ms, chunk.end_ms, "buffer_full"))
        else:
            self._queued_ms += chunk.end_ms - chunk.start_ms
            self._queue.put_nowait(chunk)

    def finish(self) -> None:
        self._cut()
        self._queue.put_nowait(None)

    # Transcription side

    async def run(self) -> None:
        if self._stopped:
            await self._report("down")
        item: AudioChunk | tuple[int, int, str] | None = None
        try:
            while (item := await self._queue.get()) is not None:
                if isinstance(item, AudioChunk):
                    self._queued_ms -= item.end_ms - item.start_ms
                    await self._send(item)
                else:
                    self._lost(*item)
                    if self._queue.empty() and not self._stopped:
                        await self._flush_gap()
                item = None
            await self._end()
        except BaseException:  # out of time, or broken: what was not sent is a gap as well
            self._give_up("not_transcribed")
            while True:
                if isinstance(item, AudioChunk):
                    self._lost(item.start_ms, item.end_ms, "not_transcribed")
                elif item is not None:
                    self._lost(*item)
                if self._queue.empty():
                    raise
                item = self._queue.get_nowait()
        finally:
            self._give_up("not_transcribed")
            await self._flush_gap()

    async def _end(self) -> None:
        """Get the last lines. If the session fails first, a new one hears the sound it
        still owes, within a limit. What is owed after that is a gap: see run()."""
        try:
            async with asyncio.timeout(self.finish_s):
                for attempt in range(1, MAX_ATTEMPTS + 1):
                    if self._stream is None and (
                            not self._owed or self._stopped
                            or (self._paused and self.clock() < self._paused[0])):
                        return
                    try:
                        if await self._finish_stream():
                            await self._report("ok")
                            return
                        why = "cut off"
                    except (TranscriptionStopped, ServiceUnavailable, RateLimited) as e:
                        log.warning("call %s %s: no last lines: %s",
                                    self.call_id, self.side, type(e).__name__)
                        await self._report("degraded")
                        return
                    except Exception as e:  # the type only: a message may quote speech
                        why = type(e).__name__
                    log.warning("call %s %s: attempt %d at the last lines failed: %s",
                                self.call_id, self.side, attempt, why)
                    await self._close()
                    await self._report("degraded")
                    if attempt < MAX_ATTEMPTS:
                        await self.sleep(self.retry_s * 2 ** (attempt - 1))
        except TimeoutError:
            log.warning("call %s %s: no time left for the last lines", self.call_id, self.side)
            await self._report("degraded")
        finally:
            await self._close()

    async def _finish_stream(self) -> bool:
        """False: the last lines may be missing."""
        results: list[Output] = []
        if self._stream is None:
            results += await self._open(self.clock_ms or 0)
        assert self._stream is not None
        results += await asyncio.wait_for(self._stream.finish(), self.timeout_s)
        complete = not self._stream.cut_off
        await self._deliver(results)
        return complete or not self._owed

    async def _send(self, chunk: AudioChunk) -> None:
        if self._stopped:
            self._lost(chunk.start_ms, chunk.end_ms, self._stopped)
            return
        if self._paused:
            until, why = self._paused
            if self.clock() < until:
                self._lost(chunk.start_ms, chunk.end_ms, why)
                return
            self._paused = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                results = await self._through_stream(chunk)
            except TranscriptionStopped as e:
                await self._stop(e.reason, chunk)
                return
            except ServiceUnavailable:
                await self._stop("transcription_unavailable", chunk)
                return
            except RateLimited:
                log.warning("call %s %s: rate limited", self.call_id, self.side)
                await self._close()
                await self._report("degraded")
                self._paused = (self.clock() + self.rate_limit_s, "rate_limited")
                self._lost(chunk.start_ms, chunk.end_ms, "rate_limited")
                return
            except Exception as e:  # the type only: a message may quote speech
                log.warning("call %s %s: attempt %d failed: %s",
                            self.call_id, self.side, attempt, type(e).__name__)
                await self._close()
                await self._report("degraded")
                if attempt < MAX_ATTEMPTS:
                    await self.sleep(self.retry_s * 2 ** (attempt - 1))
            else:
                self._lost_in_a_row = self._pauses = 0
                self._remember(chunk)
                await self._deliver(results)
                if self._stopped:  # a refusal reported inside the results
                    return
                if not any(isinstance(r, StreamGap) for r in results):
                    await self._flush_gap()  # else it may go on: one marker, not many
                await self._report("ok")
                if self._stream is not None and self._stream.expired:
                    await self._close()  # the next chunk opens a new session
                return
        self._lost_in_a_row += 1
        self._lost(chunk.start_ms, chunk.end_ms, "transcription_failed")
        if self._lost_in_a_row >= LOST_IN_A_ROW:
            wait = min(self.cooldown_s * 2 ** self._pauses, MAX_PAUSE_S)
            self._paused = (self.clock() + wait, "transcription_failed")
            self._lost_in_a_row, self._pauses = 0, self._pauses + 1

    async def _through_stream(self, chunk: AudioChunk) -> list[Output]:
        results: list[Output] = []
        if self._stream is None:
            results += await self._open(chunk.start_ms)
        assert self._stream is not None
        results += await asyncio.wait_for(self._stream.send(chunk), self.timeout_s)
        return results

    async def _open(self, at_ms: int) -> list[Output]:
        """A new session, which first hears what the failed one never answered for."""
        if self.streams_opened >= self.max_streams:
            raise TranscriptionStopped("too_many_sessions")
        self.streams_opened += 1
        results: list[Output] = []
        replay = self._replay(at_ms)
        first = replay[0].start_ms if replay else at_ms
        self._stream = await asyncio.wait_for(
            self.transcriber.open(self.call_id, self.side, first), self.timeout_s)
        for old in replay:
            results += await asyncio.wait_for(self._stream.send(old), self.timeout_s)
        return results

    def _remember(self, chunk: AudioChunk) -> None:
        for piece in chunk.pieces():
            if loud(piece.pcm):
                start = piece.start_ms
                if self._owed and start - self._owed[-1][1] <= SLACK_MS:
                    start = self._owed.pop()[0]
                self._owed.append((start, piece.end_ms))
        if self._owed:
            self._unanswered.append(chunk)
        while self._unanswered and chunk.end_ms - self._unanswered[0].start_ms > self.replay_ms:
            self._unanswered.pop(0)

    def _answered(self, until_ms: int) -> None:
        self._owed = [(max(start, until_ms), end) for start, end in self._owed if end > until_ms]
        first = self._owed[0][0] if self._owed else math.inf
        self._unanswered = [c for c in self._unanswered if c.end_ms > first]

    def _replay(self, at_ms: int) -> list[AudioChunk]:
        """What a new session must hear first. It stays unanswered: that session may fail
        too. Sound too old to be sent again is a gap."""
        self._unanswered = [c for c in self._unanswered
                            if at_ms - c.start_ms <= self.replay_ms]
        first = self._unanswered[0].start_ms if self._unanswered else at_ms
        for start, end in self._owed:
            self._lost(start, min(end, first), "stream_lost")
        self._answered(first)
        return list(self._unanswered)

    def _give_up(self, reason: str) -> None:
        """Sound that was sent and will never be answered for. Not the quiet between."""
        for start, end in self._owed:
            self._lost(start, end, reason)
        self._owed, self._unanswered = [], []

    async def _stop(self, reason: str, chunk: AudioChunk | None) -> None:
        self._stopped = reason
        self._give_up(reason)
        if chunk:
            self._lost(chunk.start_ms, chunk.end_ms, reason)
        await self._close()
        await self._report("down")

    async def _deliver(self, results: list[Output]) -> None:
        for r in results:
            if isinstance(r, StreamGap):
                self._lost(r.start_ms, r.end_ms, r.reason)
                continue
            if isinstance(r, Answered):
                self._answered(r.until_ms)
                continue
            if not r.text.strip() or "\x00" in r.text or not 0 <= r.start_ms <= r.end_ms:
                continue
            await (self.sink.final if r.final else self.sink.partial)(self.side, r)
            if r.final:  # only once it is stored: if that is cut short, the sound is a gap
                self._answered(r.end_ms if r.answered_ms is None else r.answered_ms)

    def _lost(self, start_ms: int, end_ms: int, reason: str) -> None:
        """Join neighbouring losses, so an outage is one marker and not thousands."""
        if end_ms <= start_ms:
            return
        if reason != "audio_missing":  # there was no sound to lose
            self.lost_ms += end_ms - start_ms
        if self._gap and self._gap[2] == reason and start_ms - self._gap[1] <= SLACK_MS:
            self._gap = (self._gap[0], max(end_ms, self._gap[1]), reason)
            return
        if self._gap:
            self._closed.append(self._gap)
        self._gap = (start_ms, end_ms, reason)

    async def _flush_gap(self) -> None:
        if self._gap:
            self._closed.append(self._gap)
            self._gap = None
        while self._closed:
            await self.sink.gap(self.side, *self._closed.pop(0))

    async def _report(self, state: Health) -> None:
        if state != self._health:
            self._health = state
            await self.sink.health(self.side, state)

    async def _close(self) -> None:
        if self._stream is not None:
            stream, self._stream = self._stream, None
            try:
                await asyncio.wait_for(stream.close(), self.timeout_s)
            except Exception:
                log.warning("call %s %s: stream did not close", self.call_id, self.side)
