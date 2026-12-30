"""Every database that exists today reaches the same schema, and no row changes on the
way."""

import asyncio
import re
import shutil
import subprocess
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

NEWER = ("0012", "0013", "0014", "0015", "0016", "0017", "0018", "0019")


@pytest.fixture
def base() -> Iterator[Database]:
    yield from make_database()


def module_04(db: Database, folder: Path) -> Config:
    """The migrations as they were on feature/module-04-alerts: 0008 follows 0007."""
    shutil.copytree(ROOT / "migrations", folder / "migrations")
    versions = folder / "migrations" / "versions"
    for later in ("0009", "0010", "0011", *NEWER):  # 0012 may not be adopted
        for file in versions.glob(f"{later}_*.py"):
            file.unlink()
    alerts = versions / "0008_alerts.py"
    alerts.write_text(alerts.read_text("utf-8").replace(
        'down_revision = "0011"', 'down_revision = "0007"'), "utf-8")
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
    added = ("reprocess_requested_at,analysis_requested_at,run,summary,limits,explicitness,target,"
             "time_reference,uncertainty,review_steps,translation,translation_unsure")
    tables = [r[0] for r in query(db.owner, "SELECT tablename FROM pg_tables WHERE "
                                  "schemaname='public' AND tablename <> 'alembic_version'")]
    return {t: sorted(str(r[0]) for r in query(
        db.owner, f"SELECT to_jsonb(t) - string_to_array('{added}', ',') FROM {t} t"))
        for t in tables}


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


@pytest.mark.parametrize("start", ["0007", "0009", "0010", "0011", "0008", *NEWER[1:]])
def test_a_database_from_main_upgrades(base: Database, clean: list[str], start: str,
                                       tmp_path: Path) -> None:
    """0008 comes after 0011, 0013 after 0008, and the rest in order."""
    command.upgrade(base.alembic(), start)
    fill(base, alerts=start in ("0008", *NEWER))
    if start != "0007":
        sign_ins(base)
    before = rows(base)
    command.upgrade(base.alembic(), "head")
    arrived(base, before, clean, tmp_path / "points")


def test_a_module_04_database_goes_back_to_0007_first(base: Database, clean: list[str],
                                                      tmp_path: Path) -> None:
    """The steps in CONTRIBUTING.md, for a database without alerts."""
    old = module_04(base, tmp_path)
    command.upgrade(old, "head")
    fill(base, alerts=False)
    before = {t: r for t, r in rows(base).items() if not t.startswith(("alert", "incident"))}
    command.downgrade(old, "0007")
    command.upgrade(base.alembic(), "head")
    arrived(base, before, clean, tmp_path / "points")


def test_going_back_never_loses_an_alert(base: Database, tmp_path: Path) -> None:
    old = module_04(base, tmp_path)
    command.upgrade(old, "head")
    fill(base)
    before = rows(base)
    with pytest.raises(RuntimeError, match="there are alerts"):
        command.downgrade(old, "0007")
    assert rows(base) == before


def test_a_skipped_step_is_noticed_at_start(base: Database, tmp_path: Path) -> None:
    """Alembic takes 0009 to 0011 as done and reports no problem. The API does not start."""
    command.upgrade(module_04(base, tmp_path), "head")
    command.upgrade(base.alembic(), "head")
    with pytest.raises(OldSchema, match="officer_credentials"):
        starts(base)
