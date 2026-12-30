"""The new dashboard with everything real behind it: transcription, AI analysis and live calls.

    cd backend && .venv/bin/python ../deploy/integration/full.py

It runs beside start.py (3010) and touches nothing of it: its own database, vigilvoice_complete,
its own files in backend/var/complete, the API on 8040 and the dashboard on 3040 (API_PORT and
WEB_PORT choose others). Keys come from backend/.env. The first start makes the database and four
invented officers. Recordings are sent to Google Gemini: on a free-tier key use synthetic or acted
audio only.
"""

import asyncio
import importlib.util
import os
import sys
from pathlib import Path

# Not "full": before this took in main, that database got other migrations with the same numbers.
NAME = "complete"
API, WEB = os.environ.get("API_PORT", "8040"), os.environ.get("WEB_PORT", "3040")
os.environ.update(VIGILVOICE_SETUP=NAME, API_PORT=API, WEB_PORT=WEB,
                  DASHBOARD_ORIGIN=f"http://localhost:{WEB}",
                  AUDIO_STORAGE_PATH=f"var/{NAME}/audio", STATE_PATH=f"var/{NAME}/state",
                  AUDIT_CHECKPOINT_PATH=f"var/{NAME}/audit-checkpoints.jsonl",
                  BACKUP_PATH=f"var/{NAME}/backups")
# The default, gemini-3.5-flash-lite, allows 500 free requests a day for every setup on one key, and
# the other setup uses them too. This one was tried with the same prompt: docs/THREAT_DETECTION_RESULTS.md.
os.environ.setdefault("DETECTION_MODEL", "gemini-3.1-flash-lite")
# How the voices sound (backend/docs/VOICE_EMOTION.md), once its model has been made on this computer.
_model = Path(__file__).parents[2] / "backend/var/models/emotion2vec_plus_large/model.onnx"
os.environ.setdefault("EMOTION_ENABLED", "true" if _model.is_file() else "false")
sys.path.insert(0, str(Path(__file__).parent))

import start  # noqa: E402  (it moves to backend/, where .env is)
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from alembic.migration import MigrationContext  # noqa: E402
from alembic.operations import Operations  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.engine import Connection, make_url  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from vigilvoice.config import Settings  # noqa: E402

DATABASE = f"vigilvoice_{NAME}"


async def create(url: str) -> None:
    """Make the database if it is not there. It never drops or empties one."""
    engine = create_async_engine(url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    async with engine.connect() as c:
        if not await c.scalar(text("SELECT 1 FROM pg_database WHERE datname=:n"), {"n": DATABASE}):
            await c.execute(text(f'CREATE DATABASE "{DATABASE}"'))
            print(f"created the database {DATABASE}")
    await engine.dispose()


async def dashboard_access(url: str) -> None:
    """The audit log and accounts screens: proposals/dashboard_access.py, in this database only,
    until the team approves it as a migration."""
    path = start.BACKEND / "proposals" / "dashboard_access.py"
    spec = importlib.util.spec_from_file_location("dashboard_access", path)
    assert spec and spec.loader
    proposal = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(proposal)

    def work(connection: Connection) -> None:
        with Operations.context(MigrationContext.configure(connection)):
            proposal.upgrade()

    engine = create_async_engine(url, poolclass=NullPool)
    async with engine.begin() as c:
        if not await c.scalar(text("SELECT 1 FROM pg_proc WHERE proname='dashboard_audit'")):
            await c.run_sync(work)
    await engine.dispose()


def main() -> None:
    cfg = Settings()
    asyncio.run(create(cfg.migration_database_url))  # through the database in .env
    for key, url in (("DATABASE_URL", cfg.database_url),
                     ("WORKER_DATABASE_URL", cfg.worker_database_url),
                     ("MIGRATION_DATABASE_URL", cfg.migration_database_url)):
        os.environ[key] = make_url(url).set(database=DATABASE).render_as_string(False)
    cfg = Settings()
    command.upgrade(Config("alembic.ini"), "head")
    asyncio.run(dashboard_access(cfg.migration_database_url))
    start.main()


if __name__ == "__main__":
    main()
