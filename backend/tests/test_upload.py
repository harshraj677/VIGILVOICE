import asyncio
import hashlib
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from conftest import AUDIO, DEV, FORM, LOCAL, WAV_HEAD, Database, query, send
from fastapi.testclient import TestClient

from vigilvoice.api import create_app
from vigilvoice.config import Settings
from vigilvoice.db import UnsafeRole, make_app_engine, make_sessions
from vigilvoice.records import ApiCalls
from vigilvoice.storage import LocalAudioStore
from vigilvoice.upload import sniff

def stored(cfg: Settings) -> list[Path]:
    """The recordings. Each has at most its own file name beside it (test_names.py)."""
    files = [p for p in cfg.audio_storage_path.rglob("*") if p.is_file()]
    found = [p for p in files if p.parent.name != "names"]
    assert {p.name for p in files if p.parent.name == "names"} <= {p.name for p in found}
    return found


def calls(db: Database) -> list[Any]:
    return query(db.owner, "SELECT * FROM calls ORDER BY started_at")


def audit_actions(db: Database) -> list[str]:
    return [r.action for r in query(db.owner, "SELECT action FROM audit_log ORDER BY seq")]


def test_upload_stores_original_record_audit_and_job(
        client: TestClient, cfg: Settings, db: Database) -> None:
    response = send(client, name="../../evil name.wav")
    assert response.status_code == 202, response.text
    call_id = str(UUID(response.json()["callId"]))
    assert response.json()["status"] == "queued"
    [original] = stored(cfg)
    assert original == cfg.audio_storage_path.resolve() / "originals" / call_id
    assert original.read_bytes() == AUDIO
    [row] = calls(db)
    assert str(row.id) == call_id and row.audio_sha256 == hashlib.sha256(AUDIO).hexdigest()
    assert row.prison_id == "prison-a" and row.monitored is True and row.status == "queued"
    assert row.authority_ref == "ORDER-1" and row.delete_after is None
    assert row.failure_reason is None and row.failed_at is None
    assert (cfg.state_path / "jobs" / f"{call_id}.job").read_text("utf-8") == call_id
    [entry] = query(db.owner, "SELECT actor, action, object FROM audit_log")
    [officer] = query(db.owner, "SELECT id FROM officers WHERE staff_no='MON-A'")
    assert tuple(entry) == (str(officer.id), "upload", f"call:{call_id}")


def test_prison_comes_from_the_officer_not_the_request(client: TestClient, db: Database) -> None:
    headers = {**DEV, "x-dev-prison": "prison-b", "x-dev-role": "admin"}
    data = {**FORM, "prisonId": "prison-b"}
    assert send(client, headers=headers, data={**FORM}).status_code == 202
    assert [r.prison_id for r in calls(db)] == ["prison-a"]
    assert send(client, headers=headers, data=data, content=AUDIO + b"1").status_code == 202
    assert [r.prison_id for r in calls(db)] == ["prison-a", "prison-a"]


def test_same_recording_again_reuses_the_call(
        client: TestClient, cfg: Settings, db: Database) -> None:
    first, second = send(client), send(client)
    assert first.status_code == second.status_code == 202
    assert first.json()["callId"] == second.json()["callId"]
    assert len(calls(db)) == 1 and len(stored(cfg)) == 1
    assert audit_actions(db) == ["upload", "upload_duplicate"]


def test_other_audio_or_another_prison_is_a_new_call(client: TestClient, db: Database) -> None:
    ids = {send(client).json()["callId"], send(client, content=AUDIO + b"2").json()["callId"],
           send(client, headers={"x-dev-officer": "MON-B"}).json()["callId"]}
    assert len(ids) == 3 and len(calls(db)) == 3


def upload_together(cfg: Settings, keys: list[str]) -> list[int]:
    async def go() -> list[int]:
        app = create_app(cfg)
        transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 1))
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=transport, base_url=LOCAL) as http:
                replies = await asyncio.gather(*[
                    http.post("/v1/recordings", headers={**DEV, "Idempotency-Key": key},
                              data=FORM, files={"file": ("a.wav", AUDIO)}) for key in keys])
        return sorted(r.status_code for r in replies)

    return asyncio.run(go())


def test_concurrent_retries_create_one_call(cfg: Settings, db: Database) -> None:
    assert upload_together(cfg, [str(uuid4())] * 8) == [202] * 8
    assert len(calls(db)) == 1 and len(stored(cfg)) == 1


def test_concurrent_new_keys_for_one_recording_create_one_call(
        cfg: Settings, db: Database) -> None:
    assert upload_together(cfg, [str(uuid4()) for _ in range(8)]) == [202] + [409] * 7
    assert len(calls(db)) == 1 and len(stored(cfg)) == 1


@pytest.mark.parametrize("head,kind", [
    (WAV_HEAD, "wav"), (b"OggS\x00\x02", "ogg"), (b"ID3\x04\x00", "mp3"),
    (b"\xff\xfb\x90\x00", "mp3"), (b"\x00\x00\x00\x20ftypM4A \x00", "m4a"),
    (b"\x00\x00\x00\x20ftypheic", None), (b"\xff\xf1\x50\x80", None),
    (b"RIFF\x00\x00\x00\x00AVI ", None), (b"hello world", None), (b"", None)])
def test_format_comes_from_contents(head: bytes, kind: str | None) -> None:
    assert sniff(head) == kind


def test_renamed_text_file_is_refused(client: TestClient, cfg: Settings) -> None:
    response = send(client, content=b"this is only text", name="call.wav")
    assert response.status_code == 415
    assert stored(cfg) == []


@pytest.mark.parametrize("data,message", [
    ({"notLegalCall": "true"}, "order"),
    ({"authorityRef": "   ", "notLegalCall": "true"}, "order"),
    ({"authorityRef": "ORDER-1"}, "lawyer"),
    ({"authorityRef": "ORDER-1", "notLegalCall": "false"}, "lawyer"),
    ({**FORM, "recordedAt": "2026-01-01T10:00:00"}, "time zone"),
    ({**FORM, "recordedAt": "2999-01-01T00:00:00Z"}, "future")])
def test_bad_fields_store_nothing(client: TestClient, cfg: Settings,
                                  data: dict[str, str], message: str) -> None:
    response = send(client, data=data)
    assert response.status_code == 422 and message in response.json()["detail"]
    assert stored(cfg) == []


@pytest.mark.parametrize("size", [200_001, 600_000])  # storage check, then body limit
def test_oversized_file_is_refused(client: TestClient, cfg: Settings, size: int) -> None:
    assert send(client, content=WAV_HEAD + b"0" * size).status_code == 413
    assert stored(cfg) == []


def test_body_limit_without_content_length(client: TestClient, cfg: Settings) -> None:
    def chunks() -> Any:
        yield (b'--x\r\nContent-Disposition: form-data; name="file"; filename="a"\r\n\r\n'
               + WAV_HEAD)
        for _ in range(10):
            yield b"0" * 100_000

    response = client.post("/v1/recordings", content=chunks(),
                           headers={**DEV, "Idempotency-Key": str(uuid4()),
                                    "content-type": "multipart/form-data; boundary=x"})
    assert response.status_code == 413
    assert stored(cfg) == []


def test_without_a_session_or_dev_auth_sign_in_is_asked_for(cfg: Settings) -> None:
    with TestClient(create_app(cfg.model_copy(update={"dev_auth": False})), base_url=LOCAL,
                    client=("127.0.0.1", 1)) as closed:
        assert send(closed).status_code == 401
    with TestClient(create_app(cfg), base_url=LOCAL, client=("10.0.0.9", 1)) as remote:
        assert send(remote).status_code == 403
    assert stored(cfg) == []


@pytest.mark.parametrize("staff,status", [
    (None, 401), ("NOBODY", 401), ("OFF-A", 401), ("ADM-A", 403), ("AUD-A", 403), ("SUP-A", 202)])
def test_roles(client: TestClient, staff: str | None, status: int) -> None:
    headers = {"x-dev-officer": staff} if staff else {}
    assert send(client, headers=headers).status_code == status


class Flaky:
    """A queue that fails while `down` is set."""

    def __init__(self) -> None:
        self.down, self.jobs = True, list[str]()

    async def put(self, call_id: str) -> None:
        if self.down:
            raise ConnectionError
        self.jobs.append(call_id)

    async def take(self) -> list[Any]:
        return []

    async def confirm(self, job: Any) -> None: ...


def test_queue_failure_is_kept_and_a_retry_reuses_it(cfg: Settings, db: Database) -> None:
    queue = Flaky()
    with TestClient(create_app(cfg, queue), base_url=LOCAL, client=("127.0.0.1", 1)) as client:
        assert send(client).status_code == 503
        [row] = calls(db)
        assert row.status == "failed" and row.failure_reason == "queue_unavailable"
        assert row.failed_at is not None and len(stored(cfg)) == 1

        assert send(client).status_code == 503  # still down
        assert len(calls(db)) == 1 and len(stored(cfg)) == 1

        queue.down = False
        response = send(client)
    assert response.status_code == 202 and response.json()["callId"] == str(row.id)
    [after] = calls(db)
    assert after.status == "queued" and after.failure_reason is None and after.failed_at is None
    assert queue.jobs == [str(row.id)]
    assert audit_actions(db) == ["upload", "upload_failed", "upload_retry", "upload_failed",
                                 "upload_retry"]
    [last] = query(db.owner, "SELECT detail FROM audit_log ORDER BY seq DESC LIMIT 1")
    assert last.detail["previousReason"] == "queue_unavailable"


def test_audit_failure_saves_nothing(
        client: TestClient, cfg: Settings, db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    async def broken(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr("vigilvoice.audit.append", broken)
    assert send(client).status_code == 503
    assert calls(db) == [] and stored(cfg) == []


def test_database_down_after_start_answers_503(client: TestClient, cfg: Settings) -> None:
    dead = make_app_engine("postgresql+asyncpg://x:y@127.0.0.1:1/none", "vigilvoice_api")
    client.app.state.sessions = make_sessions(dead)  # type: ignore[attr-defined]
    client.app.state.uploads.calls = ApiCalls(make_sessions(dead))  # type: ignore[attr-defined]
    assert send(client).status_code == 503
    assert stored(cfg) == []


def test_app_refuses_to_run_as_the_owner(cfg: Settings, db: Database) -> None:
    with pytest.raises(UnsafeRole):
        with TestClient(create_app(cfg.model_copy(update={"database_url": db.owner}))):
            pass


def test_full_disk_is_refused(cfg: Settings) -> None:
    full = create_app(cfg.model_copy(update={"disk_stop_percent": 0}))
    with TestClient(full, base_url=LOCAL, client=("127.0.0.1", 1)) as client:
        assert send(client).status_code == 503
    assert stored(cfg) == []


def test_storage_keys_cannot_escape(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        LocalAudioStore(tmp_path).path("../outside")


def test_openapi_describes_the_upload(client: TestClient) -> None:
    body = client.get("/openapi.json").json()["paths"]["/v1/recordings"]["post"]["requestBody"]
    assert "authorityRef" in body["content"]["multipart/form-data"]["schema"]["properties"]
