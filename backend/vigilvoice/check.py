"""Is this machine ready? Changes nothing and never prints a setting's value.

    python -m vigilvoice.check

Errors stop a process from starting; notes say what will be switched off.
"""

import argparse
import asyncio
import os
import re
import shutil
from collections import Counter
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from .config import Settings
from .db import API_ROLE, WORKER_ROLE, make_engine
from .livekit_service import check_origin, check_url, configured
from .posture import controls
from .providers import Task, chosen, model_of, usable
from .providers import configured as set_up
from .storage import audio_store

VERSIONS = Path(__file__).parent.parent / "migrations" / "versions"
EXAMPLE = "CHANGE_ME"


def _database(name: str, url: str, role: str | None) -> list[str]:
    if not url:
        return [f"{name} is not set. See backend/.env.example."]
    try:
        parts = make_url(url)
    except ArgumentError:
        return [f"{name} is not a database address. See backend/.env.example."]
    if parts.drivername != "postgresql+asyncpg":
        return [f"{name} must start with postgresql+asyncpg://."]
    if parts.password == EXAMPLE:
        return [f"{name} still has the example password."]
    if role and parts.username != role:
        return [f"{name} must use the database user {role}."]
    return []


def api_problems(cfg: Settings) -> list[str]:
    found = _database("DATABASE_URL", cfg.database_url, API_ROLE)
    if cfg.dev_auth and cfg.app_env != "development":
        found.append("DEV_AUTH is allowed only with APP_ENV=development.")
    if cfg.api_docs and cfg.app_env != "development":
        found.append("API_DOCS is allowed only with APP_ENV=development.")
    for rule in (check_url, check_origin, audio_store):
        try:
            rule(cfg)
        except RuntimeError as e:
            found.append(str(e))
    return found


def worker_problems(cfg: Settings) -> list[str]:
    return _database("WORKER_DATABASE_URL", cfg.worker_database_url, WORKER_ROLE)


def missing(cfg: Settings, provider: str, task: Task) -> str:
    """Which setting to look at. Never its value."""
    switch = "DETECTION_ENABLED" if task == "detection" else f"{provider}_{task.upper()}_ENABLED"
    on = getattr(cfg, switch.lower())
    return f"{switch} is off." if not on else f"{provider}_API_KEY is empty."


def notes(cfg: Settings) -> list[str]:
    found = []
    if not configured(cfg):
        found.append("LiveKit is not set up: no live calls.")
    if not cfg.dashboard_origin:
        found.append("DASHBOARD_ORIGIN is empty: no browser can use live updates.")
    tasks: tuple[tuple[Task, str], ...] = (
        ("live", "Live transcription"), ("file", "Transcription of recordings"),
        ("detection", "Threat detection"))
    for task, what in tasks:
        names, first = usable(cfg, task), chosen(cfg, task)
        if not set_up(cfg, first, task):
            found.append(f"{what}: {first} is not set up. {missing(cfg, first, task)}")
        if names:
            found.append(f"{what}: " + ", then ".join(
                f"{n} ({model_of(cfg, task, n)})" for n in names) + ".")
    if not cfg.emotion_enabled:
        found.append("EMOTION_ENABLED is off: reports say nothing about the voices.")
    elif not (cfg.emotion_model_path / "model.onnx").is_file():
        found.append("EMOTION_ENABLED is on but its model is missing. Run: "
                     "python tools/make_emotion_model.py")
    if shutil.which(cfg.ffmpeg_path) is None:
        found.append("ffmpeg was not found: recordings cannot be converted.")
    if cfg.dev_auth:
        found.append("DEV_AUTH is on. It is not authentication: synthetic data only.")
    return found


def open_to_others(folder: Path) -> list[str]:
    """Files with secrets or call data that other accounts on this machine can read."""
    if os.name != "posix":
        return []
    paths = [folder / ".env", *(folder / "var" / "backups").glob("*")]
    return [str(p.relative_to(folder)) for p in paths
            if p.is_file() and p.stat().st_mode & 0o077]


def newest(folder: Path = VERSIONS) -> tuple[str | None, list[str]]:
    """The last migration in the folder, and what is wrong with the order."""
    ids: list[str] = []
    after: list[str] = []
    for path in sorted(folder.glob("*.py")):
        source = path.read_text("utf-8")
        for name, into in (("revision", ids), ("down_revision", after)):
            if match := re.search(rf'^{name} = "([^"]+)"', source, re.M):
                into.append(match[1])
    problems = [f"{n} migrations are numbered {i}. Give each its own number."
                for i, n in Counter(ids).items() if n > 1]
    ends = sorted(set(ids) - set(after))
    if len(ends) != 1:
        problems.append(f"The migrations end in {len(ends)} places. They must form one line.")
    return (ends[0] if len(ends) == 1 else None), problems


async def database_problems(cfg: Settings) -> list[str]:
    """Reads the version as the owner. Applies nothing."""
    if wrong := _database("MIGRATION_DATABASE_URL", cfg.migration_database_url, None):
        return wrong
    head, problems = newest()
    engine = make_engine(cfg.migration_database_url)
    try:
        async with asyncio.timeout(10), engine.connect() as c:
            has = await c.scalar(text("SELECT to_regclass('public.alembic_version')"))
            now = await c.scalar(text("SELECT version_num FROM alembic_version")) if has else None
    except Exception as e:  # the type only: the message may hold the address
        return [*problems, f"The database does not answer ({type(e).__name__}). "
                           "Is Docker running?"]
    finally:
        await engine.dispose()
    if head and now != head:
        problems.append(f"The database is at migration {now or 'none'}, the code needs {head}. "
                        "Back it up, then run: python -m alembic upgrade head")
    return problems


def main() -> None:
    argparse.ArgumentParser(prog="python -m vigilvoice.check",
                            description=__doc__).parse_args()
    cfg = Settings()
    problems = [*api_problems(cfg), *worker_problems(cfg), *asyncio.run(database_problems(cfg))]
    for line in problems:
        print(f"ERROR  {line}")
    for line in notes(cfg):
        print(f"note   {line}")
    for name in open_to_others(VERSIONS.parent.parent):
        print(f"note   {name} can be read by other accounts on this machine. Run: chmod 600 {name}")
    for c in controls(cfg, bool(cfg.recording_key_file)):
        if c.state != "on":
            print(f"note   {c.name}: {c.state}. {c.detail}")
    if problems:
        raise SystemExit(1)
    print("Ready.")


if __name__ == "__main__":
    main()
