"""PROPOSED, NOT ADOPTED. Add alerts to a database that ran feature/recorded-audio or
feature/live-audio alone.

On those branches 0009 (officer sign-in), 0010 (reprocessing) and 0011 (live recording)
followed 0007. In the merged code 0008 (alerts) comes before them. Such a database says
0009 to 0011 but lacks alerts. `alembic upgrade head` does not notice: it either fails at
0012, or, where 0012 is not adopted, ends without an error and without alerts. The API
then refuses to start. This runs 0008 in one transaction and leaves the number as it is.
It changes no existing row.

In the merged code this file belongs in backend/tools/:

    python tools/adopt_alerts.py            say what it would do
    python tools/adopt_alerts.py --apply    do it. Back up first and stop VIGILVOICE

Then: python -m alembic upgrade head
"""

import argparse
import asyncio
import importlib.util
import sys
from pathlib import Path

from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Connection, text

from vigilvoice.config import Settings
from vigilvoice.db import make_engine

ALERTS = Path(__file__).parent.parent / "migrations" / "versions" / "0008_alerts.py"


class Refused(RuntimeError):
    pass


def check(c: Connection) -> None:
    def has(name: str) -> bool:
        return c.scalar(text("SELECT to_regclass(:t)"), {"t": f"public.{name}"}) is not None

    version = c.scalar(text("SELECT version_num FROM alembic_version")) if has(
        "alembic_version") else None
    if has("alerts"):
        raise Refused("This database already has alerts. Use: python -m alembic upgrade head")
    reprocess = bool(c.scalar(text(
        "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' "
        "AND table_name = 'calls' AND column_name = 'reprocess_requested_at'")))
    recording = bool(c.scalar(text("SELECT to_regproc('public.calls_audio_guard') IS NOT NULL")))
    sign_in = has("officer_sessions")
    right = "0011" if recording else "0010" if reprocess else "0009"
    if sign_in and version != right:
        raise Refused(f"This database says {version} but holds the migrations up to {right}: "
                      "it ran the old numbers. First: "
                      f"python -m alembic stamp {right}   (see CONTRIBUTING.md)")
    if not sign_in:
        raise Refused(f"This database is at {version or 'no migration'}. "
                      "Use: python -m alembic upgrade head")
    if c.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                     "AND usename IN ('vigilvoice_api', 'vigilvoice_worker')")):
        raise Refused("VIGILVOICE is still connected to this database. Stop it first.")


def adopt(c: Connection) -> None:
    check(c)
    with Operations.context(MigrationContext.configure(c)):
        spec = importlib.util.spec_from_file_location("alerts_0008", ALERTS)
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.upgrade()


async def main(url: str, apply: bool) -> None:
    engine = make_engine(url)
    try:
        async with engine.begin() as c:
            await c.run_sync(adopt if apply else check)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    apply = parser.parse_args().apply
    try:
        asyncio.run(main(Settings().migration_database_url, apply))
    except Refused as e:
        sys.exit(str(e))
    print("Done. Now run: python -m alembic upgrade head" if apply else
          "This database can be adopted. Back it up, then run this again with --apply.")
