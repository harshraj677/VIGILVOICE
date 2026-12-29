"""The recording of a live call: the file itself, then how the worker stores it.

The worker and its database are real; the call is a fake that writes invented tones
where LiveKit's tracks would. Real tracks are in test_livekit_integration.py.
"""

import asyncio
import hashlib
import os
import struct
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from alembic import command

from conftest import DEV, Database, make_database, query
from test_gemini_live import silence, tone
from test_live import (CATALOG, FakeIngest, FakeRooms, Worker, api, capturing, live_cfg,  # noqa: F401
                       make_worker, person, post, ready, rooms, start, state, watch, worker)
from vigilvoice import live_recording, live_worker
from vigilvoice.cleanup import remove, report, survey
from vigilvoice.config import Settings
from vigilvoice.errors import ApiError
from vigilvoice.live_recording import LiveRecorder, Recording, complete, header
from vigilvoice.live_worker import audio_store
from vigilvoice.storage import LocalAudioStore

CALL = UUID("00000000-0000-0000-0000-00000000abcd")


def sides(path: Path) -> tuple[bytes, bytes]:
    """Left and right, read by the standard library's own WAV reader."""
    with wave.open(str(path), "rb") as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (2, 2, 16_000)
        both = w.readframes(w.getnframes())
        assert len(both) == w.getnframes() * 4  # the header tells the truth
    samples = struct.unpack(f"<{len(both) // 2}h", both)
    return tuple(struct.pack(f"<{len(s)}h", *s)  # type: ignore[return-value]
                 for s in (samples[0::2], samples[1::2]))


def ms(pcm: bytes, start: int, end: int) -> bytes:
    return pcm[start * 32:end * 32]


def record(store: LocalAudioStore, frames: list[tuple[str, int, bytes]]) -> None:
    async def go() -> None:
        recorder = LiveRecorder(store, CALL)
        await recorder.open()
        task = asyncio.create_task(recorder.run())
        for side, at, pcm in frames:
            recorder.write(side, at, pcm)
            await asyncio.sleep(0)
        recorder.stop.set()
        await task

    asyncio.run(go())


@pytest.fixture
def store(tmp_path: Path) -> LocalAudioStore:
    return LocalAudioStore(tmp_path / "audio", 100, 100)


# The file

def test_each_side_keeps_its_channel_and_its_place_in_time(store: LocalAudioStore) -> None:
    inmate, outside = tone(440, 300), tone(880, 200)
    record(store, [("inmate", 1000, inmate), ("outside", 1100, outside),
                   ("inmate", 1300, inmate), ("outside", 100, outside)])  # the last one late
    done = complete(store, CALL)
    assert done is not None and done.duration_ms == 1600
    path = store.path(done.key)
    left, right = sides(path)
    assert ms(left, 1000, 1600) == inmate + inmate and ms(left, 0, 1000) == silence(1000)
    assert ms(right, 1100, 1300) == outside and ms(right, 100, 300) == outside
    assert ms(right, 300, 1100) == silence(800) and ms(right, 1300, 1600) == silence(300)
    assert done.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert not os.access(path, os.W_OK) and path.name == str(CALL)
    assert [p.name for p in path.parent.iterdir()] == [str(CALL)]
    assert complete(store, CALL) == done  # again, as after a crash before the record


def test_a_file_left_by_a_crash_is_completed(store: LocalAudioStore) -> None:
    record(store, [("inmate", 0, tone(440, 500))])
    growing = store.path(f"originals/{CALL}.live")
    with growing.open("ab") as f:
        f.write(b"\x01\x02\x03")  # it died in the middle of a sample
    done = complete(store, CALL)
    assert done is not None and done.duration_ms == 500
    assert sides(store.path(done.key))[0] == tone(440, 500)


def test_no_audio_leaves_no_file_and_a_recording_is_never_replaced(
        store: LocalAudioStore) -> None:
    record(store, [])
    assert complete(store, CALL) is None and not any((store.root / "originals").iterdir())
    record(store, [("inmate", 0, tone(440, 100))])
    first = complete(store, CALL)
    record(store, [("inmate", 0, tone(880, 100))])
    with pytest.raises(FileExistsError):
        complete(store, CALL)
    assert first is not None and store.sha256(first.key) == first.sha256


def test_a_full_disk_and_a_failed_write_are_not_passed_over(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def refused() -> None:
        recorder = LiveRecorder(LocalAudioStore(tmp_path, 0, 0), CALL)
        with pytest.raises(ApiError):
            await recorder.open()
        assert recorder.failed

    asyncio.run(refused())

    def no_space(*_: Any) -> None:
        raise OSError(28, "No space left on device")

    async def stopped() -> None:
        recorder = LiveRecorder(LocalAudioStore(tmp_path, 100, 100), CALL)
        await recorder.open()
        monkeypatch.setattr(LiveRecorder, "_put", staticmethod(no_space))
        with pytest.raises(OSError):
            await recorder.run()
        assert recorder.failed

    asyncio.run(stopped())


# The worker

class Tones(FakeIngest):
    """Two tones, the inmate's from 0 s and the outside party's from 0.5 s."""

    store: LocalAudioStore

    def __init__(self, live: Any) -> None:
        super().__init__(live)
        self.recorder = LiveRecorder(self.store, live.call_id)

    async def run(self) -> None:
        await self.recorder.open()
        self.joined = True
        task = asyncio.create_task(self.recorder.run())
        self.recorder.write("inmate", 0, tone(440, 1000))
        self.recorder.write("outside", 500, tone(880, 1000))
        try:
            await self.stop.wait()
        finally:
            self.recorder.stop.set()
            await asyncio.gather(task, return_exceptions=True)
            self.recording_failed = self.recorder.failed


@pytest.fixture
def recording(make_worker: Callable[..., Worker], live_cfg: Settings) -> Worker:  # noqa: F811
    Tones.store = audio_store(live_cfg)
    w = make_worker(Tones)
    w.tick()
    return w


def stored(db: Database, sid: str) -> tuple[str | None, str | None]:
    [row] = query(db.owner, "SELECT audio_key, audio_sha256 FROM calls WHERE id=:c", c=sid)
    return row[0], row[1]


def details(db: Database, action: str) -> list[dict[str, Any]]:
    return [r[0] for r in query(db.owner, "SELECT detail FROM audit_log WHERE action=:a "
                                "ORDER BY seq", a=action)]


def recorded_call(api: TestClient, db: Database, rooms: FakeRooms,  # noqa: F811
                  worker: Worker) -> str:  # noqa: F811
    sid = capturing(api, db, rooms, worker)
    assert post(api, sid, "end").status_code == 200
    worker.tick()
    return sid


def test_an_ended_call_has_its_recording_stored_and_played(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        recording: Worker) -> None:
    sid = capturing(api, db, rooms, recording)
    assert state(api, sid)["recorded"] is False and stored(db, sid) == (None, None)
    assert api.get(f"/v1/recordings/{sid}/audio", headers=DEV).json()["code"] == "no_audio"
    assert post(api, sid, "end").status_code == 200
    recording.tick()
    key, sha256 = stored(db, sid)
    assert key == f"originals/{sid}" and state(api, sid)["recorded"] is True
    answer = api.get(f"/v1/recordings/{sid}/audio", headers=DEV)
    assert answer.status_code == 200 and answer.headers["content-type"] == "audio/wav"
    assert hashlib.sha256(answer.content).hexdigest() == sha256
    left, right = sides(audio_store(live_cfg).path(key))
    assert ms(left, 0, 1000) == tone(440, 1000) and ms(right, 500, 1500) == tone(880, 1000)
    # The hash is in the audit chain as well, and the end of the call says it is recorded.
    assert details(db, "live_recording_stored") == [
        {"sha256": sha256, "durationMs": 1500, "cutShort": False}]
    assert details(db, "live_session_ended")[-1]["recorded"] is True
    assert query(db.owner, "SELECT payload->'recorded' FROM live_events "
                 "WHERE type='session.ended'") == [(True,)]


def test_another_prison_cannot_play_or_check_it(
        api: TestClient, db: Database, rooms: FakeRooms, recording: Worker) -> None:  # noqa: F811
    sid = recorded_call(api, db, rooms, recording)
    for what in ("audio", "integrity"):
        for staff, status in (("MON-B", 404), ("AUD-A", 403), ("OFF-A", 401)):
            answer = api.get(f"/v1/recordings/{sid}/{what}", headers={"x-dev-officer": staff})
            assert answer.status_code == status, (what, staff, answer.text)
    assert details(db, "recording_audio_read") == []
    assert details(db, "recording_integrity_checked") == []


def test_a_crashed_workers_recording_is_completed_by_the_next(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        recording: Worker, make_worker: Callable[..., Worker]) -> None:  # noqa: F811
    sid = capturing(api, db, rooms, recording)
    recording.do(asyncio.sleep(0.1))
    recording.crash()
    originals = live_cfg.audio_storage_path / "originals"
    assert [p.name for p in originals.iterdir()] == [f"{sid}.live"]
    query(db.owner, "UPDATE live_sessions SET lease_until = now() - interval '1 minute'")
    query(db.owner, "UPDATE live_workers SET heartbeat_at = now() - interval '1 hour'")
    watch(live_cfg, rooms)  # the API notices and closes the room
    assert state(api, sid)["failure"] == "worker_lost" and stored(db, sid) == (None, None)
    later = make_worker()
    later.tick()
    key, sha256 = stored(db, sid)
    assert key and state(api, sid)["status"] == "ended"
    assert audio_store(live_cfg).sha256(key) == sha256
    assert ms(sides(originals / sid)[0], 0, 1000) == tone(440, 1000)


def test_a_recording_that_fails_ends_the_call(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        make_worker: Callable[..., Worker]) -> None:  # noqa: F811
    class Full(FakeIngest):
        async def run(self) -> None:
            self.recording_failed = True
            raise OSError(28, "No space left on device")

    w = make_worker(Full)
    w.tick()
    sid = capturing(api, db, rooms, w)
    w.tick(2)
    now = state(api, sid)
    assert (now["failure"], now["status"], now["recorded"]) == ("recording_failed", "ended", False)
    assert sid not in rooms.rooms  # nobody goes on talking unrecorded


def test_a_recording_cut_short_at_the_end_says_so(
        api: TestClient, db: Database, rooms: FakeRooms, recording: Worker,  # noqa: F811
        monkeypatch: pytest.MonkeyPatch) -> None:
    sid = capturing(api, db, rooms, recording)
    recording.do(asyncio.sleep(0.1))  # what has come so far is written

    def no_space(*_: Any) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(LiveRecorder, "_put", staticmethod(no_space))
    assert post(api, sid, "end").status_code == 200
    recording.tick()
    assert details(db, "live_recording_stored")[0]["cutShort"] is True
    assert query(db.owner, "SELECT payload->>'code' FROM live_events "
                 "WHERE type='session.error'") == [("recording_cut_short",)]


def test_a_recording_that_cannot_be_completed_does_not_keep_the_call_open(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        recording: Worker, monkeypatch: pytest.MonkeyPatch) -> None:
    sid = capturing(api, db, rooms, recording)
    tries: list[UUID] = []

    def locked(_: LocalAudioStore, call_id: UUID) -> Recording | None:
        tries.append(call_id)
        raise PermissionError("open in another program")

    monkeypatch.setattr(live_worker, "complete", locked)
    post(api, sid, "end")
    recording.tick(3)
    assert state(api, sid)["status"] == "ending" and len(tries) == 3  # it tries again
    monkeypatch.setattr(live_worker, "STORE_TRIES", 4)
    recording.tick()
    now = state(api, sid)
    assert now["status"] == "ended" and now["recorded"] is False
    assert query(db.owner, "SELECT payload->>'code' FROM live_events "
                 "WHERE type='session.error'") == [("recording_not_stored",)]
    assert (live_cfg.audio_storage_path / "originals" / f"{sid}.live").exists()


def test_a_private_call_has_no_recording_and_cannot_be_given_one(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        recording: Worker) -> None:
    sid = start(api, person(db, privileged=True)).json()["sessionId"]
    rooms.rooms[sid] = {"inmate", "outside"}
    recording.tick(3)
    assert not recording.sup.running
    assert not list((live_cfg.audio_storage_path).glob("originals/*"))
    with pytest.raises(Exception, match="only a monitored live call"):
        query(db.worker, "UPDATE calls SET audio_key='originals/' || id, audio_sha256=:h", h="a" * 64)


def test_a_stored_recording_cannot_be_changed_by_anyone(
        api: TestClient, db: Database, rooms: FakeRooms, recording: Worker) -> None:  # noqa: F811
    sid = capturing(api, db, rooms, recording)
    for wrong in ("audio_key='elsewhere', audio_sha256=repeat('a', 64)",
                  "audio_key='originals/' || id, audio_sha256='short'",
                  "audio_key='originals/' || id", "audio_sha256=repeat('a', 64)"):
        with pytest.raises(Exception, match="needs its own key and a SHA-256"):
            query(db.worker, f"UPDATE calls SET {wrong}")
    post(api, sid, "end")
    recording.tick()
    for role in (db.worker, db.owner):
        with pytest.raises(Exception, match="stored recording cannot be changed"):
            query(role, "UPDATE calls SET audio_sha256=repeat('b', 64)")
    with pytest.raises(Exception, match="permission denied"):
        query(db.api, "UPDATE calls SET audio_sha256=repeat('b', 64)")


def test_a_full_disk_refuses_a_monitored_call_but_not_a_private_one(
        api: TestClient, db: Database, rooms: FakeRooms, worker: Worker) -> None:  # noqa: F811
    api.app.state.uploads.store.stop_percent = 0  # type: ignore[attr-defined]
    refused = start(api, person(db))
    assert refused.status_code == 503 and refused.json()["code"] == "storage_full"
    assert rooms.rooms == {} and details(db, "live_session_refused") == [
        {"reason": "storage_full"}]
    assert api.get("/v1/live/health", headers=DEV).json()["storageFull"] is True
    assert start(api, person(db, privileged=True)).status_code == 201


# Integrity

def test_the_integrity_check_finds_a_changed_and_a_missing_file(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        recording: Worker) -> None:
    sid = recorded_call(api, db, rooms, recording)
    path = live_cfg.audio_storage_path / "originals" / sid

    def check() -> dict[str, Any]:
        answer = api.get(f"/v1/recordings/{sid}/integrity", headers=DEV)
        assert answer.status_code == 200, answer.text
        body: dict[str, Any] = answer.json()
        return body

    good = check()
    assert good["intact"] is True and good["problem"] is None
    assert good["storedSha256"] == good["computedSha256"] == stored(db, sid)[1]
    os.chmod(path, 0o600)
    content = bytearray(path.read_bytes())
    content[5000] ^= 1  # one bit
    path.write_bytes(content)
    bad = check()
    assert bad["intact"] is False and bad["problem"] == "changed"
    assert bad["storedSha256"] == good["storedSha256"] != bad["computedSha256"]
    path.unlink()
    assert check()["problem"] == "missing"
    assert [d["problem"] for d in details(db, "recording_integrity_checked")] == [
        None, "changed", "missing"]


# Cleanup

def test_cleanup_never_removes_what_may_be_the_only_copy_of_a_call(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,  # noqa: F811
        recording: Worker) -> None:
    sid = capturing(api, db, rooms, recording)
    recording.do(asyncio.sleep(0.05))
    originals = live_cfg.audio_storage_path / "originals"
    (originals / str(uuid4())).write_bytes(b"used by no call")
    other = capturing(api, db, rooms, recording)
    recording.crash()
    os.replace(originals / f"{other}.live", originals / other)  # died before the record
    for path in originals.iterdir():
        os.utime(path, (1, 1))

    async def go() -> str:
        sessions = recording.repo.sessions
        found = await survey(live_cfg, sessions, 24, live_cfg.audio_storage_path)
        assert await remove(sessions, found) == 1
        return report(found)

    text = recording.do(go())
    assert "live recordings never completed (left alone): 2" in text
    assert "originals no call uses: 1" in text
    assert sorted(p.name for p in originals.iterdir()) == sorted([f"{sid}.live", other])


# The migration

def test_migration_0011_reverses() -> None:
    for scratch in make_database():
        command.upgrade(scratch.alembic(), "0010")
        before = query(scratch.owner, CATALOG)
        command.upgrade(scratch.alembic(), "0011")
        after = query(scratch.owner, CATALOG)
        assert after != before
        command.downgrade(scratch.alembic(), "0010")
        assert query(scratch.owner, CATALOG) == before
        command.upgrade(scratch.alembic(), "0011")
        assert query(scratch.owner, CATALOG) == after


def test_the_header_is_a_standard_one() -> None:
    assert len(header(0)) == live_recording.HEADER_BYTES and header(8)[4:8] == b"\x2c\0\0\0"
