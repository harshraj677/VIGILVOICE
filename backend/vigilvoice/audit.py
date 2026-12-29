"""Hash-chained audit log. The database blocks changes and deletions."""

import hashlib
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from .models import AuditLog

LOCK = 7  # one writer extends the chain at a time


def check_detail(value: Any) -> None:
    """JSONB can rewrite decimals, which would break the hash."""
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, list):
        for item in value:
            check_detail(item)
    elif isinstance(value, dict) and all(isinstance(k, str) for k in value):
        for item in value.values():
            check_detail(item)
    else:
        raise TypeError(f"audit detail cannot hold {type(value).__name__}")


def digest(prev: str, at: datetime, actor: str, action: str, obj: str,
           detail: dict[str, Any]) -> str:
    payload = json.dumps([prev, at.astimezone(UTC).isoformat(), actor, action, obj, detail],
                         ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


async def append(session: AsyncSession, actor: str, action: str, obj: str,
                 detail: dict[str, Any] | None = None) -> None:
    """Add an entry inside the caller's transaction, so both happen or neither."""
    detail = detail or {}
    check_detail(detail)
    await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": LOCK})
    prev = await session.scalar(
        select(AuditLog.hash).order_by(AuditLog.seq.desc()).limit(1)) or ""
    at = (await session.execute(text("SELECT now()"))).scalar_one()
    session.add(AuditLog(at=at, actor=actor, action=action, object=obj, detail=detail,
                         prev_hash=prev, hash=digest(prev, at, actor, action, obj, detail)))
    await session.flush()


def broken_entry(rows: Sequence[AuditLog]) -> int | None:
    """Return the seq of the first entry that does not fit the chain, or None.

    Rows must be in seq order. Removed entries at the end are only found by
    comparing the last hash with a copy kept elsewhere.
    """
    prev = ""
    for row in rows:
        expected = digest(prev, row.at, row.actor, row.action, row.object, row.detail)
        if row.prev_hash != prev or row.hash != expected:
            return row.seq
        prev = row.hash
    return None
