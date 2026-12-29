"""The pipeline alone. FAKE transcribers: nothing here recognises speech.

FakeTranscriber answers every chunk at once. Streaming answers, like Gemini, only
when a sound is followed by a pause, so audio can be lost when a session fails.
"""

import asyncio
from typing import Any

import struct

from vigilvoice.live_pipeline import (BUFFER_MS, LOST_IN_A_ROW, MAX_ATTEMPTS, AudioChunk,
                                      Health, LiveResult, LiveStream, Output,
                                      PendingLiveTranscriber, RateLimited, SidePipeline,
                                      StreamGap, TranscriptionStopped, loud)
from vigilvoice.transcribe import ServiceUnavailable

FRAME = b"\x01\x00" * 1600  # 100 ms, too quiet to count as sound
SOUND = struct.pack("<1600h", *([3000, -3000] * 800))  # 100 ms with sound in it


class FakeTranscriber:
    provider, model_name, ready = "fake", "fake-test", True
    expired = False

    def __init__(self, fail: int = 0, error: type[Exception] = OSError) -> None:
        self.fail, self.error = fail, error
        self.chunks: list[AudioChunk] = []
        self.sends = 0

    async def open(self, call_id: str, side: str, start_ms: int) -> LiveStream:
        return self

    async def send(self, chunk: AudioChunk) -> list[Output]:
        self.sends += 1
        if self.fail:
            self.fail -= 1
            raise self.error("secret words")
        self.chunks.append(chunk)
        return [LiveResult("draft", False, chunk.start_ms, chunk.end_ms),
                LiveResult(f"line {chunk.start_ms}", True, chunk.start_ms, chunk.end_ms, "kn")]

    async def finish(self) -> list[Output]:
        return []

    async def close(self) -> None:
        pass


class Stream:
    def __init__(self, owner: "Streaming", number: int) -> None:
        self.owner, self.number = owner, number
        self.expired = False
        self.chunks: list[AudioChunk] = []
        self.heard: list[AudioChunk] = []
        self.closed = False

    async def send(self, chunk: AudioChunk) -> list[Output]:
        self.owner.sends += 1
        if self.owner.fail_on(self.number, len(self.chunks)):
            raise OSError("dropped")
        self.chunks.append(chunk)
        if loud(chunk.pcm):
            self.heard.append(chunk)
            return [LiveResult("…", False, self.heard[0].start_ms, chunk.end_ms)]
        return self._answer()

    def _answer(self) -> list[Output]:
        if not self.heard:
            return []
        start, end = self.heard[0].start_ms, self.heard[-1].end_ms
        self.heard = []
        self.owner.seq += 1
        return [LiveResult(f"words {start}-{end}", True, start, end, "en", "estimated",
                           self.number, self.owner.seq)]

    async def finish(self) -> list[Output]:
        return self._answer()

    async def close(self) -> None:
        self.closed = True


class Streaming:
    provider, model_name, ready = "fake", "fake-stream", True

    def __init__(self, failures: dict[int, int] | None = None, expire_after: int = 0,
                 refuse: Exception | None = None) -> None:
        self.failures = failures or {}  # session number -> fail at its chunk number
        self.expire_after, self.refuse = expire_after, refuse
        self.streams: list[Stream] = []
        self.starts: list[int] = []
        self.sends = self.seq = 0

    def fail_on(self, number: int, index: int) -> bool:
        return self.failures.get(number) == index

    async def open(self, call_id: str, side: str, start_ms: int) -> LiveStream:
        if self.refuse:
            raise self.refuse
        stream = Stream(self, len(self.streams))
        self.streams.append(stream)
        self.starts.append(start_ms)
        if self.expire_after:
            original = stream.send

            async def send(chunk: AudioChunk) -> list[Output]:
                out = await original(chunk)
                if len(stream.chunks) >= self.expire_after:
                    stream.expired = True
                    out += await stream.finish()
                return out

            stream.send = send  # type: ignore[method-assign]
        return stream


class Recorder:
    def __init__(self) -> None:
        self.partials: list[LiveResult] = []
        self.finals: list[LiveResult] = []
        self.gaps: list[tuple[int, int, str]] = []
        self.states: list[Health] = []

    async def partial(self, side: str, result: LiveResult) -> None:
        self.partials.append(result)

    async def final(self, side: str, result: LiveResult) -> None:
        self.finals.append(result)

    async def gap(self, side: str, start_ms: int, end_ms: int, reason: str) -> None:
        self.gaps.append((start_ms, end_ms, reason))

    async def health(self, side: str, state: Health) -> None:
        self.states.append(state)


async def no_sleep(_: float) -> None:
    pass


class Clock:
    """Moves on with the audio, so that pauses can be tested without waiting."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def play(transcriber: Any, arrivals: list[int], frame: bytes | list[bytes] = FRAME,
         chunk_ms: int = 500, at_once: bool = False, **options: Any
         ) -> tuple[SidePipeline, Recorder]:
    """Send as the audio arrives, or, with `at_once`, push everything first."""
    sink = Recorder()
    clock = Clock()

    async def go() -> SidePipeline:
        pipeline = SidePipeline("call", "inmate", transcriber, sink, chunk_ms=chunk_ms,
                                sleep=no_sleep, clock=clock, **options)
        frames = frame if isinstance(frame, list) else [frame] * len(arrivals)
        sender = None if at_once else asyncio.create_task(pipeline.run())
        for at, piece in zip(arrivals, frames):
            clock.now = at / 1000
            pipeline.push(piece, at)
            await asyncio.sleep(0)  # let the chunk be sent at this moment
        if sender is None:
            sender = asyncio.create_task(pipeline.run())
        pipeline.finish()
        await asyncio.wait_for(sender, 10)
        return pipeline

    async def unused() -> None:
        pass

    return asyncio.run(go()), sink


def steady(count: int, start: int = 100) -> list[int]:
    return [start + i * 100 for i in range(count)]


def test_chunks_are_cut_and_timestamped_from_the_start_of_capture() -> None:
    fake = FakeTranscriber()
    _, sink = play(fake, steady(12, start=2100))  # the track began 2 s in
    assert [(c.start_ms, c.end_ms) for c in fake.chunks] == [
        (2000, 2500), (2500, 3000), (3000, 3200)]
    assert [r.text for r in sink.finals] == ["line 2000", "line 2500", "line 3000"]
    assert len(sink.partials) == 3 and not sink.gaps and sink.states == ["ok"]


def test_jitter_is_ignored_and_a_long_silence_is_a_gap() -> None:
    fake = FakeTranscriber()
    _, sink = play(fake, [100, 340, 360, 2000, 2100])
    assert sink.gaps == [(300, 1900, "audio_missing")]
    assert [(c.start_ms, c.end_ms) for c in fake.chunks] == [(0, 300), (1900, 2100)]


def test_invalid_frames_are_counted_and_not_sent() -> None:
    fake = FakeTranscriber()
    pipeline, _ = play(fake, [100, 200], frame=b"\x01")
    assert pipeline.invalid_frames == 2 and not fake.chunks


def test_a_passing_failure_is_retried() -> None:
    fake = FakeTranscriber(fail=2)
    _, sink = play(fake, steady(5))
    assert fake.sends == 3 and len(sink.finals) == 1 and not sink.gaps
    assert sink.states == ["degraded", "ok"]


def test_failures_pause_then_recover() -> None:
    fake = FakeTranscriber(fail=MAX_ATTEMPTS * LOST_IN_A_ROW)  # three chunks lost
    _, sink = play(fake, steady(400), cooldown_s=5)  # 80 chunks of 500 ms
    # Three chunks fail, the next 5 s are not tried, then it works again.
    [(start, end, why)] = sink.gaps
    assert (start, why) == (0, "transcription_failed") and 6000 <= end <= 7000
    assert sink.finals[0].start_ms == end and sink.states == ["degraded", "ok"]
    assert fake.sends == MAX_ATTEMPTS * LOST_IN_A_ROW + (40_000 - end) // 500


def test_requests_are_bounded_when_nothing_works() -> None:
    fake = FakeTranscriber(fail=10**6)
    _, sink = play(fake, steady(600), cooldown_s=10, max_streams=1000)  # 60 s
    # 3 attempts for 3 chunks, then pauses of 10, 20 and 40 s: three rounds in 60 s.
    assert fake.sends == 3 * MAX_ATTEMPTS * LOST_IN_A_ROW
    assert not sink.finals and sink.gaps == [(0, 60_000, "transcription_failed")]


def test_a_rate_limit_pauses_without_retrying() -> None:
    class Limited(FakeTranscriber):
        async def send(self, chunk: AudioChunk) -> list[Output]:
            if chunk.start_ms < 1000:
                self.sends += 1
                raise RateLimited
            return await super().send(chunk)

    fake = Limited()
    _, sink = play(fake, steady(60), rate_limit_s=3)
    # One refused request, none for 3 s, then the 6 chunks after the pause.
    assert fake.sends == 1 + 6
    assert sink.gaps == [(0, 3000, "rate_limited")] and sink.finals[0].start_ms == 3000


def test_a_refused_side_stops_with_its_reason() -> None:
    _, sink = play(Streaming(refuse=TranscriptionStopped("not_permitted")), steady(20))
    assert sink.gaps == [(0, 2000, "not_permitted")] and sink.states == ["down"]


def test_sound_a_failed_session_took_is_sent_again_once() -> None:
    frames = [SOUND] * 10 + [FRAME] * 5 + [SOUND] * 10 + [FRAME] * 5
    fake = Streaming(failures={0: 1})  # fails on its 2nd chunk, in the middle of a sound
    _, sink = play(fake, steady(30), frames, chunk_ms=500)
    first, second = fake.streams
    assert [c.start_ms for c in first.chunks] == [0]
    # The new session hears that sound again from its start, then the rest.
    assert [c.start_ms for c in second.chunks] == [0, 500, 1000, 1500, 2000, 2500]
    assert fake.starts == [0, 0]
    # Each sound is answered once, and nothing is missing.
    assert [r.text for r in sink.finals] == ["words 0-1000", "words 1500-2500"]
    assert not sink.gaps


def test_sound_beyond_the_replay_window_is_a_gap() -> None:
    frames = [SOUND] * 30
    fake = Streaming(failures={0: 4})
    _, sink = play(fake, steady(30), frames, chunk_ms=500, replay_ms=1000)
    assert sink.gaps == [(0, 1000, "stream_lost")]
    assert [c.start_ms for c in fake.streams[1].chunks][:2] == [1000, 1500]


def test_sound_never_answered_is_a_gap_and_not_silence() -> None:
    class Deaf(Streaming):
        async def open(self, call_id: str, side: str, start_ms: int) -> LiveStream:
            stream = await super().open(call_id, side, start_ms)
            assert isinstance(stream, Stream)
            stream._answer = lambda: []  # type: ignore[method-assign]
            return stream

    _, sink = play(Deaf(), steady(20), [FRAME] * 5 + [SOUND] * 10 + [FRAME] * 5)
    assert sink.gaps == [(500, 2000, "not_transcribed")]


def test_a_session_is_replaced_and_lines_stay_in_order() -> None:
    frames = ([SOUND] * 5 + [FRAME] * 5) * 6
    fake = Streaming(expire_after=4)
    _, sink = play(fake, steady(60), frames, chunk_ms=500)
    assert len(fake.streams) >= 3 and all(s.closed for s in fake.streams)
    starts = [r.start_ms for r in sink.finals]
    assert starts == sorted(starts) and len(starts) == 6 and not sink.gaps
    sent = [c.start_ms for s in fake.streams for c in s.chunks]
    assert sent == sorted(sent) and len(sent) == len(set(sent))  # nothing sent twice


def test_sessions_per_side_are_capped() -> None:
    fake = Streaming(expire_after=1)
    _, sink = play(fake, steady(100), [SOUND] * 100, chunk_ms=500, max_streams=3)
    assert len(fake.streams) == 3
    assert sink.gaps[-1][2] == "too_many_sessions" and sink.gaps[-1][1] == 10_000


def test_gaps_reported_by_a_session_are_kept() -> None:
    class Reports(FakeTranscriber):
        async def send(self, chunk: AudioChunk) -> list[Output]:
            return [StreamGap(chunk.start_ms, chunk.end_ms, "provider_skipped")]

    _, sink = play(Reports(), steady(10))
    assert sink.gaps == [(0, 1000, "provider_skipped")]


def test_an_unavailable_service_is_not_retried() -> None:
    fake = FakeTranscriber(fail=10**6, error=ServiceUnavailable)
    _, sink = play(fake, steady(20))
    assert fake.sends == 1
    assert sink.gaps == [(0, 2000, "transcription_unavailable")]


def test_without_a_provider_there_is_one_gap_and_no_text() -> None:
    _, sink = play(PendingLiveTranscriber(), steady(50))
    assert sink.gaps == [(0, 5000, "transcription_not_connected")]
    assert not sink.finals and not sink.partials and sink.states == ["down"]


def test_a_backlog_is_bounded() -> None:
    count = BUFFER_MS // 100 + 100
    fake = FakeTranscriber()
    _, sink = play(fake, steady(count), at_once=True)  # a provider far behind
    assert sum(c.end_ms - c.start_ms for c in fake.chunks) == BUFFER_MS
    assert sink.gaps == [(BUFFER_MS, count * 100, "buffer_full")]


def test_logs_do_not_carry_the_provider_message(caplog: Any) -> None:
    play(FakeTranscriber(fail=1), steady(5))
    assert "secret words" not in caplog.text and "OSError" in caplog.text
