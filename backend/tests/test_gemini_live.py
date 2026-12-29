"""Gemini live transcription against a FAKE Google, with the REAL SDK and PostgreSQL.

FakeGoogle is a local WebSocket server speaking the Live API's messages. Its
"transcript" is the pitch of a tone, so these tests show the wiring, the
failures and the records, and nothing about recognising speech. Real calls are
in test_gemini_real.py.

The SDK always uses wss:// when a key is set; `local_google` points it at
ws://127.0.0.1 for these tests only.
"""

import asyncio
import base64
import contextlib
import json
import math
import struct
from collections.abc import AsyncIterator, Iterator
from time import monotonic
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from google import genai
from google.genai import live as genai_live
from google.genai import types
from pydantic import SecretStr
from websockets.asyncio.client import connect as ws_client
from websockets.asyncio.server import ServerConnection, serve
from websockets.http11 import Response
from websockets.datastructures import Headers

from alembic import command

from conftest import Database, make_database, query
from test_live import (CATALOG, ONE, one_session, FakeRooms, Worker, api, capturing, live_cfg,  # noqa: F401
                       make_worker, person, post, ready, rooms, start, worker)
from vigilvoice import gemini_live
from vigilvoice.config import Settings
from vigilvoice.gemini_live import GeminiLiveTranscriber, classify, gemini_configured
from vigilvoice.live_pipeline import (RATE, AudioChunk, Health, LiveResult, SidePipeline,
                                      TranscriptionStopped)
from vigilvoice.live_worker import DatabaseSink

PIECE = 1600  # samples in 100 ms
PARTIAL = json.dumps({"serverContent": {"interimInputTranscription": {"text": "partial"}}})


def tone(hz: int, ms: int, level: int = 8000) -> bytes:
    count = RATE * ms // 1000
    return struct.pack(f"<{count}h", *(int(level * math.sin(2 * math.pi * hz * i / RATE))
                                       for i in range(count)))


def noise(ms: int) -> bytes:
    """Loud enough for us to notice, and never answered, like real noise."""
    return tone(200, ms, level=600)


def silence(ms: int) -> bytes:
    return b"\x00\x00" * (RATE * ms // 1000)


def pitch(pcm: bytes) -> int:
    samples = struct.unpack(f"<{len(pcm) // 2}h", pcm)
    crossings = sum((a < 0) != (b < 0) for a, b in zip(samples, samples[1:]))
    return round(crossings * RATE / 2 / len(samples) / 10) * 10


class FakeGoogle:
    """Answers as the real service was measured to on 29 Dec 2026: a line for each sound
    once a second of quiet follows it, or at the end of the audio; partials meanwhile;
    nothing for noise. A slow upload delays everything, also the answer to a ping. With
    drops_repeats, as for Hindi and Kannada: words it has already given in the session
    come only as a partial, and then it says that the speech has ended."""

    def __init__(self) -> None:
        self.mode = "ok"
        self.offsets = False
        self.drops_repeats = False
        self.drop_after: int | None = None  # pieces, in the first session only
        self.answer_after_ms = 1000  # of audio since the sound: not time, so that a
        self.upload_delay_s = 0.0    # busy machine changes nothing. This one is time.
        self.setups: list[dict[str, Any]] = []
        self.pieces: list[list[bytes]] = []  # audio received, by session
        self.connections = 0
        self.refused = 0  # connections turned away for a key or a limit
        self.port = 0

    def reject(self, connection: ServerConnection, request: Any) -> Response | None:
        self.connections += 1
        if self.mode == "http403":
            self.refused += 1
            return connection.respond(403, "API key not valid")
        if self.mode == "http429":
            self.refused += 1
            return connection.respond(429, "RESOURCE_EXHAUSTED")
        return None

    async def handle(self, ws: ServerConnection) -> None:
        setup = json.loads(await ws.recv())
        self.setups.append(setup)
        if self.mode == "bad_key":
            self.refused += 1
            await ws.close(1008, "API key not valid. Please pass a valid API key.")
            return
        if self.mode == "rate":
            self.refused += 1
            await ws.close(1011, "RESOURCE_EXHAUSTED: Quota exceeded.")
            return
        if self.mode == "no_setup":
            await ws.wait_closed()  # by the client, which has given up
            return
        number = len(self.pieces)
        self.pieces.append([])
        await ws.send(json.dumps({"setupComplete": {"sessionId": f"fake-{number}"}}))
        sounds: list[list[int]] = []  # not answered: session ms of each piece with sound
        said: set[str] = set()
        position = 0
        async for raw in ws:
            message = json.loads(raw)
            realtime = message.get("realtime_input") or message.get("realtimeInput") or {}
            if realtime.get("audio_stream_end") or realtime.get("audioStreamEnd"):
                for heard in sounds:
                    await self.answer(ws, heard, self.pieces[number], said)
                sounds = []
                await ws.send(json.dumps({"serverContent": {"turnComplete": True}}))
                continue
            audio = realtime.get("audio")
            if not audio:
                continue
            pcm = base64.urlsafe_b64decode(audio["data"] + "==")  # the SDK uses this alphabet
            self.pieces[number].append(pcm)
            if number == 0 and self.drop_after is not None \
                    and len(self.pieces[0]) >= self.drop_after:
                await ws.close(1011, "Internal error encountered.")
                return
            if self.mode == "silent" or (self.mode == "silent_first" and number == 0):
                position += len(pcm) // 32
                continue
            if max(abs(s) for s in struct.unpack(f"<{len(pcm) // 2}h", pcm)) > 1000:
                if not sounds or position - sounds[-1][-1] - 100 >= 1000:
                    sounds.append([])
                sounds[-1].append(position)
                if len(sounds) == 1 and len(sounds[0]) % 3 == 0:
                    await ws.send(PARTIAL)
            position += len(pcm) // 32
            while sounds and position - sounds[0][-1] - 100 >= self.answer_after_ms:
                await self.answer(ws, sounds.pop(0), self.pieces[number], said)
                if sounds:  # one line at a time: partials of the next only now
                    await ws.send(PARTIAL)

    async def answer(self, ws: ServerConnection, heard: list[int],
                     pieces: list[bytes], said: set[str]) -> None:
        if self.mode == "no_last_line" and len(heard) < 5:
            return
        sound = b"".join(pieces[ms // 100] for ms in heard)
        line: dict[str, Any] = {"text": f"tone {pitch(sound)}", "languageCode": "en-IN"}
        end = f"{(heard[-1] + 100) / 1000:.3f}s"
        if self.offsets:
            line |= {"startOffset": f"{heard[0] / 1000:.3f}s", "endOffset": end}
        if self.drops_repeats and line["text"] in said:
            content: dict[str, Any] = {"interimInputTranscription": {"text": f" {line['text']}"}}
        else:
            content = {"inputTranscription": line}
        said.add(line["text"])
        await ws.send(json.dumps({"serverContent": content}))
        await ws.send(json.dumps({"voiceActivity": {
            "type": "ACTIVITY_END", "audioOffset": end}}))

    @contextlib.asynccontextmanager
    async def serving(self) -> AsyncIterator[int]:
        """The port to connect to. With upload_delay_s, each byte sent arrives that late."""
        async def forward(reader: asyncio.StreamReader, writer: asyncio.StreamWriter,
                          delay_s: float) -> None:
            queue: asyncio.Queue[tuple[float, bytes]] = asyncio.Queue()

            async def deliver() -> None:
                while (item := await queue.get())[1]:
                    await asyncio.sleep(max(0, item[0] - monotonic()))
                    writer.write(item[1])
                writer.close()

            task = asyncio.create_task(deliver())
            with contextlib.suppress(ConnectionError):
                while data := await reader.read(65536):
                    queue.put_nowait((monotonic() + delay_s, data))
            queue.put_nowait((0, b""))
            with contextlib.suppress(ConnectionError):
                await task

        async with serve(self.handle, "127.0.0.1", 0, process_request=self.reject) as server:
            self.port = server.sockets[0].getsockname()[1]

            async def between(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
                up_reader, up_writer = await asyncio.open_connection("127.0.0.1", self.port)
                await asyncio.gather(forward(reader, up_writer, self.upload_delay_s),
                                     forward(up_reader, writer, 0))

            if not self.upload_delay_s:
                yield self.port
                return
            proxy = await asyncio.start_server(between, "127.0.0.1", 0)
            try:
                yield proxy.sockets[0].getsockname()[1]
            finally:
                proxy.close()


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeGoogle]:
    real = ws_client

    def local(uri: str, **options: Any) -> Any:
        options.pop("ssl", None)
        return real(uri.replace("wss://", "ws://", 1), **options)

    monkeypatch.setattr(genai_live, "ws_connect", local)
    yield FakeGoogle()


def gemini_cfg(cfg: Settings, **changes: Any) -> Settings:
    # model_copy does not validate, so limits shorter than allowed can be tested.
    return cfg.model_copy(update={"gemini_api_key": SecretStr("not-a-real-key"),
                                  "gemini_live_enabled": True, "live_stall_s": 1.0,
                                  "live_rate_limit_s": 1.0, "live_auth_block_s": 60} | changes)


class Spy(DatabaseSink):
    """The real database sink, which also remembers what it was given."""

    def __init__(self, *args: Any) -> None:
        super().__init__(*args)
        self.partials: list[tuple[str, str]] = []
        self.gaps: list[tuple[str, int, int, str]] = []
        self.health_seen: list[tuple[str, Health]] = []

    async def partial(self, side: str, result: LiveResult) -> None:
        self.partials.append((side, result.text))
        await super().partial(side, result)

    async def gap(self, side: str, start_ms: int, end_ms: int, reason: str) -> None:
        self.gaps.append((side, start_ms, end_ms, reason))
        await super().gap(side, start_ms, end_ms, reason)

    async def health(self, side: str, state: Health) -> None:
        self.health_seen.append((side, state))
        await super().health(side, state)


def call_through_google(w: Worker, google: FakeGoogle, cfg: Settings, sid: str,
                        audio: dict[str, bytes], between: Any = None,
                        timeout_s: float = 10) -> tuple[Spy, GeminiLiveTranscriber]:
    """Both sides, sent at about ten times real speed, through the real SDK.

    timeout_s is the pipeline's own default. It was 5 here, as long as the stream then
    waited for its last line, so on a busy machine this limit came first and the line
    was stored as a gap (one of the intermittent failures, reproduced 29 Dec 2026)."""

    async def go() -> tuple[Spy, GeminiLiveTranscriber]:
        async with google.serving() as port:
            client = genai.Client(api_key="not-a-real-key", http_options=types.HttpOptions(
                base_url=f"http://127.0.0.1:{port}", api_version="v1beta"))
            transcriber = GeminiLiveTranscriber(cfg, w.repo, client)
            [live] = [s for s, _ in await w.repo.open_sessions() if str(s.call_id) == sid]
            sink = Spy(w.repo, live.call_id, live.prison_id, transcriber)
            pipelines = {side: SidePipeline(sid, side, transcriber, sink, chunk_ms=500,
                                            retry_s=0.05, timeout_s=timeout_s, cooldown_s=1,
                                            rate_limit_s=cfg.live_rate_limit_s,
                                            replay_ms=cfg.live_replay_ms)
                         for side in audio}
            runs = [asyncio.create_task(p.run()) for p in pipelines.values()]
            longest = max(len(a) for a in audio.values())
            for at in range(0, longest, PIECE * 2):
                for side, pcm in audio.items():
                    if at < len(pcm):
                        pipelines[side].push(pcm[at:at + PIECE * 2], (at + PIECE * 2) // 32)
                if between:
                    await between(at // 32)
                await asyncio.sleep(0.01)
            for p in pipelines.values():
                p.finish()
            await asyncio.wait_for(asyncio.gather(*runs), 60)
            return sink, transcriber

    result: tuple[Spy, GeminiLiveTranscriber] = w.do(go())
    return result


def lines(db: Database) -> list[tuple[str, int, int, str, str]]:
    return [tuple(r) for r in query(
        db.owner, "SELECT channel, start_time_ms, end_time_ms, text, timing "
        "FROM transcript_segments ORDER BY channel, start_time_ms")]


def streams(db: Database) -> list[tuple[Any, ...]]:
    return [tuple(r) for r in query(
        db.owner, "SELECT channel, status, error_code, provider_session_id, finals, audio_ms "
        "FROM transcription_streams ORDER BY id")]


# The inmate's second sound ends less than PAUSE_MS before the audio does. So however
# late the first line comes, that sound cannot be mistaken for part of it.
TALK = {"inmate": silence(500) + tone(440, 1000) + silence(1000) + tone(440, 600)
        + silence(800),
        "outside": silence(1500) + tone(880, 800) + silence(1500)}


def test_two_sides_stay_separate_and_in_order(api: TestClient, db: Database,  # noqa: F811
                                              rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
                                              worker: Worker, google: FakeGoogle  # noqa: F811
                                              ) -> None:
    sid = capturing(api, db, rooms, worker)
    sink, transcriber = call_through_google(worker, google, gemini_cfg(live_cfg), sid, TALK)
    got = lines(db)
    assert [(c, text, timing) for c, _, _, text, timing in got] == [
        ("inmate", "tone 440", "estimated"), ("inmate", "tone 440", "estimated"),
        ("outside", "tone 880", "estimated")]
    # Estimated from the sound sent: within a chunk of where the tone was.
    (_, a0, a1, _, _), (_, b0, b1, _, _), (_, c0, c1, _, _) = got
    assert abs(a0 - 500) <= 500 and abs(a1 - 1500) <= 500 and a1 <= b0
    assert abs(b0 - 2500) <= 500 and abs(c0 - 1500) <= 500 and abs(c1 - 2300) <= 500
    assert ("inmate", "partial") in sink.partials and not sink.gaps
    # One session per side, both closed properly, with Google's session ID.
    rows = streams(db)
    assert sorted((r[0], r[1], r[2], r[4]) for r in rows) == [
        ("inmate", "closed", None, 2), ("outside", "closed", None, 1)]
    assert {r[3] for r in rows} == {"fake-0", "fake-1"} and all(r[5] > 0 for r in rows)
    # What was asked for: the documented model, verbatim, no timestamp or speaker request.
    setup = google.setups[0]["setup"]
    assert setup["model"] == "models/gemini-transcribe-live-1"
    assert setup["inputAudioTranscription"]["mode"] == "VERBATIM"
    assert "wordTimestamp" not in json.dumps(setup) and "diarization" not in json.dumps(setup)
    # Nothing was sent twice, and every piece is 100 ms of 16 kHz audio.
    assert all(len(p) == PIECE * 2 for s in google.pieces for p in s)
    assert sum(len(s) for s in google.pieces) == sum(len(a) for a in TALK.values()) // 3200
    assert transcriber.connects == 2


@pytest.mark.parametrize("late", [{"answer_after_ms": 2500}, {"answer_after_ms": 60_000},
                                  {"upload_delay_s": 0.15}, {"upload_delay_s": 0.5}])
def test_a_late_line_keeps_its_own_time_and_none_is_lost(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        worker: Worker, google: FakeGoogle, late: dict[str, Any]) -> None:  # noqa: F811
    """Before this was fixed the first line ran into the second sound, and with answers
    3 s late the second line was lost without a gap."""
    sid = capturing(api, db, rooms, worker)
    vars(google).update(late)
    sink, _ = call_through_google(worker, google, gemini_cfg(live_cfg, live_stall_s=20),
                                  sid, TALK)
    assert [(c, a, b, text) for c, a, b, text, _ in lines(db)] == [
        ("inmate", 500, 1500, "tone 440"), ("inmate", 2500, 3100, "tone 440"),
        ("outside", 1500, 2300, "tone 880")]
    assert not sink.gaps


def test_a_late_line_does_not_take_in_a_sound_still_going_on(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        worker: Worker, google: FakeGoogle) -> None:  # noqa: F811
    sid = capturing(api, db, rooms, worker)
    google.answer_after_ms = 2500
    talk = {"inmate": tone(440, 1000) + silence(1000) + tone(440, 4000) + silence(800)}
    sink, _ = call_through_google(worker, google, gemini_cfg(live_cfg), sid, talk)
    assert [(a, b) for _, a, b, _, _ in lines(db)] == [(0, 1000), (2000, 6000)]
    assert not sink.gaps


def test_which_sound_a_late_line_covers_is_left_open_not_guessed(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        worker: Worker, google: FakeGoogle) -> None:  # noqa: F811
    """The first line comes after a short second sound has ended. It could belong to
    either, so its span takes in both. The partial that follows settles the rest."""
    sid = capturing(api, db, rooms, worker)
    google.answer_after_ms = 4000
    talk = {"inmate": tone(440, 1000) + silence(1000) + tone(440, 500) + silence(4500)
            + tone(440, 700) + silence(800)}
    sink, _ = call_through_google(worker, google, gemini_cfg(live_cfg), sid, talk)
    assert [(a, b) for _, a, b, _, _ in lines(db)] == [(0, 2500), (2000, 2500), (7000, 7700)]
    assert not sink.gaps


def test_noise_is_not_given_the_time_of_every_later_line(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        worker: Worker, google: FakeGoogle) -> None:  # noqa: F811
    sid = capturing(api, db, rooms, worker)
    talk = {"inmate": noise(300) + silence(1700) + tone(440, 1000) + silence(2000)
            + tone(440, 1000) + silence(2000) + tone(440, 600) + silence(800)}
    sink, _ = call_through_google(worker, google, gemini_cfg(live_cfg), sid, talk)
    assert [(a, b) for _, a, b, _, _ in lines(db)] == [(0, 3000), (5000, 6000), (8000, 8600)]
    assert not sink.gaps


def test_a_click_neither_replaces_the_session_nor_marks_the_quiet_after_it(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        worker: Worker, google: FakeGoogle) -> None:  # noqa: F811
    """Before, 20 s without an answer to any sound counted as a dead session, so each
    click by a party who was only listening cost a session and left a long gap."""
    sid = capturing(api, db, rooms, worker)
    talk = {"inmate": tone(440, 600) + silence(1400) + noise(300) + silence(6700)}
    sink, _ = call_through_google(worker, google, gemini_cfg(live_cfg, live_stall_s=0.2),
                                  sid, talk)
    assert [r[1:3] for r in streams(db)] == [("closed", None)]
    assert sink.gaps == [("inmate", 2000, 2300, "not_transcribed")]


def test_steady_noise_does_not_use_up_the_sessions(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        worker: Worker, google: FakeGoogle) -> None:  # noqa: F811
    sid = capturing(api, db, rooms, worker)

    async def slower(at_ms: int) -> None:
        await asyncio.sleep(0.02)

    cfg = gemini_cfg(live_cfg, live_stall_s=0.1)
    call_through_google(worker, google, cfg, sid, {"inmate": noise(10_000)}, slower)
    # At least 3 s of noise. Each wait is twice the last: 0.1, 0.2, 0.4, 0.8, 1.6 s.
    assert 2 <= len(google.setups) <= 7


def test_a_last_line_that_never_comes_is_a_gap(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        worker: Worker, google: FakeGoogle, monkeypatch: pytest.MonkeyPatch  # noqa: F811
        ) -> None:
    monkeypatch.setattr(gemini_live, "FINISH_WAIT_S", 1.0)
    sid = capturing(api, db, rooms, worker)
    google.mode = "no_last_line"  # a partial for the second sound, and then nothing
    talk = {"inmate": tone(440, 1000) + silence(2000) + tone(440, 400) + silence(500)}
    sink, _ = call_through_google(worker, google, gemini_cfg(live_cfg), sid, talk)
    assert [(a, b) for _, a, b, _, _ in lines(db)] == [(0, 1000)]
    assert ("inmate", "partial") in sink.partials
    assert sink.gaps == [("inmate", 3000, 3400, "not_transcribed")]


def test_words_said_again_are_kept_though_google_sends_no_line_for_them(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        worker: Worker, google: FakeGoogle) -> None:  # noqa: F811
    """Before, each repeat was a gap in the transcript, and after live_stall_s the session
    was taken for dead and replaced."""
    sid = capturing(api, db, rooms, worker)
    google.drops_repeats = True
    talk = {"inmate": tone(440, 1000) + silence(1500) + tone(440, 900) + silence(16_600)
            + tone(660, 1000) + silence(1500) + tone(440, 800) + silence(500)}
    sink, _ = call_through_google(worker, google, gemini_cfg(live_cfg), sid, talk)
    assert [row[1:] for row in lines(db)] == [
        (0, 1000, "tone 440", "estimated"), (2500, 3400, "tone 440", "estimated"),
        (20000, 21000, "tone 660", "estimated"), (22500, 23300, "tone 440", "estimated")]
    assert not sink.gaps
    assert [r[1:3] for r in streams(db)] == [("closed", None)]
    assert query(db.owner, "SELECT DISTINCT lang FROM transcript_segments") == [("en-IN",)]


def test_an_upload_too_slow_to_wait_for_is_a_gap(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        worker: Worker, google: FakeGoogle, monkeypatch: pytest.MonkeyPatch  # noqa: F811
        ) -> None:
    monkeypatch.setattr(gemini_live, "FINISH_WAIT_S", 0.5)
    sid = capturing(api, db, rooms, worker)
    google.upload_delay_s = 2.0
    sink, _ = call_through_google(worker, google, gemini_cfg(live_cfg), sid,
                                  {"inmate": silence(500) + tone(440, 1000) + silence(500)})
    assert lines(db) == [] and sink.gaps == [("inmate", 500, 1500, "not_transcribed")]


def test_provider_times_are_used_when_given(api: TestClient, db: Database,  # noqa: F811
                                            rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
                                            worker: Worker, google: FakeGoogle  # noqa: F811
                                            ) -> None:
    sid = capturing(api, db, rooms, worker)
    google.offsets = True
    call_through_google(worker, google, gemini_cfg(live_cfg), sid,
                        {"inmate": silence(700) + tone(440, 900) + silence(1000)})
    assert lines(db) == [("inmate", 700, 1600, "tone 440", "provider")]


@pytest.mark.parametrize("mode", ["bad_key", "http403"])
def test_an_invalid_key_stops_without_hammering(api: TestClient, db: Database,  # noqa: F811
                                                rooms: FakeRooms,  # noqa: F811
                                                live_cfg: Settings,  # noqa: F811
                                                worker: Worker,  # noqa: F811
                                                google: FakeGoogle, mode: str) -> None:
    sid = capturing(api, db, rooms, worker)
    google.mode = mode
    sink, transcriber = call_through_google(worker, google, gemini_cfg(live_cfg), sid, TALK)
    # One side tried once; the other waited for it, then found the worker blocked.
    assert google.connections == 1 and transcriber.connects == 1
    assert sorted((s, r) for s, _, _, r in sink.gaps) == [
        ("inmate", "transcription_unavailable"), ("outside", "transcription_unavailable")]
    assert {(s, e) for s, e in sink.health_seen} == {("inmate", "down"), ("outside", "down")}
    assert [(r[1], r[2].split(":")[0]) for r in streams(db)] == [("failed", "auth")] \
        or [(r[1], r[2].split(":")[0]) for r in streams(db)] == [("failed", "refused")]
    assert lines(db) == []
    assert "not-a-real-key" not in json.dumps(google.setups)  # sent as a header, not a body


@pytest.mark.parametrize("mode", ["rate", "http429"])
def test_a_rate_limit_pauses_then_recovers(api: TestClient, db: Database,  # noqa: F811
                                           rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
                                           worker: Worker, google: FakeGoogle,  # noqa: F811
                                           mode: str) -> None:
    sid = capturing(api, db, rooms, worker)
    google.mode = mode

    async def lift(at_ms: int) -> None:
        if google.refused >= 1:  # refused once; the limit is then lifted
            google.mode = "ok"

    talk = {"inmate": silence(500) + tone(440, 500) + silence(4000) + tone(440, 800)
            + silence(1500)}
    sink, transcriber = call_through_google(
        worker, google, gemini_cfg(live_cfg, live_rate_limit_s=0.3), sid, talk, lift)
    assert sink.gaps and sink.gaps[0][3] == "rate_limited" and sink.gaps[0][1] == 0
    assert [text for _, _, _, text, _ in lines(db)] == ["tone 440"]  # the later sound
    assert google.connections <= 3
    assert streams(db)[0][2].startswith("rate_limited")


def test_a_timeout_is_retried_a_limited_number_of_times(
        api: TestClient, db: Database, rooms: FakeRooms,  # noqa: F811
        live_cfg: Settings, worker: Worker, google: FakeGoogle) -> None:  # noqa: F811
    sid = capturing(api, db, rooms, worker)
    google.mode = "no_setup"
    sink, transcriber = call_through_google(worker, google, gemini_cfg(live_cfg), sid,
                                            {"inmate": tone(440, 3000)}, timeout_s=0.3)
    assert [r for *_, r in sink.gaps] == ["transcription_failed"]
    assert sink.gaps[0][1:3] == (0, 3000)
    assert google.connections <= 9  # 3 attempts for each of 3 chunks, then a pause
    assert all(r[1] == "failed" for r in streams(db))


def test_a_dropped_session_is_resumed_without_losing_or_repeating(
        api: TestClient, db: Database, rooms: FakeRooms,  # noqa: F811
        live_cfg: Settings, worker: Worker, google: FakeGoogle) -> None:  # noqa: F811
    sid = capturing(api, db, rooms, worker)
    google.drop_after = 10  # in the middle of the tone
    sink, _ = call_through_google(worker, google, gemini_cfg(live_cfg), sid,
                                  {"inmate": silence(500) + tone(440, 1500) + silence(1000)})
    assert [text for *_, text, _ in lines(db)] == ["tone 440"] and not sink.gaps
    first, second = google.pieces[0], google.pieces[1]
    assert len(first) == 10 and second[:5] == first[5:10]  # the sound, sent again
    assert [r[1:3] for r in streams(db)] == [("failed", "transient:1011"), ("closed", None)]


def test_a_stalled_session_is_not_taken_for_silence(
        api: TestClient, db: Database, rooms: FakeRooms,  # noqa: F811
        live_cfg: Settings, worker: Worker, google: FakeGoogle) -> None:  # noqa: F811
    sid = capturing(api, db, rooms, worker)
    google.mode = "silent_first"  # takes the audio and never answers

    async def wake(at_ms: int) -> None:
        await asyncio.sleep(0.05)  # slower, so that the stall shows

    talk = {"inmate": tone(440, 800) + silence(3000) + tone(440, 600) + silence(1000)}
    sink, _ = call_through_google(worker, google, gemini_cfg(live_cfg, live_stall_s=0.5),
                                  sid, talk, wake)
    assert streams(db)[0][1:3] == ("failed", "transient:StreamStalled")
    # The first sound is sent again to the next session and answered there.
    assert [text for *_, text, _ in lines(db)] == ["tone 440", "tone 440"] and not sink.gaps


def test_sessions_are_replaced_before_googles_limit(
        api: TestClient, db: Database, rooms: FakeRooms,  # noqa: F811
        live_cfg: Settings, worker: Worker, google: FakeGoogle,  # noqa: F811
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gemini_live, "QUIET_AFTER_S", 0.2)  # sessions of 1 s, not 540
    sid = capturing(api, db, rooms, worker)

    async def slow(at_ms: int) -> None:
        await asyncio.sleep(0.04)

    talk = {"inmate": (tone(440, 500) + silence(1000)) * 6}
    sink, _ = call_through_google(worker, google, gemini_cfg(live_cfg, live_session_max_s=1.0),
                                  sid, talk, slow)
    rows = streams(db)
    assert len(rows) >= 3 and all(r[1] == "closed" for r in rows)
    got = lines(db)
    assert [t for *_, t, _ in got] == ["tone 440"] * 6 and not sink.gaps
    starts = [g[1] for g in got]
    assert starts == sorted(starts) and len(set(starts)) == 6


def test_a_chunk_is_sent_to_a_session_once(api: TestClient, db: Database,  # noqa: F811
                                           rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
                                           worker: Worker, google: FakeGoogle  # noqa: F811
                                           ) -> None:
    sid = capturing(api, db, rooms, worker)

    async def go() -> None:
        async with serve(google.handle, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            client = genai.Client(api_key="k", http_options=types.HttpOptions(
                base_url=f"http://127.0.0.1:{port}", api_version="v1beta"))
            stream = await GeminiLiveTranscriber(gemini_cfg(live_cfg), worker.repo,
                                                 client).open(sid, "inmate", 0)
            chunk = AudioChunk(0, tone(440, 500))
            for _ in range(3):
                await stream.send(chunk)
            await stream.send(AudioChunk(0, tone(440, 300)))  # earlier than sent: skipped
            await stream.close()

    worker.do(go())
    assert len(google.pieces[0]) == 5


# The gates, where the audio would leave

def open_for(w: Worker, cfg: Settings, sid: str, google: FakeGoogle) -> str:
    async def go() -> str:
        async with serve(google.handle, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            client = genai.Client(api_key="k", http_options=types.HttpOptions(
                base_url=f"http://127.0.0.1:{port}", api_version="v1beta"))
            try:
                stream = await GeminiLiveTranscriber(gemini_cfg(cfg), w.repo, client).open(
                    sid, "inmate", 0)
            except TranscriptionStopped as e:
                return e.reason
            await stream.close()
            return "opened"

    result: str = w.do(go())
    return result


def test_private_unnoticed_and_failed_calls_are_never_sent(
        api: TestClient, db: Database, rooms: FakeRooms,  # noqa: F811
        live_cfg: Settings, worker: Worker, google: FakeGoogle) -> None:  # noqa: F811
    private = start(api, person(db, privileged=True)).json()["sessionId"]
    assert open_for(worker, live_cfg, private, google) == "not_monitored"
    waiting = start(api, person(db)).json()["sessionId"]
    assert open_for(worker, live_cfg, waiting, google) == "not_permitted"  # no notice yet
    post(api, waiting, "notice", {"side": "inmate"})
    assert open_for(worker, live_cfg, waiting, google) == "not_permitted"  # one side only
    sid = capturing(api, db, rooms, worker)
    assert open_for(worker, live_cfg, sid, google) == "opened"
    query(db.owner, "UPDATE live_sessions SET failure_code='no_audio', failed_at=now() "
          "WHERE call_id=:c", c=sid)
    assert open_for(worker, live_cfg, sid, google) == "not_permitted"
    assert google.connections == 0 or len(google.setups) == 1  # only the permitted one
    assert len(google.setups) == 1


def test_the_database_refuses_a_session_for_a_private_call(
        api: TestClient, db: Database, worker: Worker) -> None:  # noqa: F811
    private = start(api, person(db, privileged=True)).json()["sessionId"]
    with pytest.raises(Exception, match="may not be transcribed"):
        query(db.worker, "INSERT INTO transcription_streams(call_id, prison_id, channel, "
              "provider, model_name, first_ms, reserved_ms) VALUES "
              f"('{private}', 'prison-a', 'inmate', 'google', 'm', 0, 1000)")
    with pytest.raises(Exception, match="permission denied"):
        query(db.api, "INSERT INTO transcription_streams(call_id, prison_id, channel, "
              "provider, model_name, first_ms, reserved_ms) VALUES "
              f"('{private}', 'prison-a', 'inmate', 'google', 'm', 0, 1000)")


def test_the_daily_budget_stops_sending(api: TestClient, db: Database,  # noqa: F811
                                        rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
                                        worker: Worker, google: FakeGoogle  # noqa: F811
                                        ) -> None:
    sid = capturing(api, db, rooms, worker)
    cfg = gemini_cfg(live_cfg, live_daily_audio_minutes=1.5 / 60)  # 1.5 seconds
    sink, _ = call_through_google(worker, google, cfg, sid, {"inmate": tone(440, 4000)})
    assert sink.gaps[-1][3] == "budget_exhausted" and sink.gaps[-1][2] == 4000
    sent = sum(len(p) for s in google.pieces for p in s) // 32
    assert sent <= 1500
    assert query(db.owner, "SELECT sum(reserved_ms) FROM transcription_streams") == [(1500,)]
    assert open_for(worker, cfg, sid, google) == "budget_exhausted"


def test_a_line_is_stored_once_however_often_it_is_written(
        api: TestClient, db: Database, rooms: FakeRooms,  # noqa: F811
        worker: Worker) -> None:  # noqa: F811
    sid = capturing(api, db, rooms, worker)

    async def go() -> None:
        stream = await worker.repo.open_stream(UUID(sid), "inmate", "google", "m", 0, 60_000)
        for _ in range(3):
            await worker.repo.add_segment(UUID(sid), "inmate", 0, 500, "hello", "en-IN",
                                          "google", "m", "estimated", stream, 0)

    worker.do(go())
    assert lines(db) == [("inmate", 0, 500, "hello", "estimated")]
    assert query(db.owner, "SELECT finals FROM transcription_streams") == [(1,)]
    assert query(db.owner, "SELECT count(*) FROM live_events WHERE type='transcript.final'"
                 ) == [(1,)]


def test_errors_are_classified_without_their_text() -> None:
    from google.genai import errors

    def api_error(code: int, reason: str) -> errors.APIError:
        return errors.APIError(code, {"message": reason, "status": ""}, None)

    assert classify(api_error(1008, "API key not valid"))[0] == "auth"
    assert classify(api_error(429, "x"))[0] == "rate"
    assert classify(api_error(1011, "RESOURCE_EXHAUSTED"))[0] == "rate"
    assert classify(api_error(1011, "Internal error"))[0] == "transient"
    assert classify(api_error(1008, "Operation is not implemented"))[0] == "refused"
    assert classify(TimeoutError())[1] == "transient:TimeoutError"


def test_gemini_is_off_unless_asked_for(live_cfg: Settings) -> None:  # noqa: F811
    assert not gemini_configured(live_cfg)
    assert not gemini_configured(live_cfg.model_copy(update={"gemini_live_enabled": True}))
    assert gemini_configured(gemini_cfg(live_cfg))


def test_migration_0006_reverses_but_not_over_sent_audio() -> None:
    for scratch in make_database():
        command.upgrade(scratch.alembic(), "0005")
        before = query(scratch.owner, CATALOG)
        command.upgrade(scratch.alembic(), "0006")
        command.downgrade(scratch.alembic(), "0005")
        assert query(scratch.owner, CATALOG) == before
        command.upgrade(scratch.alembic(), "0006")
        one_session(scratch)
        # The gate holds for the owner too: this session has no notices yet.
        with pytest.raises(Exception, match="may not be transcribed"):
            query(scratch.owner, OPEN_ROW, c=ONE)
        query(scratch.owner, "UPDATE live_sessions SET status='active', capture_started_at=now(), "
              "notice_inmate_at=now(), notice_outside_at=now(), capture_confirmed_at=now()")
        query(scratch.owner, OPEN_ROW, c=ONE)
        with pytest.raises(Exception, match="audio has been sent"):
            command.downgrade(scratch.alembic(), "0005")
        assert query(scratch.owner, "SELECT version_num FROM alembic_version") == [("0006",)]


OPEN_ROW = ("INSERT INTO transcription_streams(call_id,prison_id,channel,provider,model_name,"
            "first_ms,reserved_ms) VALUES (:c,'p','inmate','google','m',0,0)")
