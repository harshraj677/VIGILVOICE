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
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from time import monotonic
from typing import Literal, Protocol

from .transcribe import ServiceUnavailable

log = logging.getLogger("vigilvoice.live")

RATE = 16_000
BYTES_PER_MS = 32  # 16 kHz, 16 bit, mono
MAX_FRAME_BYTES = 1000 * BYTES_PER_MS
SLACK_MS = 500  # arrival jitter; a longer silence from the track is a gap
BUFFER_MS = 60_000
MAX_ATTEMPTS = 3  # for one chunk
LOST_IN_A_ROW = 3  # then wait before trying again, twice as long each time
MAX_PAUSE_S = 300.0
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


@dataclass(frozen=True)
class StreamGap:
    """Audio a provider session took but will never answer for."""
    start_ms: int
    end_ms: int
    reason: str


Output = LiveResult | StreamGap


class TranscriptionStopped(Exception):
    """This side cannot be transcribed for the rest of the call."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class RateLimited(Exception):
    pass


class LiveStream(Protocol):
    """One provider session for one side. `expired`: open a new one next time."""

    expired: bool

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
                 max_streams: int = 50, clock: Callable[[], float] = monotonic) -> None:
        self.call_id, self.side, self.transcriber, self.sink = call_id, side, transcriber, sink
        self.chunk_bytes, self.retry_s, self.timeout_s = chunk_ms * BYTES_PER_MS, retry_s, timeout_s
        self.sleep, self.clock = sleep, clock
        self.replay_ms, self.cooldown_s, self.rate_limit_s = replay_ms, cooldown_s, rate_limit_s
        self.max_streams = max_streams
        self.clock_ms: int | None = None  # where the next sample belongs
        self.invalid_frames = 0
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
        # Sent since the last final line, from the first sound: what a new session must hear.
        self._unconfirmed: list[AudioChunk] = []
        self._unconfirmed_from: int | None = None  # its start, if older chunks were dropped
        self._gap: tuple[int, int, str] | None = None
        self._closed: list[tuple[int, int, str]] = []
        self._health: Health | None = None

    # Audio side

    def push(self, pcm: bytes, at_ms: int) -> None:
        """Add one frame that arrived `at_ms` after capture started."""
        if not pcm or len(pcm) % 2 or len(pcm) > MAX_FRAME_BYTES:
            self.invalid_frames += 1
            return
        arrived_start = max(at_ms - len(pcm) // BYTES_PER_MS, 0)
        if self.clock_ms is None:
            self.clock_ms = self._buffer_start = arrived_start
        elif arrived_start - self.clock_ms > SLACK_MS:  # nothing came for a while
            self._cut()
            self._queue.put_nowait((self.clock_ms, arrived_start, "audio_missing"))
            self.clock_ms = self._buffer_start = arrived_start
        self.clock_ms += len(pcm) // BYTES_PER_MS
        self._buffer += pcm
        if len(self._buffer) >= self.chunk_bytes:
            self._cut()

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
        while (item := await self._queue.get()) is not None:
            if isinstance(item, AudioChunk):
                self._queued_ms -= item.end_ms - item.start_ms
                await self._send(item)
            else:
                self._lost(*item)
                if self._queue.empty() and not self._stopped:
                    await self._flush_gap()
        if self._stream is not None:
            try:
                await self._deliver(await asyncio.wait_for(self._stream.finish(), self.timeout_s))
            except Exception as e:
                log.warning("call %s %s: stream did not finish: %s",
                            self.call_id, self.side, type(e).__name__)
            await self._close()
        self._give_up_unconfirmed("not_transcribed")
        await self._flush_gap()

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
            if self.streams_opened >= self.max_streams:
                raise TranscriptionStopped("too_many_sessions")
            self.streams_opened += 1
            replay = self._replay(chunk)
            first = replay[0].start_ms if replay else chunk.start_ms
            self._stream = await asyncio.wait_for(
                self.transcriber.open(self.call_id, self.side, first), self.timeout_s)
            for old in replay:  # what the failed session took and never answered for
                results += await asyncio.wait_for(self._stream.send(old), self.timeout_s)
        results += await asyncio.wait_for(self._stream.send(chunk), self.timeout_s)
        return results

    def _remember(self, chunk: AudioChunk) -> None:
        if self._unconfirmed or loud(chunk.pcm):
            self._unconfirmed.append(chunk)
        # Beyond the window it cannot be sent again; only where it began is kept.
        while self._unconfirmed and chunk.end_ms - self._unconfirmed[0].start_ms > self.replay_ms:
            dropped = self._unconfirmed.pop(0)
            if self._unconfirmed_from is None:
                self._unconfirmed_from = dropped.start_ms

    def _replay(self, chunk: AudioChunk) -> list[AudioChunk]:
        """Audio since the last final line, within the window. Older is a gap."""
        keep = [c for c in self._unconfirmed
                if c.end_ms <= chunk.start_ms and chunk.start_ms - c.start_ms <= self.replay_ms]
        starts = [c.start_ms for c in self._unconfirmed if c not in keep]
        if self._unconfirmed_from is not None:
            starts.append(self._unconfirmed_from)
        if starts:
            self._lost(min(starts), keep[0].start_ms if keep else chunk.start_ms, "stream_lost")
        self._unconfirmed, self._unconfirmed_from = [], None
        return keep

    def _give_up_unconfirmed(self, reason: str) -> None:
        """At the end: sound that was sent and never transcribed."""
        if self._unconfirmed and not self._stopped:
            start = self._unconfirmed[0].start_ms
            if self._unconfirmed_from is not None:
                start = min(start, self._unconfirmed_from)
            self._lost(start, self._unconfirmed[-1].end_ms, reason)
        self._unconfirmed, self._unconfirmed_from = [], None

    async def _stop(self, reason: str, chunk: AudioChunk | None) -> None:
        self._stopped = reason
        if chunk:
            self._lost(chunk.start_ms, chunk.end_ms, reason)
        await self._close()
        await self._report("down")

    async def _deliver(self, results: list[Output]) -> None:
        for r in results:
            if isinstance(r, StreamGap):
                self._lost(r.start_ms, r.end_ms, r.reason)
                continue
            if not r.text.strip() or "\x00" in r.text or not 0 <= r.start_ms <= r.end_ms:
                continue
            if r.final:  # answered for: no longer needs sending again
                rest = [c for c in self._unconfirmed if c.end_ms > r.end_ms]
                while rest and not loud(rest[0].pcm):  # nothing to transcribe in it
                    rest.pop(0)
                self._unconfirmed, self._unconfirmed_from = rest, None
            await (self.sink.final if r.final else self.sink.partial)(self.side, r)

    def _lost(self, start_ms: int, end_ms: int, reason: str) -> None:
        """Join neighbouring losses, so an outage is one marker and not thousands."""
        if end_ms <= start_ms:
            return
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
