"""Module 08: recordings encrypted on disk. All audio is invented tones and random bytes."""

import asyncio
import base64
import hashlib
import io
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from conftest import DEV, LOCAL, ROOT, Database, query, send
from fastapi.testclient import TestClient
from test_gemini_live import tone
from test_live_recording import record, sides
from test_processing import FFMPEG, Recorder, tone_wav

from vigilvoice.api import create_app
from vigilvoice.config import Settings
from vigilvoice.db import make_engine, make_sessions
from vigilvoice.live_recording import complete
from vigilvoice.queue import FileJobQueue
from vigilvoice.recording_crypto import (HEADER, KEY_BYTES, MAGIC, PIECE, TAG, Damaged,
                                         KeyProblem, KeyRing, Opened, Sealer, is_sealed,
                                         new_key_file)
from vigilvoice.records import WorkerCalls
from vigilvoice.storage import LocalAudioStore, audio_store
from vigilvoice.transcripts import WorkerTranscripts
from vigilvoice.upload_worker import Worker, limits

RING = KeyRing.of(b"k" * KEY_BYTES)
NAME = "originals/one"


def seal(data: bytes, name: str = NAME, ring: KeyRing = RING, cut: int = 9999) -> bytes:
    out = io.BytesIO()
    sealer = Sealer(out, name, ring)
    for i in range(0, len(data), cut):
        sealer.write(data[i:i + cut])
    sealer.finish()
    return out.getvalue()


def unseal(tmp: Path, sealed: bytes, name: str = NAME, ring: KeyRing = RING) -> bytes:
    path = tmp / uuid4().hex
    path.write_bytes(sealed)
    with path.open("rb") as f:
        return b"".join(Opened(f, name, ring).read())


# ---- The format ----

@pytest.mark.parametrize("size", [0, 1, PIECE - 1, PIECE, PIECE + 1, 3 * PIECE, 3 * PIECE + 77])
def test_what_goes_in_comes_out(tmp_path: Path, size: int) -> None:
    data = secrets.token_bytes(size)
    sealed = seal(data)
    assert unseal(tmp_path, sealed) == data
    assert size < 16 or data[:16] not in sealed
    path = tmp_path / "f"
    path.write_bytes(sealed)
    with path.open("rb") as f:
        opened = Opened(f, NAME, RING)
        assert opened.size == size
        for start, end in ((0, 16), (5, 5), (size // 2, size), (PIECE - 3, PIECE + 3),
                           (size - 1, size + 100), (2 * PIECE, 2 * PIECE + 1)):
            if start >= 0:
                assert b"".join(opened.read(start, end)) == data[start:end], (start, end)


def test_the_same_recording_never_looks_the_same_twice() -> None:
    data = b"\0" * (2 * PIECE)
    first, second = seal(data), seal(data)
    assert first[HEADER.size:] != second[HEADER.size:]
    a, b = first[HEADER.size:][:PIECE], first[HEADER.size + PIECE + TAG:][:PIECE]
    assert a != b  # nor two equal pieces of one recording
    nonces = {seal(b"")[len(MAGIC) + 8:len(MAGIC) + 20] for _ in range(500)}
    assert len(nonces) == 500


def test_every_change_is_refused(tmp_path: Path) -> None:
    data = secrets.token_bytes(2 * PIECE + 500)
    sealed = seal(data)
    block = PIECE + TAG
    places = [*range(HEADER.size), HEADER.size, HEADER.size + PIECE, HEADER.size + PIECE + 5,
              HEADER.size + block + 9, len(sealed) - 1]
    for at in places:
        changed = bytearray(sealed)
        changed[at] ^= 1
        with pytest.raises((Damaged, KeyProblem)):
            unseal(tmp_path, bytes(changed))
    body = sealed[HEADER.size:]
    pieces = [body[i:i + block] for i in range(0, len(body), block)]
    head = sealed[:HEADER.size]
    for wrong in ([pieces[1], pieces[0], pieces[2]], pieces[:2], pieces[1:],  # moved, cut
                  [pieces[0], pieces[0], pieces[2]], [*pieces, pieces[2]], []):
        with pytest.raises(Damaged):
            unseal(tmp_path, head + b"".join(wrong))
    for length in (0, 10, HEADER.size, HEADER.size + 5, len(sealed) - 1, len(sealed) - TAG):
        with pytest.raises(Damaged):
            unseal(tmp_path, sealed[:length])


def test_a_recording_cannot_take_the_place_of_another(tmp_path: Path) -> None:
    with pytest.raises(Damaged):
        unseal(tmp_path, seal(b"audio"), name="originals/two")
    with pytest.raises(Damaged):  # nor the header of one with the pieces of another
        unseal(tmp_path, seal(b"one")[:HEADER.size] + seal(b"two")[HEADER.size:])


def test_keys(tmp_path: Path) -> None:
    other = KeyRing.of(b"o" * KEY_BYTES)
    with pytest.raises(KeyProblem):
        unseal(tmp_path, seal(b"audio"), ring=other)
    rotated = KeyRing.of(b"o" * KEY_BYTES, b"k" * KEY_BYTES)
    assert unseal(tmp_path, seal(b"audio"), ring=rotated) == b"audio"  # old ones still open
    assert unseal(tmp_path, seal(b"new", ring=rotated), ring=other) == b"new"  # the first seals
    assert "kkkk" not in repr(RING)
    forged = KeyRing({RING.first: b"z" * KEY_BYTES}, RING.first)  # same name, another key
    with pytest.raises(Damaged):
        unseal(tmp_path, seal(b"audio"), ring=forged)


@pytest.mark.skipif(os.name != "posix", reason="file modes")
def test_the_key_file(tmp_path: Path) -> None:
    path = tmp_path / "recording.key"
    new_key_file(path)
    assert path.stat().st_mode & 0o777 == 0o600 and len(KeyRing.load(path).keys) == 1
    with pytest.raises(FileExistsError):  # a key is never replaced
        new_key_file(path)
    secret = path.read_text().strip()
    link = tmp_path / "link"
    link.symlink_to(path)
    good = secrets.token_bytes(KEY_BYTES)
    contents = {"empty": b"", "short": base64.b64encode(b"short"), "words": b"not base64!",
                "twice": base64.b64encode(good) + b"\n" + base64.b64encode(good)}
    for name, content in contents.items():
        (tmp_path / name).write_bytes(content)
        (tmp_path / name).chmod(0o600)
    for name in ("nothing-here", "link", *contents):
        with pytest.raises(KeyProblem) as e:
            KeyRing.load(tmp_path / name)
        assert secret not in str(e.value)
    path.chmod(0o640)
    with pytest.raises(KeyProblem, match="chmod 600"):
        KeyRing.load(path)


def test_the_command_does_not_print_the_key(tmp_path: Path) -> None:
    path = tmp_path / "k"
    command = [sys.executable, "-m", "vigilvoice.recording_crypto", "new-key", str(path)]
    first = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    again = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    assert first.returncode == 0 and path.read_text().strip() not in first.stdout + first.stderr
    assert again.returncode == 1 and "left alone" in again.stderr


# ---- In the service ----

@pytest.fixture
def key_file(tmp_path: Path) -> Path:
    path = tmp_path / "recording.key"
    new_key_file(path)
    return path


@pytest.fixture
def sealed_cfg(cfg: Settings, key_file: Path) -> Settings:
    return cfg.model_copy(update={"recording_key_file": str(key_file)})


@pytest.fixture
def sealing(sealed_cfg: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(sealed_cfg), base_url=LOCAL, client=("127.0.0.1", 1)) as c:
        yield c


def on_disk(cfg: Settings) -> list[Path]:
    return sorted((cfg.audio_storage_path / "originals").iterdir())


AUDIO = tone_wav([(1.5, True)])


def test_an_upload_is_encrypted_and_plays_as_it_was(sealing: TestClient, sealed_cfg: Settings,
                                                    db: Database) -> None:
    sent = send(sealing, AUDIO)
    call = sent.json()["callId"]
    [path] = on_disk(sealed_cfg)  # and no temporary file is left
    stored = path.read_bytes()
    assert is_sealed(path) and b"RIFF" not in stored and AUDIO[2000:2032] not in stored
    assert query(db.owner, "SELECT audio_sha256 FROM calls") == [
        (hashlib.sha256(AUDIO).hexdigest(),)]
    url = f"/v1/recordings/{call}/audio"
    whole = sealing.get(url, headers=DEV)
    assert whole.content == AUDIO and whole.headers["content-type"] == "audio/wav"
    for header, start, end in (("bytes=0-99", 0, 100), ("bytes=100-", 100, len(AUDIO)),
                               ("bytes=-50", len(AUDIO) - 50, len(AUDIO))):
        part = sealing.get(url, headers={**DEV, "range": header})
        assert part.status_code == 206 and part.content == AUDIO[start:end]
        assert part.headers["content-range"] == f"bytes {start}-{end - 1}/{len(AUDIO)}"
    beyond = sealing.get(url, headers={**DEV, "range": f"bytes={len(AUDIO)}-"})
    assert beyond.status_code == 416
    assert sealing.get(f"/v1/recordings/{call}/integrity", headers=DEV).status_code == 200
    assert sealing.get(url, headers={"x-dev-officer": "MON-B"}).status_code == 404


def test_a_changed_file_is_not_played(sealing: TestClient, sealed_cfg: Settings) -> None:
    call = send(sealing, AUDIO).json()["callId"]
    [path] = on_disk(sealed_cfg)
    path.chmod(0o600)
    damaged = bytearray(path.read_bytes())
    damaged[-1] ^= 1
    path.write_bytes(damaged)
    answer = sealing.get(f"/v1/recordings/{call}/audio", headers=DEV)
    assert (answer.status_code, answer.json()["code"]) == (409, "audio_damaged")
    checked = sealing.get(f"/v1/recordings/{call}/integrity", headers=DEV)
    assert checked.json().get("status", checked.json().get("code")) != "ok"
    assert "intact" not in checked.text or checked.json().get("intact") is False


def test_plain_and_encrypted_recordings_live_side_by_side(cfg: Settings, sealed_cfg: Settings,
                                                          db: Database) -> None:
    with TestClient(create_app(cfg), base_url=LOCAL, client=("127.0.0.1", 1)) as before:
        old = send(before, AUDIO).json()["callId"]
        [plain] = on_disk(cfg)
        assert plain.read_bytes() == AUDIO
    newer = tone_wav([(1, True)])
    with TestClient(create_app(sealed_cfg), base_url=LOCAL, client=("127.0.0.1", 1)) as after:
        new = send(after, newer).json()["callId"]
        for call, audio in ((old, AUDIO), (new, newer)):
            assert after.get(f"/v1/recordings/{call}/audio", headers=DEV).content == audio
        assert plain.read_bytes() == AUDIO  # what was there is left as it is
    with TestClient(create_app(cfg), base_url=LOCAL, client=("127.0.0.1", 1)) as no_key:
        locked = no_key.get(f"/v1/recordings/{new}/audio", headers=DEV)
        assert (locked.status_code, locked.json()["code"]) == (503, "audio_locked")
        assert no_key.get(f"/v1/recordings/{old}/audio", headers=DEV).status_code == 200


def test_a_key_file_that_cannot_be_used_stops_the_start(cfg: Settings, tmp_path: Path) -> None:
    with pytest.raises(KeyProblem):
        create_app(cfg.model_copy(update={"recording_key_file": str(tmp_path / "none")}))


def test_the_worker_opens_it_in_a_folder_that_it_removes(
        sealing: TestClient, sealed_cfg: Settings, db: Database, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch) -> None:
    call = send(sealing, AUDIO).json()["callId"]
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(work))
    heard = Recorder()

    async def once(cfg: Settings) -> list[str]:
        engine = make_engine(cfg.worker_database_url)
        sessions = make_sessions(engine)
        try:
            return [str(o) for o in await Worker(
                cfg.model_copy(update={"ffmpeg_path": FFMPEG}), audio_store(cfg),
                WorkerCalls(sessions), FileJobQueue(cfg.state_path), heard,
                WorkerTranscripts(sessions, limits(cfg))).run_once()]
        finally:
            await engine.dispose()

    no_key = sealed_cfg.model_copy(update={"recording_key_file": ""})
    assert asyncio.run(once(no_key)) == ["blocked"] and heard.seen == []
    assert query(db.owner, "SELECT status FROM calls WHERE id=:c", c=call) != [("failed",)]
    assert asyncio.run(once(sealed_cfg)) == ["done"]
    assert heard.seen[0][2] == pytest.approx(1.5, abs=0.1)
    assert list(work.iterdir()) == []


def test_a_live_call_is_encrypted_when_it_ends(tmp_path: Path) -> None:
    from test_live_recording import CALL
    store = LocalAudioStore(tmp_path / "audio", 100, 100, RING)
    record(store, [("inmate", 0, tone(440, 700))])
    growing = store.path(f"originals/{CALL}.live")
    before = growing.read_bytes()
    done = complete(store, CALL)
    assert done is not None and done.duration_ms == 700 and not growing.exists()
    path = store.path(done.key)
    assert is_sealed(path) and tone(440, 700)[:64] not in path.read_bytes()
    assert complete(store, CALL) == done  # again, as after a crash
    out = tmp_path / "out"
    out.mkdir()
    assert sides(store.readable(done.key, out))[0] == tone(440, 700)
    growing.write_bytes(before)  # a crash before the plain file was removed
    os.utime(growing)
    if complete(store, CALL) != done:
        raise AssertionError("the finished recording changed")
    assert not growing.exists()
    record(store, [("inmate", 0, tone(880, 700))])
    with pytest.raises(FileExistsError):  # another recording does not replace it
        complete(store, CALL)


def test_a_failed_write_leaves_nothing(tmp_path: Path) -> None:
    store = LocalAudioStore(tmp_path / "audio", 100, 100, RING)
    (tmp_path / "audio" / "originals").mkdir(parents=True)

    def pieces() -> Iterator[bytes]:
        yield b"x" * 100_000
        raise OSError(28, "No space left on device")

    with pytest.raises(OSError):
        store.put(NAME, pieces())
    assert list((tmp_path / "audio" / "originals").iterdir()) == []
