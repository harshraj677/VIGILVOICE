"""What is old enough to delete, and why the rest must stay. Deletes nothing by itself.

    python -m vigilvoice.retention                      the report
    python -m vigilvoice.retention --delete --prison P --proposed-by STAFF --approved-by STAFF

NO PERIOD IS BUILT IN. The law and the department decide them (gaps G8 and G10), and until
RETENTION_..._DAYS is set nothing is ever due. Nothing calls this on a schedule.

Deletion covers the audio of calls only, and needs all of: a period, RETENTION_POLICY_REF,
RETENTION_DELETION_ENABLED, a list of holds that can be read, a supervisor who proposes and an
administrator of the same prison who approves. The names are recorded, not proven: this is an
operator's command, and its safety rests on who may use the server.

Kept whatever its age: a call on the holds list, one that is not finished, one in an incident,
one with a finding that nobody has decided on, or that was confirmed or left unclear. The
audit log is never touched. Transcripts, findings and backups are only reported: the database
refuses changes to the first two, and a backup holds every prison's data.
"""

import argparse
import asyncio
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from . import audit, file_names
from .config import Settings
from .db import make_engine, make_sessions, transaction
from .models import Officer
from .storage import LocalAudioStore

# Reports are made when they are asked for and never stored, so they have no period.
KINDS = ("audio", "transcript", "finding")
BACKUPS = (".dump", ".sql.gz", ".backup")

FACTS = """
SELECT c.id, c.prison_id, c.audio_key, c.audio_sha256,
  c.status IN ('complete','partial','failed')
    AND NOT EXISTS (SELECT 1 FROM live_sessions l WHERE l.call_id = c.id AND l.status <> 'ended')
    AS finished,
  EXISTS (SELECT 1 FROM alerts a JOIN incident_alerts i ON i.alert_id = a.id
          WHERE a.call_id = c.id) AS incident,
  EXISTS (SELECT 1 FROM alerts a WHERE a.call_id = c.id
          AND a.assessment IS DISTINCT FROM 'false_alarm')
  OR EXISTS (SELECT 1 FROM detections d WHERE d.call_id = c.id
          AND NOT EXISTS (SELECT 1 FROM alerts a WHERE a.detection_id = d.id)) AS undecided,
  greatest(c.started_at, c.ended_at, (SELECT max(a.closed_at) FROM alerts a
                                      WHERE a.call_id = c.id)) AS since,
  EXISTS (SELECT 1 FROM transcripts t WHERE t.call_id = c.id) AS has_transcript,
  EXISTS (SELECT 1 FROM detections d WHERE d.call_id = c.id) AS has_finding
FROM calls c"""


class NotAllowed(RuntimeError):
    pass


def holds(cfg: Settings) -> set[UUID]:
    """Calls that must be kept, for a court or an inquiry. A line that cannot be read stops
    everything: it may be the one that matters."""
    if not cfg.retention_holds_path:
        return set()
    try:
        lines = Path(cfg.retention_holds_path).read_text("utf-8").splitlines()
    except (OSError, ValueError) as e:
        raise NotAllowed(f"RETENTION_HOLDS_PATH cannot be read ({type(e).__name__}).") from None
    found = set()
    for number, line in enumerate(lines, 1):
        if word := line.split("#")[0].strip():
            try:
                found.add(UUID(word))
            except ValueError:
                raise NotAllowed(f"Line {number} of the holds list is not a call ID.") from None
    return found


def why_kept(row: Any, days: int | None, held: set[UUID], now: datetime) -> str | None:
    """The first reason to keep it. None: it is due."""
    if row.id in held:
        return "on hold"
    if not row.finished:
        return "not finished"
    if row.incident:
        return "part of an incident"
    if row.undecided:
        return "a finding is open, unclear or confirmed"
    if days is None:
        return "no period is set"
    return None if row.since < now - timedelta(days=days) else "not old enough"


@dataclass
class Report:
    due: dict[str, list[UUID]] = field(default_factory=dict)
    kept: dict[str, Counter[str]] = field(default_factory=dict)
    old_backups: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        out = ["Nothing was deleted. This is a report."]
        for kind in KINDS:
            out.append(f"{kind}: {len(self.due[kind])} due")
            out += [f"  kept, {why}: {n}" for why, n in sorted(self.kept[kind].items())]
        return [*out, f"backups: {len(self.old_backups)} older than their period",
                "reports: none are stored", "audit log: always kept"]


def _periods(cfg: Settings) -> dict[str, int | None]:
    return {"audio": cfg.retention_audio_days, "transcript": cfg.retention_transcript_days,
            "finding": cfg.retention_finding_days}


async def report(cfg: Settings, now: datetime | None = None) -> Report:
    now, held, found = now or datetime.now(UTC), holds(cfg), Report()
    engine = make_engine(cfg.migration_database_url)
    try:
        async with transaction(make_sessions(engine)) as s:
            await s.execute(text("SET TRANSACTION READ ONLY"))
            rows = (await s.execute(text(FACTS))).all()
    finally:
        await engine.dispose()
    store = LocalAudioStore(cfg.audio_storage_path)
    has: dict[str, Callable[[Any], bool]] = {
        "audio": lambda r: bool(r.audio_key) and store.path(r.audio_key).is_file(),
        "transcript": lambda r: bool(r.has_transcript),
        "finding": lambda r: bool(r.has_finding)}
    for kind, days in _periods(cfg).items():
        reasons = {r.id: why_kept(r, days, held, now) for r in rows if has[kind](r)}
        found.due[kind] = [i for i, why in reasons.items() if why is None]
        found.kept[kind] = Counter(why for why in reasons.values() if why)
    if cfg.retention_backup_days is not None and cfg.backup_path.is_dir():
        limit = (now - timedelta(days=cfg.retention_backup_days)).timestamp()
        found.old_backups = sorted(p.name for p in cfg.backup_path.iterdir()
                                   if p.name.endswith(BACKUPS) and p.is_file()
                                   and not p.is_symlink() and p.stat().st_mtime < limit)
    return found


async def _officer(s: AsyncSession, staff_no: str, role: str, prison_id: str) -> Officer:
    found = await s.scalar(select(Officer).where(
        Officer.staff_no == staff_no, Officer.active, Officer.role == role,
        Officer.prison_id == prison_id))
    if found is None:
        raise NotAllowed(f"No active {role} of this prison has the staff number given.")
    return found


async def delete_audio(cfg: Settings, prison_id: str, proposed_by: str, approved_by: str,
                       now: datetime | None = None) -> list[UUID]:
    """Delete the audio that is due in one prison. Returns the calls. Each one is looked at
    again first, and is audited before and after."""
    if not cfg.retention_deletion_enabled:
        raise NotAllowed("RETENTION_DELETION_ENABLED is off.")
    if cfg.retention_audio_days is None or not cfg.retention_policy_ref.strip():
        raise NotAllowed("Set RETENTION_AUDIO_DAYS and RETENTION_POLICY_REF.")
    if not cfg.retention_holds_path:
        raise NotAllowed("Set RETENTION_HOLDS_PATH. The list may be empty, but must exist.")
    now, held, done = now or datetime.now(UTC), holds(cfg), []
    store = LocalAudioStore(cfg.audio_storage_path)
    due = (await report(cfg, now)).due["audio"]
    engine = make_engine(cfg.migration_database_url)
    sessions = make_sessions(engine)
    try:
        async with transaction(sessions) as s:
            who = {"proposedBy": str((await _officer(s, proposed_by, "supervisor", prison_id)).id),
                   "approvedBy": str((await _officer(s, approved_by, "admin", prison_id)).id),
                   "policy": cfg.retention_policy_ref.strip()}
        for call_id in due:
            async with transaction(sessions) as s:
                await s.execute(text("SELECT 1 FROM calls WHERE id = :c FOR UPDATE"),
                                {"c": call_id})
                row = (await s.execute(text(FACTS + " WHERE c.id = :c"), {"c": call_id})).one()
                if row.prison_id != prison_id or why_kept(
                        row, cfg.retention_audio_days, held, now):
                    continue
                key, about = row.audio_key, f"call:{call_id}"
                await audit.append(s, "operator", "retention_delete_approved", about,
                                   {**who, "sha256": row.audio_sha256})
            await asyncio.to_thread(store.delete, key)  # its own key is in the file's header
            await asyncio.to_thread(store.delete, file_names.key_of(call_id))
            async with transaction(sessions) as s:
                await audit.append(s, "operator", "retention_audio_deleted", about, who)
            done.append(call_id)
    finally:
        await engine.dispose()
    return done


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m vigilvoice.retention")
    parser.add_argument("--delete", action="store_true", help="delete the audio that is due")
    parser.add_argument("--prison")
    parser.add_argument("--proposed-by", help="staff number of a supervisor")
    parser.add_argument("--approved-by", help="staff number of an administrator")
    args = parser.parse_args()
    cfg = Settings()
    try:
        if not args.delete:
            print("\n".join(asyncio.run(report(cfg)).lines()))
            return
        if not (args.prison and args.proposed_by and args.approved_by):
            parser.error("--delete needs --prison, --proposed-by and --approved-by")
        done = asyncio.run(delete_audio(cfg, args.prison, args.proposed_by, args.approved_by))
    except NotAllowed as e:
        sys.exit(f"Nothing was deleted. {e}")
    print(f"Deleted the audio of {len(done)} calls. Copies in backups are still there.")


if __name__ == "__main__":
    main()
