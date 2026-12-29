"""Gaps found when migration 0002 was verified (docs/SECURITY_REVIEW.md, V1 to V3)."""

import asyncio
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
from alembic import command
from conftest import AUDIO, DEV, FORM, LOCAL, Database, make_database, query, send
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, IntegrityError
from test_security import connect_as, probe  # noqa: F401  (probe is a fixture)

from vigilvoice.api import create_app
from vigilvoice.auth import is_local
from vigilvoice.config import Settings
from vigilvoice.db import UnsafeRole, make_engine, make_sessions
from vigilvoice.queue import FileJobQueue
from vigilvoice.records import WorkerCalls
from vigilvoice.storage import LocalAudioStore
from vigilvoice.transcribe import PendingTranscriber
from vigilvoice.transcripts import WorkerTranscripts
from vigilvoice.upload_worker import Worker, limits

Probe = tuple[str, str, list[str]]


# V1: privileges the role check missed

@pytest.mark.parametrize("attribute", ["CREATEROLE", "CREATEDB", "REPLICATION"])
def test_v1_powerful_attributes_are_refused(db: Database, probe: Probe, attribute: str) -> None:
    name, url, _ = probe
    query(db.owner, f"ALTER ROLE {name} {attribute}")
    with pytest.raises(UnsafeRole):
        connect_as(url, name)


@pytest.mark.parametrize("thing", ["database", "schema", "function"])
def test_v1_owning_the_database_schema_or_trigger_function_is_refused(
        db: Database, probe: Probe, thing: str) -> None:
    name, url, _ = probe
    owner = make_url(db.owner).username
    target, back = {"database": (f"DATABASE {db.name}", f'"{owner}"'),
                    "schema": ("SCHEMA public", "pg_database_owner"),
                    "function": ("FUNCTION audit_is_append_only()", f'"{owner}"')}[thing]
    query(db.owner, f"ALTER {target} OWNER TO {name}")
    try:
        with pytest.raises(UnsafeRole):
            connect_as(url, name)
    finally:
        query(db.owner, f"ALTER {target} OWNER TO {back}")


def test_v1_a_login_that_switched_to_the_app_role_is_refused(db: Database, probe: Probe) -> None:
    """Such a session can switch back, so current_user alone proves nothing."""
    name, url, extra = probe
    login, password = f"{name}_su", uuid4().hex
    query(db.owner, f"CREATE ROLE {login} LOGIN SUPERUSER PASSWORD '{password}'")
    extra.append(login)
    query(db.owner, f"ALTER ROLE {login} SET role = '{name}'")
    switched = make_url(url).set(username=login, password=password)
    with pytest.raises(UnsafeRole):
        connect_as(switched.render_as_string(hide_password=False), name)


# V2: a call must not stay in transcribing with no job

def test_v2_the_worker_requeues_an_interrupted_call(cfg: Settings, db: Database) -> None:
    query(db.owner, "INSERT INTO calls(source,prison_id,authority_ref,monitored,started_at,status)"
          " VALUES ('upload','prison-a','o',true,now(),'transcribing')")

    async def go() -> int:
        engine = make_engine(cfg.worker_database_url)
        queue = FileJobQueue(cfg.state_path)
        await Worker(cfg, LocalAudioStore(cfg.audio_storage_path),
                     WorkerCalls(make_sessions(engine)), queue, PendingTranscriber(),
                     WorkerTranscripts(make_sessions(engine), limits(cfg))).requeue_waiting()
        await engine.dispose()
        return len(await queue.take())

    assert asyncio.run(go()) == 1


# Behaviour that held up but had no test

def damage(cfg: Settings) -> Path:
    [original] = [p for p in cfg.audio_storage_path.rglob("*") if p.is_file()]
    original.chmod(0o600)
    original.write_bytes(b"damaged")
    return original


def test_an_interrupted_repair_is_finished_by_the_next_retry(
        client: TestClient, cfg: Settings, db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    send(client)
    original = damage(cfg)

    def stop(*args: Any) -> None:
        raise OSError("stopped before the file was replaced")

    with monkeypatch.context() as broken:
        broken.setattr(LocalAudioStore, "replace", stop)
        assert send(client).status_code == 503
    assert original.read_bytes() == b"damaged"
    assert send(client).status_code == 202 and original.read_bytes() == AUDIO


def test_concurrent_retries_repair_a_damaged_original(cfg: Settings, db: Database) -> None:
    async def go() -> None:
        app = create_app(cfg)
        transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 1),
                                        raise_app_exceptions=False)
        headers = {**DEV, "Idempotency-Key": str(uuid4())}
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=transport, base_url=LOCAL) as http:
                def upload() -> Any:
                    return http.post("/v1/recordings", headers=headers, data=FORM,
                                     files={"file": ("a.wav", AUDIO)})

                assert (await upload()).status_code == 202
                original = damage(cfg)
                replies = await asyncio.gather(*[upload() for _ in range(8)])
                # A loser of a file race may be told to try again, never anything else.
                assert {r.status_code for r in replies} <= {202, 503}
                assert (await upload()).status_code == 202
                assert original.read_bytes() == AUDIO

    asyncio.run(go())


@pytest.mark.parametrize("server,local", [(("127.0.0.1", 8000), True), (("::1", 8000), True),
                                          (("192.168.1.5", 8000), False), (None, False)])
def test_the_listening_address_alone_is_checked(server: Any, local: bool) -> None:
    scope = {"type": "http", "client": ("127.0.0.1", 1), "server": server, "path": "/",
             "scheme": "http", "query_string": b"", "headers": [(b"host", b"127.0.0.1")]}
    assert is_local(Request(scope)) is local


def test_confirmation_with_every_field(client: TestClient, db: Database) -> None:
    send(client)
    data = {**FORM, "recordedAt": "2026-01-01T10:00:00Z", "confirmSeparate": "true"}
    assert send(client, data=data).status_code == 202


@pytest.mark.parametrize("sql", [
    "SELECT setval(pg_get_serial_sequence('audit_log','seq'), 999)",
    "SELECT nextval(pg_get_serial_sequence('audit_log','seq'))",
    "CREATE TABLE public.x (i int)", "SET session_replication_role = replica"])
@pytest.mark.parametrize("role", ["api", "worker"])
def test_the_app_cannot_reach_the_audit_log_indirectly(db: Database, role: str, sql: str) -> None:
    with pytest.raises(DBAPIError, match="permission denied"):
        query(getattr(db, role), sql)


CATALOG = (
    "SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid) FROM pg_constraint "
    "WHERE connamespace = 'public'::regnamespace",
    "SELECT indexdef FROM pg_indexes WHERE schemaname = 'public'",
    "SELECT grantee, table_name, privilege_type FROM information_schema.role_table_grants "
    "WHERE grantee LIKE 'vigilvoice%'",
    "SELECT a.attrelid::regclass::text, a.attname, x.grantee::regrole::text, x.privilege_type "
    "FROM pg_attribute a, aclexplode(a.attacl) x JOIN pg_roles r ON r.oid = x.grantee "
    "WHERE r.rolname LIKE 'vigilvoice%'",
    "SELECT table_name, column_name, data_type, is_nullable FROM information_schema.columns "
    "WHERE table_schema = 'public'",
    "SELECT tablename, policyname, qual, with_check FROM pg_policies")


def catalog(db: Database) -> list[list[str]]:
    return [sorted(str(tuple(row)) for row in query(db.owner, sql)) for sql in CATALOG]


def test_downgrade_restores_0001_exactly() -> None:
    for db in make_database():
        command.upgrade(db.alembic(), "0001")
        before = catalog(db)
        command.upgrade(db.alembic(), "head")
        assert catalog(db) != before
        command.downgrade(db.alembic(), "0001")
        assert catalog(db) == before


def test_upgrade_refuses_a_cross_prison_reference() -> None:
    for db in make_database():
        command.upgrade(db.alembic(), "0001")
        [row] = query(db.owner, "INSERT INTO inmates(prison_id,prisoner_no,name) "
                      "VALUES ('b','1','n') RETURNING id")
        query(db.owner, "INSERT INTO calls(source,prison_id,authority_ref,monitored,started_at,"
              "status,inmate_id) VALUES ('live','a','o',true,now(),'queued',:i)", i=row.id)
        with pytest.raises(IntegrityError):
            command.upgrade(db.alembic(), "head")
        assert query(db.owner, "SELECT version_num FROM alembic_version")[0][0] == "0001"
        assert len(query(db.owner, "SELECT 1 FROM calls")) == 1
