"""Module 1: playing a recording, transcribing a failed one again, and cleaning up
files nothing uses. The transcriber is a scripted stand-in: nothing leaves this machine.
"""

import asyncio
import base64
import hashlib
import os
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from conftest import DEV, Database, query, send
from fastapi.testclient import TestClient
from test_processing import tone_wav
from test_transcripts import HELLO, SHORT, Scripted, add_call, work

from vigilvoice.cleanup import remove, report, survey
from vigilvoice.config import Settings
from vigilvoice.db import make_engine, make_sessions
from vigilvoice.queue import FileJobQueue
from vigilvoice.transcribe import RejectedAudio
from vigilvoice.upload_worker import TEMP_PREFIX

SUPERVISOR = {"x-dev-officer": "SUP-A"}
DAY = 24 * 3600


def actions(db: Database, action: str) -> list[Any]:
    return [r[0] for r in query(db.owner, "SELECT detail FROM audit_log WHERE action = :a "
                                          "ORDER BY seq", a=action)]


def uploaded(client: TestClient, audio: bytes = SHORT) -> str:
    answer = send(client, content=audio)
    assert answer.status_code == 202, answer.text
    call_id: str = answer.json()["callId"]
    return call_id


# Playback

def test_a_recording_plays_whole_or_in_ranges_and_each_request_is_audited(
        client: TestClient, db: Database) -> None:
    call_id = uploaded(client)
    whole = client.get(f"/v1/recordings/{call_id}/audio", headers=DEV)
    assert whole.status_code == 200 and whole.content == SHORT
    assert whole.headers["content-type"] == "audio/wav"
    assert whole.headers["accept-ranges"] == "bytes"
    assert whole.headers["cache-control"] == "no-store"
    assert whole.headers["x-content-type-options"] == "nosniff"
    digest = base64.b64encode(hashlib.sha256(SHORT).digest()).decode()
    assert whole.headers["repr-digest"] == f"sha-256=:{digest}:"
    part = client.get(f"/v1/recordings/{call_id}/audio", headers={**DEV, "range": "bytes=4-11"})
    assert part.status_code == 206 and part.content == SHORT[4:12]
    assert part.headers["content-range"] == f"bytes 4-11/{len(SHORT)}"
    assert actions(db, "recording_audio_read") == [{"range": ""}, {"range": "bytes=4-11"}]


def test_another_prison_or_role_cannot_play_it_and_nothing_is_audited(
        client: TestClient, db: Database) -> None:
    call_id = uploaded(client)
    for staff, status in (("MON-B", 404), ("AUD-A", 403), ("ADM-A", 403), ("NOBODY", 401)):
        answer = client.get(f"/v1/recordings/{call_id}/audio", headers={"x-dev-officer": staff})
        assert answer.status_code == status and answer.content != SHORT
    assert client.get(f"/v1/recordings/{uuid4()}/audio", headers=DEV).status_code == 404
    assert actions(db, "recording_audio_read") == []


def test_a_missing_original_is_reported_not_served(client: TestClient, cfg: Settings,
                                                   db: Database) -> None:
    call_id = uploaded(client)
    path = cfg.audio_storage_path / "originals" / call_id
    os.chmod(path, 0o600)
    path.unlink()
    answer = client.get(f"/v1/recordings/{call_id}/audio", headers=DEV)
    assert (answer.status_code, answer.json()["code"]) == (404, "audio_missing")
    assert actions(db, "recording_audio_read") == []


# Reprocessing

def failed_call(client: TestClient, cfg: Settings, db: Database) -> str:
    call_id = uploaded(client)
    assert work(cfg, Scripted(RejectedAudio())) == ["failed"]
    assert tuple(query(db.owner, "SELECT status, failure_reason FROM calls")[0]) == (
        "failed", "transcription_failed")
    return call_id


def test_a_supervisor_gets_a_failed_recording_transcribed_again_as_a_new_version(
        client: TestClient, cfg: Settings, db: Database) -> None:
    call_id = failed_call(client, cfg, db)
    answer = client.post(f"/v1/recordings/{call_id}/reprocess", headers=SUPERVISOR)
    assert (answer.status_code, answer.json()) == (202, {"callId": call_id, "status": "queued"})
    [detail] = actions(db, "recording_reprocess_requested")
    assert detail["previousReason"] == "transcription_failed"
    assert work(cfg, Scripted(HELLO)) == ["done"]
    runs = query(db.owner, "SELECT version, status, is_current FROM transcripts ORDER BY version")
    assert [tuple(r) for r in runs] == [(1, "failed", False), (2, "completed", True)]
    assert query(db.owner, "SELECT status, failure_reason FROM calls")[0][1] is None
    transcript = client.get(f"/v1/recordings/{call_id}/transcript", headers=DEV)
    assert transcript.status_code == 200 and transcript.json()["version"] == 2


def test_without_a_request_a_failed_recording_is_not_sent_again(
        client: TestClient, cfg: Settings, db: Database) -> None:
    call_id = failed_call(client, cfg, db)
    asyncio.run(FileJobQueue(cfg.state_path).put(call_id))  # a stray job
    transcriber = Scripted(HELLO)
    assert work(cfg, transcriber) == ["skipped"]
    assert transcriber.requests == 0
    assert query(db.owner, "SELECT count(*) FROM transcripts")[0][0] == 1


def test_only_a_supervisor_of_the_same_prison_may_ask(client: TestClient, cfg: Settings,
                                                      db: Database) -> None:
    call_id = failed_call(client, cfg, db)
    query(db.owner, "INSERT INTO officers(staff_no,name,role,prison_id) "
                    "VALUES ('SUP-B','t','supervisor','prison-b') ON CONFLICT DO NOTHING")
    for staff, status in (("MON-A", 403), ("AUD-A", 403), ("SUP-B", 404)):
        answer = client.post(f"/v1/recordings/{call_id}/reprocess",
                             headers={"x-dev-officer": staff})
        assert answer.status_code == status
    assert query(db.owner, "SELECT status FROM calls")[0][0] == "failed"
    assert actions(db, "recording_reprocess_requested") == []


def test_a_recording_that_did_not_fail_or_cannot_be_read_is_refused(
        client: TestClient, cfg: Settings, db: Database) -> None:
    queued = uploaded(client)
    answer = client.post(f"/v1/recordings/{queued}/reprocess", headers=SUPERVISOR)
    assert (answer.status_code, answer.json()["code"]) == (409, "not_failed")
    query(db.owner, "UPDATE calls SET status = 'failed', failure_reason = 'unreadable_audio', "
                    "failed_at = now()")
    answer = client.post(f"/v1/recordings/{queued}/reprocess", headers=SUPERVISOR)
    assert (answer.status_code, answer.json()["code"]) == (409, "cannot_retry")
    assert actions(db, "recording_reprocess_requested") == []


def test_asking_twice_queues_it_once(client: TestClient, cfg: Settings, db: Database) -> None:
    call_id = failed_call(client, cfg, db)
    first = client.post(f"/v1/recordings/{call_id}/reprocess", headers=SUPERVISOR)
    second = client.post(f"/v1/recordings/{call_id}/reprocess", headers=SUPERVISOR)
    assert (first.status_code, second.status_code) == (202, 409)
    assert len(actions(db, "recording_reprocess_requested")) == 1


def test_the_api_role_can_note_a_request_but_not_write_a_transcript(db: Database) -> None:
    from sqlalchemy.exc import DBAPIError
    with pytest.raises(DBAPIError, match="permission denied"):
        query(db.api, "INSERT INTO transcripts(call_id, prison_id, version, provider, "
                      "model_name) SELECT id, prison_id, 9, 'x', 'x' FROM calls")


# Cleanup

def aged(path: Path, seconds: float) -> Path:
    stamp = time.time() - seconds
    os.utime(path, (stamp, stamp))
    return path


def test_cleanup_reports_then_removes_only_old_unused_files(cfg: Settings, db: Database,
                                                            tmp_path: Path) -> None:
    kept = add_call(cfg)
    originals = cfg.audio_storage_path / "originals"
    aged(originals / kept, 2 * DAY)  # old, but a call uses it
    orphan = originals / str(uuid4())
    orphan.write_bytes(b"spare copy")
    aged(orphan, 2 * DAY)
    young = originals / str(uuid4())
    young.write_bytes(b"an upload being recorded")
    part = originals / f".{uuid4().hex}.part"
    part.write_bytes(b"interrupted")
    aged(part, 2 * DAY)
    strange = originals / "notes.txt"
    strange.write_text("left by someone")
    aged(strange, 2 * DAY)
    temp = tmp_path / "temp"
    (temp / f"{TEMP_PREFIX}old").mkdir(parents=True)
    (temp / f"{TEMP_PREFIX}old" / "converted.wav").write_bytes(b"x" * 100)
    aged(temp / f"{TEMP_PREFIX}old", 2 * DAY)
    (temp / f"{TEMP_PREFIX}running").mkdir()
    (temp / "someone-else").mkdir()
    aged(temp / "someone-else", 2 * DAY)
    gone = add_call(cfg)
    os.chmod(originals / gone, 0o600)
    (originals / gone).unlink()

    async def go() -> tuple[str, int]:
        engine = make_engine(cfg.worker_database_url)
        sessions = make_sessions(engine)
        try:
            found = await survey(cfg, sessions, 24, temp)
            assert found.orphans == [orphan] and found.partial_uploads == [part]
            assert found.work_folders == [temp / f"{TEMP_PREFIX}old"]
            assert found.unexpected == [strange] and found.missing == [gone]
            return report(found), await remove(sessions, found)
        finally:
            await engine.dispose()

    text, removed = asyncio.run(go())
    assert removed == 3 and f"missing: call {gone}" in text
    assert not orphan.exists() and not part.exists()
    assert not (temp / f"{TEMP_PREFIX}old").exists()
    for still in (originals / kept, young, strange, temp / f"{TEMP_PREFIX}running",
                  temp / "someone-else"):
        assert still.exists()
    kinds = sorted(d["kind"] for d in actions(db, "storage_file_removed"))
    assert kinds == ["orphan_original", "partial_upload", "worker_folder"]
    assert query(db.owner, "SELECT count(*) FROM calls")[0][0] == 2  # nothing changed
