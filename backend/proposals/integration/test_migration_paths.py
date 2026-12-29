"""PROPOSED. For the merged code, as backend/tests/test_migration_paths.py: every database
that exists today reaches the same schema, and no row changes on the way."""

import asyncio
import re
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from conftest import OFFICERS, ROOT, Database, make_database, query
from test_dashboard import alert, recording

from vigilvoice import audit
from vigilvoice.db import (API_ROLE, WORKER_ROLE, OldSchema, make_app_engine, make_engine,
                           make_sessions, transaction, verify)
from vigilvoice.verify_audit import verify_chain

sys.path.insert(0, str(ROOT / "tools"))
from adopt_alerts import Refused, main  # type: ignore[import-not-found]  # noqa: E402


@pytest.fixture
def base() -> Iterator[Database]:
    yield from make_database()


def without_alerts(db: Database, folder: Path) -> Config:
    """The migrations as they are on feature/recorded-audio (to 0010) and feature/live-audio
    (to 0011): 0009 follows 0007."""
    shutil.copytree(ROOT / "migrations", folder / "migrations")
    versions = folder / "migrations" / "versions"
    for name in ("0008_alerts.py", "0012_dashboard_access.py"):  # 0012 may not be adopted
        (versions / name).unlink(missing_ok=True)
    sign_in = versions / "0009_officer_sign_in.py"
    sign_in.write_text(sign_in.read_text("utf-8").replace(
        'down_revision = "0008"', 'down_revision = "0007"'), "utf-8")
    config = db.alembic()
    config.set_main_option("script_location", str(folder / "migrations"))
    return config


def fill(db: Database, alerts: bool = True) -> None:
    for staff, role, prison, active in OFFICERS:
        query(db.owner, "INSERT INTO officers(staff_no,name,role,prison_id,active) "
              "VALUES (:s,'t',:r,:p,:a)", s=staff, r=role, p=prison, a=active)
    for prison in ("prison-a", "prison-b"):
        call = recording(db, prison, ("Hello", "Synthetic words"))
        if alerts:
            alert(db, call, prison)

    async def log() -> None:
        engine = make_engine(db.owner)
        async with transaction(make_sessions(engine)) as s:
            for i in range(3):
                await audit.append(s, "test", f"entry-{i}", "none")
        await engine.dispose()

    asyncio.run(log())


def rows(db: Database) -> dict[str, Any]:
    """Every row of every table. The columns that a migration adds are left out."""
    tables = [r[0] for r in query(db.owner, "SELECT tablename FROM pg_tables WHERE "
                                  "schemaname='public' AND tablename <> 'alembic_version'")]
    return {t: sorted(str(r[0]) for r in query(
        db.owner, f"SELECT to_jsonb(t) - 'reprocess_requested_at' FROM {t} t")) for t in tables}


def schema(db: Database) -> list[str]:
    """Tables, constraints, policies, triggers and grants, as pg_dump writes them."""
    done = subprocess.run(["docker", "exec", "vigilvoice-pg", "pg_dump", "-U", "postgres",
                           "--schema-only", db.name], capture_output=True, text=True)
    if done.returncode:
        pytest.skip("needs the vigilvoice-pg container")
    return [line for line in done.stdout.splitlines()
            if line.strip() and not re.match(r"--|\\(un)?restrict", line)]


@pytest.fixture(scope="module")
def clean() -> Iterator[list[str]]:
    for db in make_database():
        command.upgrade(db.alembic(), "head")
        yield schema(db)


def arrived(db: Database, before: dict[str, Any], clean: list[str], points: Path) -> None:
    after = rows(db)
    assert {t: after[t] for t in before} == before
    assert schema(db) == clean

    async def usable() -> None:
        for url, role in ((db.api, API_ROLE), (db.worker, WORKER_ROLE)):
            engine = make_app_engine(url, role)
            await verify(engine)
            await engine.dispose()

    asyncio.run(usable())
    assert asyncio.run(verify_chain(db.owner, points)) == []


def sign_ins(db: Database) -> None:
    query(db.owner, "INSERT INTO officer_credentials(officer_id,password_hash) "
          "SELECT id, 'scrypt$synthetic' FROM officers")
    query(db.owner, "INSERT INTO officer_sessions(token_hash,officer_id,expires_at) "
          "SELECT repeat('a',64), id, now() + interval '1 hour' FROM officers LIMIT 1")


def starts(db: Database) -> None:
    async def go() -> None:
        engine = make_app_engine(db.api, API_ROLE)
        try:
            await verify(engine)
        finally:
            await engine.dispose()

    asyncio.run(go())


@pytest.mark.parametrize("start", ["0007", "0008", "0009", "0010", "0011"])
def test_a_database_in_the_agreed_order_upgrades(base: Database, clean: list[str],
                                                 start: str, tmp_path: Path) -> None:
    """0007 is main, 0008 is Module 04, and the others are the merged code itself."""
    command.upgrade(base.alembic(), start)
    fill(base, alerts=start != "0007")
    if start > "0008":
        sign_ins(base)
    before = rows(base)
    with pytest.raises(Refused, match="upgrade head"):
        asyncio.run(main(base.owner, True))
    command.upgrade(base.alembic(), "head")
    arrived(base, before, clean, tmp_path / "points")


@pytest.mark.parametrize("start,old_numbers", [
    ("0009", False), ("0009", True), ("0010", False), ("0010", True), ("0011", False)])
def test_a_database_without_alerts_is_adopted(base: Database, clean: list[str], start: str,
                                              old_numbers: bool, tmp_path: Path) -> None:
    command.upgrade(without_alerts(base, tmp_path), start)
    fill(base, alerts=False)
    sign_ins(base)
    before = rows(base)
    if old_numbers:  # as pushed for a few hours on 29 December
        query(base.owner, "UPDATE alembic_version SET version_num = :v",
              v=f"{int(start) - 1:04}")
        with pytest.raises(Refused, match=f"stamp {start}"):
            asyncio.run(main(base.owner, True))
        command.stamp(base.alembic(), start)
    with pytest.raises(OldSchema):  # the merged API will not start
        starts(base)
    asyncio.run(main(base.owner, False))  # says yes, changes nothing
    assert rows(base) == before
    asyncio.run(main(base.owner, True))
    command.upgrade(base.alembic(), "head")
    arrived(base, before, clean, tmp_path / "points")
    with pytest.raises(Refused):
        asyncio.run(main(base.owner, True))


@pytest.mark.parametrize("start", ["0010", "0011"])
def test_without_adoption_the_missing_alerts_are_noticed(base: Database, start: str,
                                                         tmp_path: Path) -> None:
    command.upgrade(without_alerts(base, tmp_path), start)
    if list((ROOT / "migrations/versions").glob("0012_*.py")):
        with pytest.raises(Exception, match="alerts. does not exist"):
            command.upgrade(base.alembic(), "head")
    else:  # Alembic reports success, so only the check at start notices
        command.upgrade(base.alembic(), "head")
    with pytest.raises(OldSchema, match="alert"):
        starts(base)


def test_adoption_waits_until_the_services_are_stopped(base: Database, tmp_path: Path) -> None:
    command.upgrade(without_alerts(base, tmp_path), "0011")

    async def go() -> None:
        engine = make_app_engine(base.api, API_ROLE)
        async with engine.connect():
            with pytest.raises(Refused, match="Stop it first"):
                await main(base.owner, True)
        await engine.dispose()

    asyncio.run(go())
