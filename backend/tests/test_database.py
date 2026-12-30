"""Migration, row-level security, permissions and the audit chain, on real PostgreSQL."""

import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from conftest import Database, make_database, query, run_sql
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from vigilvoice import audit
from vigilvoice.db import make_engine, make_sessions, transaction
from vigilvoice.models import AuditLog, Base
from vigilvoice.records import ApiCalls, CallRecord, WorkerCalls

TABLES = {"alerts", "alert_history", "incidents", "incident_alerts",
          "incident_history", "officers", "inmates", "approved_contacts", "calls", "audit_log",
          "transcripts", "transcript_segments", "transcription_parts",
          "live_sessions", "live_participants", "live_tracks", "live_events",
          "live_workers", "live_partials", "ws_tickets", "transcription_streams",
          "detection_jobs", "detections", "detection_evidence", "report_translations",
          "voice_emotions", "officer_credentials", "officer_sessions",
          "code_words", "code_word_history", "live_side_status"}
NEW_CALL = ("INSERT INTO calls(source,prison_id,authority_ref,monitored,started_at,status) "
            "VALUES ('upload',:p,'o',true,now(),'queued')")


def tables(db: Database) -> set[str]:
    rows = query(db.owner, "SELECT tablename FROM pg_tables WHERE schemaname='public'")
    return {r.tablename for r in rows} - {"alembic_version"}


def test_upgrade_downgrade_upgrade() -> None:
    for db in make_database():
        command.upgrade(db.alembic(), "head")
        assert tables(db) == TABLES
        command.downgrade(db.alembic(), "base")
        assert tables(db) == set()
        assert query(db.owner, "SELECT 1 FROM pg_proc WHERE proname='audit_is_append_only'") == []
        command.upgrade(db.alembic(), "head")
        assert tables(db) == TABLES


def test_models_match_the_migration(db: Database) -> None:
    async def work(engine: AsyncEngine) -> list[Any]:
        async with engine.connect() as c:
            return await c.run_sync(lambda sync: list(compare_metadata(
                MigrationContext.configure(sync, opts={"compare_type": True,
                                                       "compare_server_default": True}),
                Base.metadata)))

    assert run_sql(db.owner, work) == []


def as_api(db: Database, prison: str | None, sql: str, **params: Any) -> list[Any]:
    async def work(engine: AsyncEngine) -> list[Any]:
        async with transaction(make_sessions(engine), prison) as s:
            result = await s.execute(text(sql), params)
            return list(result.all()) if result.returns_rows else []  # type: ignore[attr-defined]

    return run_sql(db.api, work)


@pytest.fixture
def two_prisons(db: Database) -> Database:
    for prison in ("prison-a", "prison-b", ""):
        query(db.owner, NEW_CALL, p=prison)
    return db


def test_api_sees_only_its_own_prison(two_prisons: Database) -> None:
    db = two_prisons
    seen = "SELECT prison_id FROM calls"
    assert [r.prison_id for r in as_api(db, "prison-a", seen)] == ["prison-a"]
    assert [r.prison_id for r in as_api(db, "prison-b", seen)] == ["prison-b"]
    assert as_api(db, None, seen) == []
    assert as_api(db, "", seen) == []  # an empty setting matches nothing
    changed = "UPDATE calls SET status='complete' WHERE prison_id='prison-b' RETURNING id"
    assert as_api(db, "prison-a", changed) == []
    with pytest.raises(DBAPIError, match="row-level security"):
        as_api(db, "prison-a", NEW_CALL, p="prison-b")
    with pytest.raises(DBAPIError, match="permission denied"):
        as_api(db, "prison-a", "UPDATE calls SET prison_id='prison-b'")


def test_prison_setting_does_not_outlive_its_transaction(two_prisons: Database) -> None:
    async def work() -> list[int]:
        engine = make_engine(two_prisons.api)
        sessions, counts = make_sessions(engine), []
        for prison in ("prison-a", None, "prison-b", None):
            async with transaction(sessions, prison) as s:  # reuses one pooled connection
                counts.append(len((await s.execute(text("SELECT id FROM calls"))).all()))
        await engine.dispose()
        return counts

    assert asyncio.run(work()) == [1, 0, 1, 0]


def test_repository_cannot_read_another_prison(db: Database) -> None:
    record = CallRecord(id=uuid4(), prison_id="prison-b", authority_ref="o",
                        started_at=datetime.now(UTC))

    async def work() -> None:
        api, worker = make_engine(db.api), make_engine(db.worker)
        calls = ApiCalls(make_sessions(api))
        await calls.create(record, "tester")
        assert await calls.get("prison-a", record.id) is None
        assert await calls.get("prison-b", record.id) is not None
        assert await WorkerCalls(make_sessions(worker)).get(record.id) is not None
        await api.dispose()
        await worker.dispose()

    asyncio.run(work())


def test_worker_sees_and_updates_every_prison(two_prisons: Database) -> None:
    worker = two_prisons.worker
    assert len(query(worker, "SELECT id FROM calls")) == 3
    assert len(query(worker, "UPDATE calls SET status='transcribing' RETURNING id")) == 3


@pytest.mark.parametrize("role,sql", [
    ("api", "DELETE FROM calls"), ("api", "TRUNCATE calls"), ("worker", "DELETE FROM calls"),
    ("worker", NEW_CALL.replace(":p", "'prison-a'")), ("api", "DELETE FROM inmates"),
    ("api", "UPDATE approved_contacts SET privileged=false"), ("worker", "SELECT * FROM officers"),
    ("worker", "SELECT * FROM inmates"), ("worker", "SELECT * FROM approved_contacts"),
    ("api", "UPDATE officers SET role='admin'"),
    ("api", "UPDATE audit_log SET actor='x'"), ("api", "DELETE FROM audit_log"),
    ("api", "TRUNCATE audit_log"), ("worker", "UPDATE audit_log SET actor='x'"),
    ("worker", "DELETE FROM audit_log"), ("worker", "TRUNCATE audit_log"),
    ("api", "ALTER TABLE calls DISABLE ROW LEVEL SECURITY"),
    ("api", "DROP TRIGGER audit_lock ON audit_log")])
def test_forbidden(db: Database, role: str, sql: str) -> None:
    with pytest.raises(DBAPIError, match="permission denied|must be owner"):
        query(getattr(db, role), sql)


def test_owner_cannot_change_the_audit_log_either(db: Database) -> None:
    query(db.owner, "INSERT INTO audit_log(actor,action,object,prev_hash,hash) "
          "VALUES ('a','b','c','','h')")
    for sql in ("UPDATE audit_log SET actor='x'", "DELETE FROM audit_log", "TRUNCATE audit_log"):
        with pytest.raises(DBAPIError, match="append-only"):
            query(db.owner, sql)


@pytest.mark.parametrize("columns,values", [
    ("status", "'failed'"),  # failed needs a reason and time
    ("status,failure_reason", "'queued','x'"),
    ("status,monitored,authority_ref", "'queued',true,NULL"),
    ("status,monitored,audio_key", "'queued',false,'k'")])
def test_constraints_refuse(db: Database, columns: str, values: str) -> None:
    base = {"source": "'upload'", "prison_id": "'p'", "authority_ref": "'o'",
            "monitored": "true", "started_at": "now()"}
    base.update(zip(columns.split(","), values.split(",")))
    sql = f"INSERT INTO calls({','.join(base)}) VALUES ({','.join(base.values())})"
    with pytest.raises(IntegrityError):
        query(db.owner, sql)


def test_audit_chain_with_concurrent_writers_and_tampering(db: Database) -> None:
    async def work() -> list[AuditLog]:
        api, worker = make_engine(db.api), make_engine(db.worker)

        async def write(engine: AsyncEngine, n: int) -> None:
            async with transaction(make_sessions(engine)) as s:
                await audit.append(s, "ಅಧಿಕಾರಿ", "upload", f"call:{n}",
                                   {"z": n, "a": [True, None, "ಕರೆ"]})

        await asyncio.gather(*[write(api if n % 2 else worker, n) for n in range(30)])
        owner = make_engine(db.owner)  # the app roles may read only seq and hash
        async with transaction(make_sessions(owner)) as s:
            rows = list(await s.scalars(select(AuditLog).order_by(AuditLog.seq)))
        await owner.dispose()
        await api.dispose()
        await worker.dispose()
        return rows

    rows = asyncio.run(work())
    assert len(rows) == 30 and audit.broken_entry(rows) is None
    assert len({r.prev_hash for r in rows}) == 30  # no fork
    middle = rows[10]
    for field, value in (("detail", {"z": 999}), ("actor", "x"), ("object", "call:x")):
        original = getattr(middle, field)
        setattr(middle, field, value)
        assert audit.broken_entry(rows) == middle.seq
        setattr(middle, field, original)
    assert audit.broken_entry(rows[:10] + rows[11:]) == rows[11].seq  # a removed entry


def test_audit_detail_refuses_decimals() -> None:
    with pytest.raises(TypeError):
        audit.check_detail({"score": 0.5})
