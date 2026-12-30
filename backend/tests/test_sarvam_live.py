"""Live speech with Sarvam, through the real pipeline, worker and database.

The WebSocket server here is FAKE. It answers as the real one was seen to on 29 December
2026: a line, with the times of its words, shortly after each sound ends.
"""
from __future__ import annotations

import asyncio
import json
import logging
import struct
import wave
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from websockets.asyncio.server import ServerConnection, serve

from conftest import Database
from test_gemini_live import PIECE, TALK, Spy, lines, silence, streams, tone
from test_live import (FakeRooms, Worker, api, capturing, live_cfg,  # noqa: F401
                       make_worker, rooms, worker)
from vigilvoice.config import Settings
from vigilvoice.live_pipeline import (AudioChunk, LiveResult, SidePipeline,
                                      TranscriptionStopped)
from vigilvoice.providers import FallbackLive
from vigilvoice.sarvam import KEY_HEADER
from vigilvoice.sarvam_live import SarvamLiveTranscriber

KEY = "sk_test_never_a_real_key"


class FakeRealtime:
    def __init__(self) -> None:
        self.mode = "ok"
        self.drop_after: int | None = None  # pieces, in the first session only
        self.says: list[tuple[str, str]] = []  # (text, language), or "tone N"
        self.queries: list[dict[str, list[str]]] = []
        self.keys: list[str | None] = []
        self.pieces: list[list[bytes]] = []
        self.pings = 0
        self.url = ""

    def words(self, hz: int) -> tuple[str, str]:
        return f"tone {hz}", "en-IN"

    async def handle(self, ws: ServerConnection) -> None:
        assert ws.request
        self.queries.append(parse_qs(urlsplit(ws.request.path).query))
        self.keys.append(ws.request.headers.get(KEY_HEADER))
        if self.mode in ("bad_key", "no_credit", "rate"):
            code, status = {"bad_key": ("invalid_subscription_key", 401),
                            "no_credit": ("insufficient_quota_error", 402),
                            "rate": ("rate_limit_exceeded_error", 429)}[self.mode]
            await ws.send(json.dumps({"event": "error", "code": code, "status_code": status,
                                      "is_fatal": True, "message": f"private {KEY}"}))
            await ws.close(1003, "Invalid key")
            return
        number = len(self.pieces)
        self.pieces.append([])
        begin: dict[str, Any] = {"event": "session.begin", "request_id": f"sv-{number}"}
        if self.mode == "8k":
            begin["config"] = {"sample_rate": 8000, "encoding": "linear16"}
        await ws.send(json.dumps(begin))
        position, index, sound = 0, 0, []  # type: ignore[var-annotated]

        async def answer() -> None:
            nonlocal index, sound
            start, end = sound[0], sound[-1] + 100
            middle = self.pieces[number][sound[len(sound) // 2] // 100]
            samples = struct.unpack(f"<{PIECE}h", middle[:PIECE * 2])
            crossings = sum((a < 0) != (b < 0) for a, b in zip(samples, samples[1:]))
            text, language = (self.says.pop(0) if self.says
                              else self.words(round(crossings * 5 / 10) * 10))
            if self.mode != "deaf":
                await ws.send(json.dumps({"event": "vad.speech_end", "utterance_idx": index}))
                if self.mode == "garbage":
                    await ws.send("not json")
                words = [] if self.mode == "no_words" else [
                    {"text": text, "start": start / 1000, "end": end / 1000}]
                await ws.send(json.dumps({
                    "event": "transcript.final", "utterance_idx": index, "text": text,
                    "language": language, "start_s": start / 1000, "end_s": end / 1000 + 0.3,
                    "speech_start_s": start / 1000, "speech_end_s": end / 1000,
                    "words": words}, ensure_ascii=False))
            index, sound = index + 1, []

        async for raw in ws:
            if isinstance(raw, str):
                event = json.loads(raw)["event"]
                if event == "ping":
                    self.pings += 1
                    await ws.send(json.dumps({"event": "pong"}))
                elif event == "end":
                    if sound:
                        await answer()
                    await ws.send(json.dumps({"event": "session.end", "audio_duration_s": 1}))
                continue
            self.pieces[number].append(raw)
            if number == 0 and self.drop_after and len(self.pieces[0]) >= self.drop_after:
                await ws.close(1011, "Internal error")
                return
            if max(abs(s) for s in struct.unpack(f"<{len(raw) // 2}h", raw)) > 1000:
                sound.append(position)
                if len(sound) == 3:
                    await ws.send(json.dumps({"event": "transcript.partial", "text": "partial",
                                              "language": "kn-IN",
                                              "speech_start_s": sound[0] / 1000}))
            position += len(raw) // 32
            if sound and position - sound[-1] - 100 >= 500:
                await answer()

    @asynccontextmanager
    async def serving(self) -> AsyncIterator[None]:
        async with serve(self.handle, "127.0.0.1", 0) as server:
            self.url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}/ws"
            yield


def speaking(cfg: Settings, **changes: Any) -> Settings:
    return cfg.model_copy(update={"ai_provider": "SARVAM", "sarvam_api_key": SecretStr(KEY),
                                  "live_stall_s": 1.0, "live_rate_limit_s": 1.0,
                                  "live_auth_block_s": 60} | changes)


def through(w: Worker, fake: FakeRealtime, cfg: Settings, sid: str,  # noqa: F811
            audio: dict[str, bytes], second: Any = None) -> tuple[Spy, SarvamLiveTranscriber]:
    async def go() -> tuple[Spy, SarvamLiveTranscriber]:
        async with fake.serving():
            first = SarvamLiveTranscriber(cfg, w.repo, fake.url)
            used: Any = FallbackLive(first, second(w.repo), 60) if second else first
            [live] = [s for s, _ in await w.repo.open_sessions() if str(s.call_id) == sid]
            sink = Spy(w.repo, live.call_id, live.prison_id, used)
            pipelines = {side: SidePipeline(sid, side, used, sink, chunk_ms=500, retry_s=0.05,
                                            timeout_s=10, cooldown_s=1,
                                            rate_limit_s=cfg.live_rate_limit_s,
                                            replay_ms=cfg.live_replay_ms) for side in audio}
            runs = [asyncio.create_task(p.run()) for p in pipelines.values()]
            for at in range(0, max(map(len, audio.values())), PIECE * 2):
                for side, pcm in audio.items():
                    if at < len(pcm):
                        pipelines[side].push(pcm[at:at + PIECE * 2], (at + PIECE * 2) // 32)
                await asyncio.sleep(0.01)
            for p in pipelines.values():
                p.finish()
            await asyncio.wait_for(asyncio.gather(*runs), 60)
            return sink, first

    result: tuple[Spy, SarvamLiveTranscriber] = w.do(go())
    return result


ALL = [("inmate", 500, 1500, "tone 440", "provider"), ("inmate", 2500, 3100, "tone 440", "provider"),
       ("outside", 1500, 2300, "tone 880", "provider")]


def test_two_sides_with_the_times_sarvam_gave(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        worker: Worker, caplog: pytest.LogCaptureFixture) -> None:  # noqa: F811
    caplog.set_level(logging.DEBUG, "vigilvoice")
    fake = FakeRealtime()
    sid = capturing(api, db, rooms, worker)
    sink, _ = through(worker, fake, speaking(live_cfg), sid, TALK)
    assert lines(db) == ALL and not sink.gaps
    assert ("inmate", "partial") in sink.partials
    assert sorted((r[0], r[1], r[2], r[4]) for r in streams(db)) == [
        ("inmate", "closed", None, 2), ("outside", "closed", None, 1)]
    assert {r[3] for r in streams(db)} == {"sv-0", "sv-1"} and set(fake.keys) == {KEY}
    # One stream of audio, each piece sent once: not repeated uploads.
    assert sum(map(len, fake.pieces)) == sum(map(len, TALK.values())) // (PIECE * 2)
    asked = {k: v[0] for k, v in fake.queries[0].items()}
    assert (asked["stream_type"], asked["model"]) == ("fast", "saaras:v4")
    assert (asked["model"], asked["mode"], asked["language_code"], asked["return_timestamps"]) \
        == ("saaras:v4", "verbatim", "auto", "true")
    assert KEY not in caplog.text


def test_hindi_kannada_and_mixed_speech_keep_their_words_and_language(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        worker: Worker) -> None:  # noqa: F811
    from conftest import query
    fake = FakeRealtime()
    fake.says = [("कल मिलते हैं", "hi-IN"), ("ನಾಳೆ court ಗೆ ಬಾ", "kn-IN")]
    sid = capturing(api, db, rooms, worker)
    through(worker, fake, speaking(live_cfg), sid, {"inmate": TALK["inmate"]})
    got = query(db.owner, "SELECT text, lang FROM transcript_segments ORDER BY start_time_ms")
    assert [tuple(r) for r in got] == [("कल मिलते हैं", "hi-IN"), ("ನಾಳೆ court ಗೆ ಬಾ", "kn-IN")]


def test_a_dropped_session_is_replaced_and_nothing_is_lost_or_doubled(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        worker: Worker) -> None:  # noqa: F811
    fake = FakeRealtime()
    fake.drop_after = 28  # in the second sound
    sid = capturing(api, db, rooms, worker)
    sink, _ = through(worker, fake, speaking(live_cfg), sid, {"inmate": TALK["inmate"]})
    assert lines(db) == ALL[:2] and not sink.gaps  # the times are the call's, not the session's
    assert [r[2] for r in streams(db)] == ["transient:1011", None]


def test_sessions_are_replaced_before_they_grow_old(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        worker: Worker) -> None:  # noqa: F811
    fake = FakeRealtime()
    sid = capturing(api, db, rooms, worker)
    pcm = (tone(440, 600) + silence(900)) * 6
    sink, _ = through(worker, fake, speaking(live_cfg, live_session_max_s=0.4), sid,
                      {"inmate": pcm})
    assert len(streams(db)) >= 2 and not sink.gaps
    heard = [(a, b) for _, a, b, _, _ in lines(db)]
    assert heard == sorted(heard) and sum(b - a for a, b in heard) == 3600


@pytest.mark.parametrize("mode,code", [("bad_key", "auth:401"), ("no_credit", "credits:402")])
def test_a_refused_key_is_tried_once_and_marked_as_a_gap(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        worker: Worker, caplog: pytest.LogCaptureFixture, mode: str,  # noqa: F811
        code: str) -> None:
    fake = FakeRealtime()
    fake.mode = mode
    sid = capturing(api, db, rooms, worker)
    sink, _ = through(worker, fake, speaking(live_cfg), sid, TALK)
    assert len(fake.keys) == 1 and lines(db) == []  # the second side did not try again
    assert {(g[0], g[3]) for g in sink.gaps} == {("inmate", "transcription_unavailable"),
                                                 ("outside", "transcription_unavailable")}
    assert [r[2] for r in streams(db)] == [code]
    assert KEY not in caplog.text and "private" not in caplog.text


def test_a_line_without_word_times_uses_the_times_of_the_line(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        worker: Worker) -> None:  # noqa: F811
    fake = FakeRealtime()
    fake.mode = "no_words"
    sid = capturing(api, db, rooms, worker)
    through(worker, fake, speaking(live_cfg), sid, {"outside": TALK["outside"]})
    [(_, start, end, text, _)] = lines(db)
    assert (start, text) == (1500, "tone 880") and 2300 <= end <= 2600


def test_an_answer_that_is_not_understood_ends_the_session(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        worker: Worker) -> None:  # noqa: F811
    fake = FakeRealtime()
    fake.mode = "garbage"
    sid = capturing(api, db, rooms, worker)
    sink, _ = through(worker, fake, speaking(live_cfg), sid, {"inmate": TALK["inmate"]})
    assert lines(db) == [] and sink.gaps  # said to be missing, never silently
    assert streams(db)[0][2] == "transient:JSONDecodeError"


def test_a_session_for_another_sound_format_is_refused(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        worker: Worker) -> None:  # noqa: F811
    fake = FakeRealtime()
    fake.mode = "8k"  # 16 kHz sound read as 8 kHz would give wrong words
    sid = capturing(api, db, rooms, worker)
    sink, _ = through(worker, fake, speaking(live_cfg), sid, {"inmate": TALK["inmate"]})
    assert lines(db) == [] and sink.gaps and not any(fake.pieces)


def test_a_chunk_knows_its_end_from_its_length() -> None:
    chunk = AudioChunk(400, tone(440, 250))
    assert chunk.end_ms == 650
    assert [(p.start_ms, p.end_ms) for p in chunk.pieces()] == [(400, 500), (500, 600), (600, 650)]


def test_the_check_tool_sends_every_sound_once_and_in_order(
        tmp_path: Path, live_cfg: Settings, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
        capsys: pytest.CaptureFixture[str]) -> None:
    """The tool's own code against the local stand-in. The real service: run the tool."""
    from tools import sarvam_check
    said = tone(440, 1000) + silence(700)
    with wave.open(str(tmp_path / "en.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(said)
    fake = FakeRealtime()

    async def go() -> bool:
        async with fake.serving():
            monkeypatch.setattr(sarvam_check, "SarvamLiveTranscriber",
                                lambda cfg, records: SarvamLiveTranscriber(cfg, records, fake.url))
            return await sarvam_check.speech(speaking(live_cfg), tmp_path / "en.wav")

    assert asyncio.run(go())
    assert b"".join(fake.pieces[0]) == said + bytes(64000)  # the quiet the tool adds
    out = capsys.readouterr().out
    assert "sound sent: 3.7 s of 3.7 s" in out and "tone 440" in out and KEY not in out


class Second:
    """The other provider."""

    provider, model_name, ready = "google", "gemini-live", True

    def __init__(self, repo: Any) -> None:
        self.repo, self.sent = repo, 0

    async def open(self, call_id: str, side: str, start_ms: int) -> Any:
        return Lines(self)


class Lines:
    expired = cut_off = False

    def __init__(self, owner: Second) -> None:
        self.owner, self.until = owner, 0

    async def send(self, chunk: AudioChunk) -> list[Any]:
        self.owner.sent += 1
        self.until = chunk.end_ms
        return []

    async def finish(self) -> list[Any]:
        return [LiveResult("from the other", True, 0, self.until)]

    async def close(self) -> None:
        pass


def test_the_other_provider_takes_over_a_live_call(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        worker: Worker) -> None:  # noqa: F811
    from conftest import query
    fake = FakeRealtime()
    fake.mode = "bad_key"
    sid = capturing(api, db, rooms, worker)
    sink, _ = through(worker, fake, speaking(live_cfg), sid, {"inmate": TALK["inmate"]}, Second)
    assert [x[3] for x in lines(db)] == ["from the other"] and not sink.gaps
    assert [tuple(r) for r in query(db.owner, "SELECT provider, model_name FROM transcripts")] \
        == [("google", "gemini-live")]


def test_what_the_database_refuses_is_not_tried_elsewhere(live_cfg: Settings) -> None:  # noqa: F811
    class Refusing(Second):
        async def open(self, call_id: str, side: str, start_ms: int) -> Any:
            raise TranscriptionStopped("budget_exhausted")

    class Never(Second):
        async def open(self, call_id: str, side: str, start_ms: int) -> Any:
            raise AssertionError("asked")

    with pytest.raises(TranscriptionStopped, match="budget_exhausted"):
        asyncio.run(FallbackLive(Refusing(None), Never(None), 1).open("c", "inmate", 0))
