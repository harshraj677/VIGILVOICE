"""Regression tests for the findings in docs/SECURITY_REVIEW.md (R1 to R12)."""

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from alembic import command
from conftest import AUDIO, DEV, FORM, LOCAL, Database, make_database, query, send
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, IntegrityError

from vigilvoice import serve
from vigilvoice.api import create_app
from vigilvoice.config import Settings
from vigilvoice.db import API_ROLE, UnsafeRole, make_app_engine, make_engine, verify
from vigilvoice.verify_audit import verify_chain


def calls(db: Database) -> list[Any]:
    return query(db.owner, "SELECT * FROM calls ORDER BY started_at, id")


def actions(db: Database) -> list[str]:
    return [r.action for r in query(db.owner, "SELECT action FROM audit_log ORDER BY seq")]


def start(cfg: Settings) -> None:
    with TestClient(create_app(cfg), base_url=LOCAL, client=("127.0.0.1", 1)):
        pass


def connect_as(url: str, expected: str) -> None:
    async def go() -> None:
        engine = make_app_engine(url, expected)
        try:
            await verify(engine)
        finally:
            await engine.dispose()

    asyncio.run(go())


# R1: a retry repairs the stored original

@pytest.mark.parametrize("damage", ["changed", "missing"])
def test_r1_retry_repairs_a_bad_original(
        client: TestClient, cfg: Settings, db: Database, damage: str) -> None:
    send(client)
    [row] = calls(db)
    original = cfg.audio_storage_path / row.audio_key
    original.chmod(0o600)
    if damage == "changed":
        original.write_bytes(b"damaged")
    else:
        original.unlink()
    query(db.owner, "UPDATE calls SET status='failed', failed_at=now(), "
          "failure_reason='original_hash_mismatch'")
    response = send(client)
    assert response.status_code == 202 and response.json()["callId"] == str(row.id)
    assert original.read_bytes() == AUDIO
    assert [p for p in cfg.audio_storage_path.rglob("*") if p.is_file()] == [original]
    assert actions(db) == ["upload", "original_restore", "upload_retry"]
    assert calls(db)[0].status == "queued"


# R2: no start and no connection without a checked role

def test_r2_start_fails_when_the_database_cannot_be_reached(cfg: Settings) -> None:
    dead = "postgresql+asyncpg://vigilvoice_api:x@127.0.0.1:1/none"
    with pytest.raises(OSError):
        start(cfg.model_copy(update={"database_url": dead}))


def test_r2_start_fails_when_the_check_cannot_complete(
        cfg: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    async def fails(*args: Any) -> None:
        raise TimeoutError("check did not finish")

    monkeypatch.setattr("vigilvoice.db.check_role", fails)
    with pytest.raises(TimeoutError):
        start(cfg)


def test_r2_start_refuses_the_owner(cfg: Settings, db: Database) -> None:
    with pytest.raises(UnsafeRole):
        start(cfg.model_copy(update={"database_url": db.owner}))


# R3: the development sign-in

def test_r3_start_fails_with_dev_auth_in_production(cfg: Settings) -> None:
    with pytest.raises(RuntimeError, match="APP_ENV=development"):
        create_app(cfg.model_copy(update={"app_env": "production"}))


def test_r3_production_is_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("DEV_AUTH", raising=False)
    cfg = Settings(_env_file=None)  # type: ignore[call-arg]
    assert cfg.app_env == "production" and cfg.dev_auth is False


@pytest.mark.parametrize("url,headers", [
    ("http://calls.prison.example", {}), (LOCAL, {"x-forwarded-for": "203.0.113.5"}),
    (LOCAL, {"x-forwarded-for": "127.0.0.1"}), (LOCAL, {"forwarded": "for=203.0.113.5"}),
    (LOCAL, {"via": "1.1 proxy"}), ("http://10.0.0.5", {})])
def test_r3_proxied_or_remote_requests_are_refused(
        cfg: Settings, db: Database, url: str, headers: dict[str, str]) -> None:
    with TestClient(create_app(cfg), base_url=url, client=("127.0.0.1", 1)) as client:
        assert send(client, headers={**DEV, **headers}).status_code == 403
    assert calls(db) == []


@pytest.mark.parametrize("host,allowed", [
    ("127.0.0.1", True), ("localhost", True), ("0.0.0.0", False), ("10.0.0.5", False)])
def test_r3_server_binds_locally_with_dev_auth(
        monkeypatch: pytest.MonkeyPatch, host: str, allowed: bool) -> None:
    started: list[dict[str, Any]] = []
    monkeypatch.setenv("APP_ENV", "development")  # not left to the .env of this machine
    monkeypatch.setenv("DEV_AUTH", "true")
    monkeypatch.setattr("uvicorn.run", lambda app, **options: started.append(options))
    if allowed:
        serve.main(["--host", host])
        assert started == [{"host": host, "port": 8000, "proxy_headers": False}]
    else:
        with pytest.raises(SystemExit):
            serve.main(["--host", host])
        assert started == []


# R4: inherited privileges

@pytest.fixture
def probe(db: Database) -> Iterator[tuple[str, str, list[str]]]:
    """A temporary login role. Extra roles named in the list are dropped with it."""
    name, password = f"vv_probe_{uuid4().hex[:8]}", uuid4().hex
    extra: list[str] = []
    query(db.owner, f"CREATE ROLE {name} LOGIN PASSWORD '{password}'")
    url = make_url(db.api).set(username=name, password=password)
    try:
        yield name, url.render_as_string(hide_password=False), extra
    finally:
        for role in [name, *extra]:
            query(db.owner, f"DROP ROLE {role}")


def test_r4_a_plain_role_passes(probe: tuple[str, str, list[str]]) -> None:
    name, url, _ = probe
    connect_as(url, name)


@pytest.mark.parametrize("attributes", ["NOLOGIN", "NOLOGIN SUPERUSER", "NOLOGIN BYPASSRLS",
                                        "owner"])
@pytest.mark.parametrize("indirect", [False, True])
def test_r4_membership_is_refused(db: Database, probe: tuple[str, str, list[str]],
                                  attributes: str, indirect: bool) -> None:
    name, url, extra = probe
    if attributes == "owner":
        target = make_url(db.owner).username or ""
    else:
        target = f"{name}_t"
        query(db.owner, f"CREATE ROLE {target} {attributes}")
        extra.append(target)
    if indirect:
        middle = f"{name}_m"
        query(db.owner, f"CREATE ROLE {middle} NOLOGIN")
        extra.insert(0, middle)
        query(db.owner, f'GRANT "{target}" TO {middle}')
        target = middle
    query(db.owner, f'GRANT "{target}" TO {name}')
    with pytest.raises(UnsafeRole):
        connect_as(url, name)


@pytest.mark.parametrize("attribute", ["SUPERUSER", "BYPASSRLS"])
def test_r4_dangerous_attributes_are_refused(
        db: Database, probe: tuple[str, str, list[str]], attribute: str) -> None:
    name, url, _ = probe
    query(db.owner, f"ALTER ROLE {name} {attribute}")
    with pytest.raises(UnsafeRole):
        connect_as(url, name)


def test_r4_the_worker_url_is_not_accepted_for_the_api(db: Database) -> None:
    with pytest.raises(UnsafeRole):
        connect_as(db.worker, API_ROLE)


def test_r4_every_new_connection_is_checked(
        db: Database, probe: tuple[str, str, list[str]]) -> None:
    name, url, _ = probe

    async def go() -> None:
        engine = make_app_engine(url, name)
        await verify(engine)
        owner = make_engine(db.owner)
        async with owner.begin() as c:
            await c.exec_driver_sql(f"ALTER ROLE {name} BYPASSRLS")
        await owner.dispose()
        await engine.dispose()  # drops the pool, as a lost connection would
        with pytest.raises(UnsafeRole):
            await verify(engine)
        await engine.dispose()

    asyncio.run(go())


# R5 to R7: audit permissions

INSERT = "INSERT INTO audit_log({}actor,action,object,prev_hash,hash) {}VALUES ({}'a','b','c',:p,:h)"


@pytest.mark.parametrize("role", ["api", "worker"])
def test_r5_the_app_cannot_choose_seq_or_fork_the_chain(db: Database, role: str) -> None:
    url = getattr(db, role)
    with pytest.raises(DBAPIError, match="permission denied"):
        query(url, INSERT.format("seq,", "OVERRIDING SYSTEM VALUE ", "99,"), p="", h="h1")
    query(url, INSERT.format("", "", ""), p="", h="h2")
    with pytest.raises(IntegrityError):
        query(url, INSERT.format("", "", ""), p="", h="h3")


def test_r6_a_false_entry_is_detected_not_prevented(cfg: Settings, db: Database) -> None:
    """A known limit: the app role can still add an entry. Verification finds junk."""
    query(db.api, INSERT.format("", "", ""), p="", h="junk")
    problems = asyncio.run(verify_chain(db.owner, cfg.audit_checkpoint_path))
    assert problems and "broken at seq" in problems[0]
    assert not cfg.audit_checkpoint_path.exists()


@pytest.mark.parametrize("role", ["api", "worker"])
def test_r7_the_app_cannot_read_audit_entries(db: Database, role: str) -> None:
    url = getattr(db, role)
    for column in ("actor", "action", "object", "detail", "at", "*"):
        with pytest.raises(DBAPIError, match="permission denied"):
            query(url, f"SELECT {column} FROM audit_log")
    assert query(url, "SELECT seq, hash FROM audit_log") == []


# R8: verification against a checkpoint outside the database

def as_owner_without_triggers(db: Database, sql: str) -> None:
    query(db.owner, "ALTER TABLE audit_log DISABLE TRIGGER USER")
    query(db.owner, sql)
    query(db.owner, "ALTER TABLE audit_log ENABLE TRIGGER USER")


def test_r8_checkpoint_finds_removal_and_rewriting(
        client: TestClient, cfg: Settings, db: Database) -> None:
    path = cfg.audit_checkpoint_path
    send(client)
    send(client, content=AUDIO + b"2")
    assert asyncio.run(verify_chain(db.owner, path)) == []
    [point] = [json.loads(line) for line in path.read_text("utf-8").splitlines()]

    as_owner_without_triggers(db, f"DELETE FROM audit_log WHERE seq = {point['seq']}")
    assert "removed or rewritten" in asyncio.run(verify_chain(db.owner, path))[0]
    as_owner_without_triggers(db, "DELETE FROM audit_log")  # a shorter, consistent chain
    send(client, content=AUDIO + b"3")
    assert "removed or rewritten" in asyncio.run(verify_chain(db.owner, path))[0]
    assert len(path.read_text("utf-8").splitlines()) == 1  # nothing added after a failure


def test_r8_an_unreadable_checkpoint_fails(tmp_path: Path, db: Database) -> None:
    path = tmp_path / "bad.jsonl"
    path.write_text("not json\n", "utf-8")
    assert "cannot be read" in asyncio.run(verify_chain(db.owner, path))[0]


# R9: same-prison references

def test_r9_references_must_be_in_the_same_prison(db: Database) -> None:
    inmate, contact = {}, {}
    for p in "ab":
        inmate[p] = query(db.owner, "INSERT INTO inmates(prison_id,prisoner_no,name) "
                          "VALUES (:p,'1','n') RETURNING id", p=p)[0].id
        contact[p] = query(db.owner, "INSERT INTO approved_contacts(inmate_id,phone_e164,relation)"
                           " VALUES (:i,'+91','r') RETURNING id", i=inmate[p])[0].id

    def add(i: Any, c: Any) -> None:
        query(db.owner, "INSERT INTO calls(source,prison_id,authority_ref,monitored,started_at,"
              "status,inmate_id,contact_id) VALUES ('live','a','o',true,now(),'queued',:i,:c)",
              i=i, c=c)

    add(inmate["a"], contact["a"])
    add(None, None)
    for i, c in ((inmate["b"], None), (inmate["a"], contact["b"]), (None, contact["a"])):
        with pytest.raises(IntegrityError):
            add(i, c)


# R10: the app can change only the status columns. The worker may also set the audio
# columns of a live call, once: test_live_recording.py has the limits of that.

@pytest.mark.parametrize("role,change", [(role, change) for role in ("api", "worker")
                                         for change in (
    "prison_id='x'", "audio_sha256='x'", "audio_key='x'", "authority_ref='x'",
    "monitored=false", "upload_key=NULL", "request_hash=NULL")
    if not (role == "worker" and change.startswith("audio"))])
def test_r10_other_columns_cannot_be_updated(db: Database, role: str, change: str) -> None:
    with pytest.raises(DBAPIError, match="permission denied"):
        query(getattr(db, role), f"UPDATE calls SET {change}")


# R11, R12 and the idempotency key

def test_r11_a_new_recorded_time_is_never_silently_dropped(
        client: TestClient, db: Database) -> None:
    key = str(uuid4())
    first = {**FORM, "recordedAt": "2026-01-01T10:00:00Z"}
    second = {**FORM, "recordedAt": "2026-02-02T10:00:00Z"}
    call_id = send(client, data=first, key=key).json()["callId"]
    assert send(client, data=second, key=key).status_code == 409  # same key
    refused = send(client, data=second)  # new key
    assert refused.status_code == 409 and refused.json()["existingCallId"] == call_id
    assert len(calls(db)) == 1


def test_r12_a_retyped_order_does_not_make_a_second_call(
        client: TestClient, cfg: Settings, db: Database) -> None:
    send(client)
    assert send(client, data={**FORM, "authorityRef": "order-1"}).status_code == 409
    assert len(calls(db)) == 1
    assert len([p for p in cfg.audio_storage_path.rglob("*") if p.is_file()]) == 1


def test_confirmed_separate_call_is_saved_and_audited(client: TestClient, db: Database) -> None:
    first = send(client).json()["callId"]
    data, key = {**FORM, "authorityRef": "ORDER-2"}, str(uuid4())
    assert send(client, data=data, key=key).status_code == 409
    confirmed = send(client, data={**data, "confirmSeparate": "true"}, key=key)
    assert confirmed.status_code == 202 and confirmed.json()["callId"] != first
    retried = send(client, data={**data, "confirmSeparate": "true"}, key=key)
    assert retried.json()["callId"] == confirmed.json()["callId"] and len(calls(db)) == 2
    [entry] = query(db.owner, "SELECT actor, object, detail FROM audit_log "
                    "WHERE action='upload_separate_confirmed'")
    [officer] = query(db.owner, "SELECT id FROM officers WHERE staff_no='MON-A'")
    assert entry.actor == str(officer.id) and entry.detail == {"sameAudioAs": [first]}
    assert entry.object == f"call:{confirmed.json()['callId']}"


@pytest.mark.parametrize("key", [None, "", "not-a-uuid"])
def test_an_idempotency_key_is_required(
        client: TestClient, db: Database, key: str | None) -> None:
    headers = dict(DEV) if key is None else {**DEV, "Idempotency-Key": key}
    response = client.post("/v1/recordings", headers=headers, data=FORM,
                           files={"file": ("a.wav", AUDIO)})
    assert response.status_code == 422 and "Idempotency-Key" in response.json()["detail"]
    assert calls(db) == []


def test_a_key_cannot_be_reused_for_other_audio_or_by_another_officer(
        client: TestClient, db: Database) -> None:
    key = str(uuid4())
    send(client, key=key)
    assert send(client, content=AUDIO + b"2", key=key).status_code == 409
    assert send(client, headers={"x-dev-officer": "SUP-A"}, key=key).status_code == 409
    assert send(client, headers={"x-dev-officer": "MON-B"}, key=key).status_code == 202
    assert len(calls(db)) == 2  # keys belong to one prison


# Migration 0002

OLD_CALL = ("INSERT INTO calls(source,prison_id,authority_ref,monitored,started_at,status,"
            "audio_sha256) VALUES ('upload','a','o',true,now(),'queued',:h)")
OLD_AUDIT = "INSERT INTO audit_log(actor,action,object,prev_hash,hash) VALUES ('a','b','c',:p,:h)"


def version(db: Database) -> str:
    return str(query(db.owner, "SELECT version_num FROM alembic_version")[0][0])


def snapshot(db: Database) -> list[Any]:
    return [query(db.owner, "SELECT id, prison_id, audio_sha256 FROM calls ORDER BY id"),
            query(db.owner, "SELECT seq, hash FROM audit_log ORDER BY seq")]


def test_0002_upgrade_and_downgrade_keep_existing_rows() -> None:
    for db in make_database():
        command.upgrade(db.alembic(), "0001")
        query(db.owner, OLD_CALL, h="one")
        query(db.owner, OLD_AUDIT, p="", h="h1")
        before = snapshot(db)
        for target, expected in (("0002", "0002"), ("0001", "0001"), ("0002", "0002")):
            step = command.upgrade if target == "0002" else command.downgrade
            step(db.alembic(), target)
            assert version(db) == expected and snapshot(db) == before


def test_0002_upgrade_refuses_data_that_does_not_fit() -> None:
    for db in make_database():
        command.upgrade(db.alembic(), "0001")
        query(db.owner, OLD_AUDIT, p="", h="h1")
        query(db.owner, OLD_AUDIT, p="", h="h2")  # a forked chain
        before = snapshot(db)
        with pytest.raises(IntegrityError):
            command.upgrade(db.alembic(), "head")
        assert version(db) == "0001" and snapshot(db) == before
        assert query(db.owner, "SELECT 1 FROM information_schema.columns WHERE "
                     "table_name='calls' AND column_name='upload_key'") == []


def test_0002_downgrade_refuses_to_lose_confirmed_calls() -> None:
    for db in make_database():
        command.upgrade(db.alembic(), "0002")
        query(db.owner, OLD_CALL, h="one")
        query(db.owner, OLD_CALL, h="one")
        before = snapshot(db)
        with pytest.raises(RuntimeError, match="Nothing was changed"):
            command.downgrade(db.alembic(), "0001")
        assert version(db) == "0002" and snapshot(db) == before


def test_0002_constraint_names(db: Database) -> None:
    names = {r.conname for r in query(db.owner, "SELECT conname FROM pg_constraint")}
    assert {"calls_upload_key_check", "calls_contact_needs_inmate_check",
            "calls_inmate_prison_fkey", "calls_contact_inmate_fkey"} <= names
