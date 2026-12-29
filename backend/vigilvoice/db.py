"""Engines, sessions and the prison context for row-level security."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import asyncpg  # type: ignore[import-untyped]
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

Sessions = async_sessionmaker[AsyncSession]
API_ROLE, WORKER_ROLE = "vigilvoice_api", "vigilvoice_worker"

# The app roles belong to no other role and own nothing. So one with no
# membership and no dangerous attribute cannot inherit a way round row-level
# security or the audit triggers. Ownership of the database carries ownership of
# the public schema without a membership row, so it is checked by itself.
ROLE_CHECK = """
    SELECT current_user::text AS name, session_user::text AS login,
           r.rolsuper OR r.rolbypassrls OR r.rolcreaterole OR r.rolcreatedb
               OR r.rolreplication AS powerful,
           EXISTS (SELECT 1 FROM pg_auth_members m WHERE m.member = r.oid) AS member,
           EXISTS (SELECT 1 FROM pg_database WHERE datname = current_database() AND datdba = r.oid)
           OR EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'public' AND nspowner = r.oid)
           OR EXISTS (SELECT 1 FROM pg_class WHERE relnamespace = 'public'::regnamespace
                      AND relowner = r.oid)
           OR EXISTS (SELECT 1 FROM pg_proc WHERE pronamespace = 'public'::regnamespace
                      AND proowner = r.oid) AS owner
    FROM pg_roles r WHERE r.rolname = current_user"""


# A database that hangs must not hold requests for ever. The workers set no limit on a
# statement, because they may wait for each other's locks.
CONNECT_S, STATEMENT_S, POOL_S = 5.0, 30.0, 10.0


class UnsafeRole(RuntimeError):
    pass


class OldSchema(RuntimeError):
    pass


async def check_role(connection: Any, expected: str) -> None:
    """Raise unless this asyncpg connection is exactly the restricted role."""
    row = await connection.fetchrow(ROLE_CHECK)
    if row is None or row["name"] != expected or row["login"] != expected:
        raise UnsafeRole(f"The database user must be {expected}.")
    if row["powerful"] or row["member"] or row["owner"]:
        raise UnsafeRole(f"{expected} must have no special attribute, own nothing "
                         "and belong to no other role.")


def make_engine(url: str) -> AsyncEngine:
    """Unchecked. For setup, migrations, audit verification and tests only."""
    if not url:
        raise RuntimeError("Database URL is not set. See backend/.env.example.")
    return create_async_engine(url, pool_pre_ping=True)


def make_app_engine(url: str, role: str) -> AsyncEngine:
    """An engine that checks every new connection before the pool receives it."""
    if not url:
        raise RuntimeError("Database URL is not set. See backend/.env.example.")
    parts = make_url(url)
    limits = {"timeout": CONNECT_S, "command_timeout": STATEMENT_S if role == API_ROLE else None}

    async def connect() -> Any:
        connection = await asyncpg.connect(**parts.translate_connect_args(username="user"),
                                           **{**limits, **parts.query})
        try:
            await check_role(connection, role)
        except BaseException:
            connection.terminate()
            raise
        return connection

    return create_async_engine(url, pool_pre_ping=True, pool_timeout=POOL_S,
                               async_creator=connect)


async def verify(engine: AsyncEngine) -> None:
    """Open one connection now, so that start-up fails if it cannot be checked, and
    compare the tables with this code. The version number alone is not enough: two
    branches have used the same number for different changes."""
    from .models import Base

    needed = {(t.name, c.name) for t in Base.metadata.tables.values() for c in t.columns}
    async with engine.connect() as c:
        rows = await c.execute(text(  # the catalog shows columns the role may not read
            "SELECT c.relname, a.attname FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid "
            "WHERE c.relnamespace = to_regnamespace('public') AND a.attnum > 0 "
            "AND NOT a.attisdropped"))
        missing = needed - {(str(t), str(n)) for t, n in rows}
    if missing:
        names = ", ".join(sorted({t for t, _ in missing}))
        raise OldSchema(f"The database does not match this version of VIGILVOICE ({names}). "
                        "Run python -m vigilvoice.check.")


def make_sessions(engine: AsyncEngine) -> Sessions:
    return async_sessionmaker(engine, expire_on_commit=False)


@asynccontextmanager
async def transaction(sessions: Sessions, prison_id: str | None = None) -> AsyncIterator[AsyncSession]:
    """One transaction. prison_id must come from the signed-in officer."""
    async with sessions() as session, session.begin():
        if prison_id is not None:
            # Ends with the transaction, so a pooled connection cannot keep it.
            await session.execute(text("SELECT set_config('app.prison_id', :p, true)"),
                                  {"p": prison_id})
        yield session
