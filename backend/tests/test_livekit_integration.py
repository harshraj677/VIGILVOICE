"""REAL LiveKit server, REAL WebRTC audio (synthetic tones), real PostgreSQL.

Only the transcriber is FAKE: it measures the audio it is given, so the test can
tell that each side's tone stayed on its own channel. The recording is the real one.

Skipped when LIVEKIT_URL is not set or the server is not running.
"""

import asyncio
import io
import math
import socket
import statistics
import struct
import wave
from collections.abc import Awaitable, Callable
from operator import mul
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from livekit import rtc
from livekit.rtc import ConnectError

from conftest import DEV, LOCAL, ROOT, Database, query
from test_live import person, work
from vigilvoice.api import create_app
from vigilvoice.config import Settings
from vigilvoice.dev_publish import publish, tone
from vigilvoice.live import WorkerLive
from vigilvoice.live_pipeline import RATE, AudioChunk, LiveResult, LiveStream, Output
from vigilvoice.live_worker import Supervisor
from vigilvoice.livekit_service import AGENT, LiveKitRooms, configured


@pytest.fixture
def real(cfg: Settings) -> Settings:
    env = Settings(_env_file=ROOT / ".env")  # type: ignore[call-arg]
    if not configured(env):
        pytest.skip("LiveKit is not configured")
    url = urlsplit(env.livekit_url)
    try:
        socket.create_connection((url.hostname or "", url.port or 7880), 1).close()
    except OSError:
        pytest.skip("the LiveKit server is not running")
    return cfg.model_copy(update={
        "livekit_url": env.livekit_url, "livekit_api_key": env.livekit_api_key,
        "livekit_api_secret": env.livekit_api_secret, "live_chunk_ms": 500})


def pitch_of(samples: tuple[int, ...]) -> int:
    """The pitch of the parts with sound, in Hz, from zero crossings.

    Over a whole chunk, 880 Hz with half of it silent reads 438: the other side's
    tone. That made this test fail now and then without any mixing of the sides.
    """
    width = RATE // 100  # 10 ms
    crossings = length = 0
    for i in range(0, len(samples) - width + 1, width):
        part = samples[i:i + width]
        if min(max(map(abs, part[:width // 2])), max(map(abs, part[width // 2:]))) < 1000:
            continue  # silent, or the sound starts or stops inside it
        crossings += sum((a < 0) != (b < 0) for a, b in zip(part, part[1:]))
        length += width - 1
    return crossings * RATE // (2 * length) if length else 0


def loudest(samples: tuple[int, ...], hz: int) -> float:
    """How loud a tone of this pitch gets, over any 50 ms."""
    width = RATE // 20
    turns = [2 * math.pi * hz * i / RATE for i in range(width)]
    cos, sin = [math.cos(t) for t in turns], [math.sin(t) for t in turns]
    return max(2 / width * math.hypot(sum(map(mul, samples[i:i + width], cos)),
                                      sum(map(mul, samples[i:i + width], sin)))
               for i in range(0, len(samples) - width + 1, width))


def wave_of(hz: int, ms: int, level: int = 8000) -> list[int]:
    return [int(level * math.sin(2 * math.pi * hz * i / RATE)) for i in range(RATE * ms // 1000)]


def test_a_leak_of_a_tenth_for_a_tenth_of_a_second_is_found() -> None:
    own, leak = wave_of(440, 1000), wave_of(880, 100, 800)
    assert loudest(tuple(own), 880) < 50 and loudest(tuple(own), 440) > 7000
    for i, sample in enumerate(leak):
        own[5000 + i] += sample
    assert loudest(tuple(own), 880) > 500


def test_the_pitch_meter_ignores_silence_but_not_the_other_tone() -> None:

    quiet = [0] * (RATE // 8)
    for hz in (440, 880):
        for samples in (wave_of(hz, 250), quiet + wave_of(hz, 125), wave_of(hz, 60) + quiet,
                        wave_of(hz, 60) + quiet + wave_of(hz, 60)):
            assert abs(pitch_of(tuple(samples)) - hz) < hz * 0.15, (hz, len(samples))
    assert pitch_of(tuple(quiet)) == 0


class Measuring:
    """FAKE speech-to-text: writes the measured pitch instead of words."""

    provider, model_name, ready = "fake", "fake-pitch", True

    def __init__(self) -> None:
        self.audio: dict[str, int] = {}

    async def open(self, call_id: str, side: str, start_ms: int) -> LiveStream:
        outer = self

        class Stream:
            expired = cut_off = False

            async def send(self, chunk: AudioChunk) -> list[Output]:
                samples = struct.unpack(f"<{len(chunk.pcm) // 2}h", chunk.pcm)
                if max(map(abs, samples)) < 1000:
                    return []  # silence before the tone
                outer.audio[side] = outer.audio.get(side, 0) + chunk.end_ms - chunk.start_ms
                pitch = pitch_of(samples)
                if not pitch:
                    return []  # less than 10 ms of sound
                return [LiveResult(f"{pitch}", True, chunk.start_ms, chunk.end_ms)]

            async def finish(self) -> list[Output]:
                return []

            async def close(self) -> None:
                pass

        return Stream()


async def until(condition: Callable[[], Awaitable[bool]], tick: Callable[[], Awaitable[None]],
                seconds: float = 20) -> None:
    async with asyncio.timeout(seconds):
        while not await condition():
            await tick()
            await asyncio.sleep(0.3)


def primed(cfg: Settings) -> None:
    """A heartbeat, so that a monitored call may be opened."""
    work(cfg, lambda repo: repo.beat("primer", 20, []))


def test_separate_audio_from_both_sides_reaches_the_pipeline(real: Settings,
                                                             db: Database) -> None:
    fake = Measuring()
    primed(real)
    with TestClient(create_app(real), base_url=LOCAL, client=("127.0.0.1", 5000)) as api:
        sid = api.post("/v1/live-sessions", json=person(db), headers=DEV).json()["sessionId"]
        tokens = {side: api.post(f"/v1/live-sessions/{sid}/tokens", json={"role": side},
                                 headers=DEV).json() for side in ("inmate", "outside")}
        for side in ("inmate", "outside"):
            api.post(f"/v1/live-sessions/{sid}/notice", json={"side": side}, headers=DEV)

        async def call(repo: WorkerLive) -> set[str]:
            rooms = LiveKitRooms(real)
            supervisor = Supervisor(real, repo, rooms, fake)
            talking = [asyncio.create_task(publish(t["url"], t["token"], tone(hz)))
                       for t, hz in ((tokens["inmate"], 440), (tokens["outside"], 880))]
            present: set[str] = set()

            async def heard() -> bool:
                present.update(await rooms.identities(sid) or ())
                for task in talking:
                    if task.done():
                        task.result()  # show why it stopped
                return min(fake.audio.get("inmate", 0), fake.audio.get("outside", 0)) >= 3000

            try:
                await until(heard, supervisor.tick)
                talking[0].cancel()  # the inmate's device drops

                async def left() -> bool:
                    return await rooms.identities(sid) is not None and "inmate" not in (
                        await rooms.identities(sid) or set())

                await until(left, supervisor.tick)
                await supervisor.tick()
                before = fake.audio["inmate"]
                await asyncio.sleep(1)  # shorter than SLACK_MS would be taken for jitter
                token = await asyncio.to_thread(
                    lambda: api.post(f"/v1/live-sessions/{sid}/tokens",
                                     json={"role": "inmate"}, headers=DEV).json())
                talking[0] = asyncio.create_task(
                    publish(token["url"], token["token"], tone(440)))

                async def back() -> bool:
                    return fake.audio["inmate"] >= before + 1500

                await until(back, supervisor.tick)

                await asyncio.to_thread(
                    api.post, f"/v1/live-sessions/{sid}/end", headers=DEV)

                async def ended() -> bool:
                    return not supervisor.running and not await repo.open_sessions()

                await until(ended, supervisor.tick)
                assert await rooms.identities(sid) is None
                # An unexpired token cannot bring the room back.
                with pytest.raises(ConnectError):
                    await publish(token["url"], token["token"], tone(440), seconds=1)
                assert await rooms.identities(sid) is None
            finally:
                for task in talking:
                    task.cancel()
                await asyncio.gather(*talking, return_exceptions=True)
                await rooms.close()
            return present

        present = work(real, call)
        body = api.get(f"/v1/live-sessions/{sid}", headers=DEV).json()
        audio = api.get(f"/v1/recordings/{sid}/audio", headers=DEV)
        check = api.get(f"/v1/recordings/{sid}/integrity", headers=DEV).json()

    assert AGENT in present
    assert body["status"] == "ended"
    assert {p["side"]: p["joins"] for p in body["participants"]} == {"inmate": 2, "outside": 1}
    assert sorted(t["side"] for t in body["tracks"]) == ["inmate", "inmate", "outside"]
    assert all(t["audioMs"] > 1000 and t["invalidFrames"] == 0 for t in body["tracks"]), body["tracks"]
    # The dropped device's track closed then, not at the end of the call.
    first, second = [t for t in body["tracks"] if t["side"] == "inmate"]
    assert first["endedMs"] <= second["startedMs"] + 200, body["tracks"]
    # Each channel carries its own tone and only that one.
    for channel, hz in (("inmate", 440), ("outside", 880)):
        pitches = [int(r[0]) for r in query(
            db.owner, "SELECT text FROM transcript_segments WHERE channel = :c", c=channel)]
        other = 1320 - hz
        assert pitches and not [p for p in pitches if abs(p - other) < other * 0.15], (
            channel, pitches)
        assert abs(statistics.median(pitches) - hz) < hz * 0.15, (channel, pitches)

    # So does the recording: the inmate left, the outside party right.
    assert body["recorded"] is True and audio.status_code == 200 and check["intact"] is True
    with wave.open(io.BytesIO(audio.content), "rb") as w:
        assert (w.getnchannels(), w.getframerate(), w.getsampwidth()) == (2, RATE, 2)
        both = struct.unpack(f"<{w.getnframes() * 2}h", w.readframes(w.getnframes()))
    for channel, hz in (("inmate", 440), ("outside", 880)):
        samples = both[0 if channel == "inmate" else 1::2]
        # Not by pitch for each half-second: with only 10 ms of sound in one, at the edge
        # of a dropout, a single zero crossing moves that by 50 Hz. This is stricter: the
        # own tone is about 9000 loud, and 32 calls gave at most 254 of the other.
        heard = [p for i in range(0, len(samples), RATE // 2)
                 if (p := pitch_of(samples[i:i + RATE // 2]))]
        assert len(heard) >= 6 and abs(statistics.median(heard) - hz) < hz * 0.15, (channel, heard)
        assert loudest(samples, hz) > 7000, channel
        assert loudest(samples, 1320 - hz) < 500, channel
        # A line's time is its place in the file: what was measured live is found there.
        rows = query(db.owner, "SELECT text, start_time_ms, end_time_ms FROM transcript_segments "
                     "WHERE channel = :c", c=channel)
        for text, start, end in rows:
            assert pitch_of(samples[start * RATE // 1000:end * RATE // 1000]) == int(text)
    # While the inmate's device was gone, only that side is silent.
    middle = (first["endedMs"] + second["startedMs"]) // 2 * RATE // 1000
    assert not any(both[0::2][middle - 80:middle + 80])
    assert any(both[1::2][middle - 80:middle + 80])


class Gated(Measuring):
    """FAKE speech-to-text behind the REAL gate: a session needs the database's leave."""

    def __init__(self, repo: WorkerLive) -> None:
        super().__init__()
        self.repo = repo

    async def open(self, call_id: str, side: str, start_ms: int) -> LiveStream:
        await self.repo.open_stream(UUID(call_id), side, "fake", "fake-pitch", start_ms, 600_000)
        return await super().open(call_id, side, start_ms)


def test_words_spoken_before_the_next_look_are_still_transcribed(real: Settings,
                                                                 db: Database) -> None:
    """Both parties already talk when the worker joins, and its next look is seconds away.
    The gate used to be opened by that look: too late, and the whole call was refused."""
    primed(real)
    with TestClient(create_app(real), base_url=LOCAL, client=("127.0.0.1", 5000)) as api:
        _, tokens = monitored_call(api, db)

        async def call(repo: WorkerLive) -> dict[str, int]:
            rooms, fake = LiveKitRooms(real), Gated(repo)
            supervisor = Supervisor(real, repo, rooms, fake)
            talking = [asyncio.create_task(publish(t["url"], t["token"], tone(hz)))
                       for t, hz in ((tokens["inmate"], 440), (tokens["outside"], 880))]
            try:
                await asyncio.sleep(2)  # both are talking
                await supervisor.tick()
                assert len(supervisor.running) == 1
                await asyncio.sleep(4)  # and nobody looks
                heard = dict(fake.audio)
                await supervisor.shutdown()
                return heard
            finally:
                for task in talking:
                    task.cancel()
                await asyncio.gather(*talking, return_exceptions=True)
                await rooms.close()

        heard = work(real, call)
    assert min(heard.get("inmate", 0), heard.get("outside", 0)) >= 1000, heard
    refused = query(db.owner, "SELECT payload->>'reason' FROM live_events "
                    "WHERE type = 'transcript.gap' AND payload->>'reason' = 'not_permitted'")
    assert refused == []
    assert query(db.owner, "SELECT count(DISTINCT channel) FROM transcription_streams") == [(2,)]


def test_a_private_call_is_never_joined(real: Settings, db: Database) -> None:
    with TestClient(create_app(real), base_url=LOCAL, client=("127.0.0.1", 5000)) as api:
        sid = api.post("/v1/live-sessions", json=person(db, privileged=True),
                       headers=DEV).json()["sessionId"]
        token = api.post(f"/v1/live-sessions/{sid}/tokens", json={"role": "inmate"},
                         headers=DEV).json()

        async def call(repo: WorkerLive) -> set[str]:
            rooms = LiveKitRooms(real)
            supervisor = Supervisor(real, repo, rooms, Measuring())
            talking = asyncio.create_task(publish(token["url"], token["token"], tone(440),
                                                  seconds=4))
            seen: set[str] = set()
            try:
                while not talking.done():
                    await supervisor.tick()
                    assert not supervisor.running
                    seen.update(await rooms.identities(sid) or ())
                    await asyncio.sleep(0.3)
                talking.result()
            finally:
                await rooms.delete(sid)
                await rooms.close()
            return seen

        assert work(real, call) == {"inmate"}
    assert query(db.owner, "SELECT capture_started_at FROM live_sessions") == [(None,)]
    assert query(db.owner, "SELECT 1 FROM transcripts") == []
    assert query(db.owner, "SELECT audio_key FROM calls") == [(None,)]
    assert not list(real.audio_storage_path.glob("originals/*"))


def monitored_call(api: TestClient, db: Database) -> tuple[str, dict[str, Any]]:
    """Created, with both notices recorded, and a token for each party."""
    sid = api.post("/v1/live-sessions", json=person(db), headers=DEV).json()["sessionId"]
    tokens = {side: api.post(f"/v1/live-sessions/{sid}/tokens", json={"role": side},
                             headers=DEV).json() for side in ("inmate", "outside")}
    for side in ("inmate", "outside"):
        api.post(f"/v1/live-sessions/{sid}/notice", json={"side": side}, headers=DEV)
    return sid, tokens


async def join_without_sound(url: str, token: str, muted: bool) -> None:
    """In the room with no microphone track, or with a muted one."""
    room = rtc.Room()
    await room.connect(url, token)
    try:
        if muted:
            source = rtc.AudioSource(48_000, 1)
            track = rtc.LocalAudioTrack.create_audio_track("microphone", source)
            await room.local_participant.publish_track(
                track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE))
            track.mute()
        await asyncio.sleep(60)
    finally:
        await room.disconnect()


@pytest.mark.parametrize("muted", [False, True], ids=["no-track", "muted"])
def test_a_party_without_audio_ends_the_call(real: Settings, db: Database,
                                             muted: bool) -> None:
    cfg = real.model_copy(update={"audio_warn_s": 1, "audio_timeout_s": 4})
    primed(cfg)
    with TestClient(create_app(cfg), base_url=LOCAL, client=("127.0.0.1", 5000)) as api:
        sid, tokens = monitored_call(api, db)

        async def call(repo: WorkerLive) -> None:
            rooms = LiveKitRooms(cfg)
            supervisor = Supervisor(cfg, repo, rooms, Measuring())
            talking = [asyncio.create_task(publish(tokens["inmate"]["url"],
                                                   tokens["inmate"]["token"], tone(440))),
                       asyncio.create_task(join_without_sound(
                           tokens["outside"]["url"], tokens["outside"]["token"], muted))]

            async def ended() -> bool:
                return not await repo.open_sessions()

            try:
                await until(ended, supervisor.tick)
                assert await rooms.identities(sid) is None
            finally:
                for task in talking:
                    task.cancel()
                await asyncio.gather(*talking, return_exceptions=True)
                await supervisor.shutdown()
                await rooms.close()

        work(cfg, call)
        body = api.get(f"/v1/live-sessions/{sid}", headers=DEV).json()
    assert (body["status"], body["failure"], body["monitoring"]) == ("ended", "no_audio", "failed")


def test_a_crashed_worker_has_its_real_room_closed_by_the_api(real: Settings,
                                                              db: Database) -> None:
    cfg = real.model_copy(update={"worker_stale_s": 3, "watchdog_s": 0.5})
    with TestClient(create_app(cfg), base_url=LOCAL, client=("127.0.0.1", 5000)) as api:

        async def call(repo: WorkerLive) -> str:
            rooms = LiveKitRooms(cfg)
            supervisor = Supervisor(cfg, repo, rooms, Measuring())
            await supervisor.beat()
            beats = asyncio.create_task(supervisor._heartbeats())  # as in a running worker
            sid, tokens = await asyncio.to_thread(monitored_call, api, db)
            talking = [asyncio.create_task(publish(t["url"], t["token"], tone(440)))
                       for t in tokens.values()]

            async def monitored() -> bool:
                body = await asyncio.to_thread(
                    lambda: api.get(f"/v1/live-sessions/{sid}", headers=DEV).json())
                assert body["failure"] is None, body  # fail at once, not by timing out
                return bool(body["monitoring"] == "monitored")

            try:
                await until(monitored, supervisor.tick)
                # The worker dies: its connection goes and it writes nothing more.
                beats.cancel()
                for _, ingesting in supervisor.running.values():
                    ingesting.cancel()
                    await asyncio.gather(ingesting, return_exceptions=True)

                async def room_closed() -> bool:
                    return await rooms.identities(sid) is None

                async def nothing() -> None:
                    pass

                await until(room_closed, nothing)  # by the API's watchdog alone
                async with asyncio.timeout(10):  # both parties are cut off
                    assert await asyncio.gather(*talking) == [False, False]
            finally:
                beats.cancel()
                for task in talking:
                    task.cancel()
                await asyncio.gather(*talking, beats, return_exceptions=True)
                await rooms.close()
            return sid

        sid = work(cfg, call)
        body = api.get(f"/v1/live-sessions/{sid}", headers=DEV).json()
    assert (body["status"], body["failure"]) == ("ending", "worker_lost")
