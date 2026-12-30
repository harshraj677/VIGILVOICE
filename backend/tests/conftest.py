"""Tests that need a database use a real PostgreSQL.

They create vigilvoice_test_<random>, run the migration in it and drop it
afterwards. The development database is not touched.
"""

import asyncio
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path
from typing import Any, TypeVar
from uuid import NAMESPACE_URL, uuid4, uuid5

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from vigilvoice.api import create_app
from vigilvoice.config import Settings
from vigilvoice.setup_db import create_roles

ROOT = Path(__file__).parent.parent
DEV = {"x-dev-officer": "MON-A"}
WAV_HEAD = b"RIFF\x24\x00\x00\x00WAVEfmt "
AUDIO = WAV_HEAD + b"\x00" * 100
FORM = {"authorityRef": "ORDER-1", "notLegalCall": "true"}
LOCAL = "http://127.0.0.1"
T = TypeVar("T")
OFFICERS = [("MON-A", "monitor", "prison-a", True), ("MON-B", "monitor", "prison-b", True),
            ("SUP-A", "supervisor", "prison-a", True), ("AUD-A", "auditor", "prison-a", True),
            ("ADM-A", "admin", "prison-a", True), ("OFF-A", "monitor", "prison-a", False)]


def send(client: TestClient, content: bytes = AUDIO, data: dict[str, str] | None = None,
         headers: dict[str, str] | None = None, name: str = "call.wav",
         key: str | None = None) -> Any:
    """Upload. Without `key`, the same content, fields and officer give the same key."""
    data = FORM if data is None else data
    headers = dict(DEV if headers is None else headers)
    meant = repr((content, sorted(data.items()), headers.get("x-dev-officer")))
    headers.setdefault("Idempotency-Key", key or str(uuid5(NAMESPACE_URL, meant)))
    return client.post("/v1/recordings", headers=headers, data=data,
                       files={"file": (name, content, "audio/wav")})


def run_sql(url: str, work: Callable[[AsyncEngine], Awaitable[T]]) -> T:
    async def go() -> T:
        engine = create_async_engine(url, poolclass=NullPool)
        try:
            return await work(engine)
        finally:
            await engine.dispose()

    return asyncio.run(go())


def query(url: str, sql: str, **params: Any) -> list[Any]:
    async def work(engine: AsyncEngine) -> list[Any]:
        async with engine.begin() as c:
            result = await c.execute(text(sql), params)
            return list(result.all()) if result.returns_rows else []

    return run_sql(url, work)


class Database:
    def __init__(self, base: Settings, name: str) -> None:
        def at(url: str) -> str:
            return make_url(url).set(database=name).render_as_string(hide_password=False)

        self.name = name
        self.owner = at(base.test_database_url)
        self.api = at(base.database_url)
        self.worker = at(base.worker_database_url)

    def alembic(self) -> Config:
        config = Config(str(ROOT / "alembic.ini"))
        config.set_main_option("script_location", str(ROOT / "migrations"))
        config.attributes["url"] = self.owner
        return config


def make_database() -> Iterator[Database]:
    base = Settings(_env_file=ROOT / ".env")  # type: ignore[call-arg]
    if not (base.test_database_url and base.database_url and base.worker_database_url):
        pytest.fail("Set TEST_DATABASE_URL, DATABASE_URL and WORKER_DATABASE_URL", pytrace=False)
    db = Database(base, f"vigilvoice_test_{uuid4().hex[:10]}")

    async def admin(sql: str) -> None:
        engine = create_async_engine(base.test_database_url, isolation_level="AUTOCOMMIT",
                                     poolclass=NullPool)
        async with engine.connect() as c:
            await c.execute(text(sql))
        await engine.dispose()

    asyncio.run(admin(f'CREATE DATABASE "{db.name}"'))
    try:
        asyncio.run(create_roles(base.model_copy(update={"migration_database_url": db.owner})))
        yield db
    finally:
        asyncio.run(admin(f'DROP DATABASE "{db.name}" WITH (FORCE)'))


@pytest.fixture(scope="session")
def migrated() -> Iterator[Database]:
    for db in make_database():
        command.upgrade(db.alembic(), "head")
        for staff, role, prison, active in OFFICERS:
            query(db.owner, "INSERT INTO officers(staff_no,name,role,prison_id,active) "
                  "VALUES (:s,'t',:r,:p,:a)", s=staff, r=role, p=prison, a=active)
        yield db


@pytest.fixture
def db(migrated: Database) -> Database:
    """The shared test database, with no calls and an empty audit log."""
    for table in ("incident_alerts", "incident_history", "incidents", "alert_history", "alerts",
                  "live_events", "officer_sessions", "officer_credentials",
                  "detection_evidence", "detections", "detection_jobs",
                  "report_translations", "voice_emotions", "calls",
                  "approved_contacts", "inmates", "code_word_history", "code_words"):
        query(migrated.owner, f"DELETE FROM {table}")
    query(migrated.owner, "ALTER TABLE audit_log DISABLE TRIGGER USER")
    query(migrated.owner, "TRUNCATE audit_log")
    query(migrated.owner, "ALTER TABLE audit_log ENABLE TRIGGER USER")
    return migrated


@pytest.fixture
def cfg(tmp_path: Path, db: Database) -> Settings:
    return Settings(_env_file=None, audio_storage_path=tmp_path / "audio",  # type: ignore[call-arg]
                    state_path=tmp_path / "state", redis_url="", dev_auth=True,
                    app_env="development", audit_checkpoint_path=tmp_path / "checkpoints.jsonl",
                    database_url=db.api, worker_database_url=db.worker,
                    max_upload_bytes=200_000, disk_stop_percent=101)


@pytest.fixture
def client(cfg: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(cfg), base_url=LOCAL, client=("127.0.0.1", 5000)) as c:
        yield c
