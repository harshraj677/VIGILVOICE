"""Module 08: retention. No period is built in, and nothing is deleted without approval."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from conftest import Database, query
from test_dashboard import alert, recording

from vigilvoice import audit, file_names
from vigilvoice.config import Settings
from vigilvoice.db import make_engine, make_sessions, transaction
from vigilvoice.models import AuditLog
from vigilvoice.retention import NotAllowed, Report, delete_audio, report
from vigilvoice.storage import LocalAudioStore

NOW = datetime(2026, 12, 1, tzinfo=UTC)
OLD, NEW = "2026-01-01T00:00:00+00:00", "2026-11-25T00:00:00+00:00"
APPROVED = {"retention_audio_days": 90, "retention_policy_ref": "TEST-POLICY",
            "retention_deletion_enabled": True}


@pytest.fixture
def owner(cfg: Settings, db: Database, tmp_path: Path) -> Settings:
    held = tmp_path / "holds"
    held.write_text("# none yet\n")
    return cfg.model_copy(update={"migration_database_url": db.owner, "retention_holds_path":
                                  str(held), "backup_path": tmp_path / "backups"})


def old_call(cfg: Settings, db: Database, at: str = OLD, **more: Any) -> str:
    call = recording(db, at=at, **more)
    key = f"originals/{call}"
    path = LocalAudioStore(cfg.audio_storage_path).path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"invented")
    query(db.owner, "ALTER TABLE calls DISABLE TRIGGER USER")
    query(db.owner, "UPDATE calls SET audio_key=:k, audio_sha256=repeat('a',64), started_at=:a, "
          "ended_at=NULL WHERE id=:c", k=key, c=call, a=datetime.fromisoformat(at))
    query(db.owner, "ALTER TABLE calls ENABLE TRIGGER USER")
    return call


def close(db: Database, call: str, assessment: str) -> None:
    status = "dismissed" if assessment == "false_alarm" else "resolved"
    officer = query(db.owner, "SELECT id FROM officers WHERE staff_no='SUP-A'")[0][0]
    alert(db, call, status=status, assessment=assessment, closed_at=datetime.fromisoformat(OLD),
          closed_by=officer, closure_reason="Checked.", acknowledged_at=datetime.fromisoformat(OLD),
          review_started_at=datetime.fromisoformat(OLD), assigned_to=officer,
          assigned_at=datetime.fromisoformat(OLD))


def look(cfg: Settings) -> Report:
    return asyncio.run(report(cfg, NOW))


def files(cfg: Settings) -> set[str]:
    return {p.name for p in (cfg.audio_storage_path / "originals").iterdir()}


def erase(cfg: Settings, prison: str = "prison-a", by: str = "SUP-A", ok: str = "ADM-A"
          ) -> list[UUID]:
    return asyncio.run(delete_audio(cfg, prison, by, ok, NOW))


def test_without_periods_nothing_is_ever_due(owner: Settings, db: Database) -> None:
    old_call(owner, db, lines=("hello",))
    found = look(owner)
    assert not any(found.due.values()) and not found.old_backups
    assert found.kept["audio"] == {"no period is set": 1}
    assert "Nothing was deleted" in found.lines()[0]
    fresh = Settings(_env_file=None)  # type: ignore[call-arg]
    assert not fresh.retention_deletion_enabled and fresh.retention_audio_days is None


def test_only_old_finished_calls_that_nobody_needs_are_due(owner: Settings, db: Database) -> None:
    due = old_call(owner, db)
    cleared = old_call(owner, db)
    close(db, cleared, "false_alarm")
    old_call(owner, db, at=NEW)
    old_call(owner, db, status="analysing")
    alert(db, old_call(owner, db))  # nobody has looked at it
    close(db, old_call(owner, db), "confirmed")
    close(db, old_call(owner, db), "unclear")
    held = old_call(owner, db)
    Path(owner.retention_holds_path).write_text(f"{held}  # court\n")
    cfg = owner.model_copy(update={"retention_audio_days": 90})
    found = look(cfg)
    assert {str(i) for i in found.due["audio"]} == {due, cleared}
    assert found.kept["audio"] == {"not old enough": 1, "not finished": 1, "on hold": 1,
                                   "a finding is open, unclear or confirmed": 3}
    assert len(files(cfg)) == 8  # looking deletes nothing


def test_transcripts_and_backups_are_only_reported(owner: Settings, db: Database) -> None:
    old_call(owner, db, lines=("hello",))
    owner.backup_path.mkdir()
    dump = owner.backup_path / "old.dump"
    dump.write_bytes(b"x")
    import os
    os.utime(dump, (1, 1))
    found = look(owner.model_copy(update={"retention_transcript_days": 1,
                                          "retention_backup_days": 1}))
    assert len(found.due["transcript"]) == 1 and found.old_backups == ["old.dump"]
    assert dump.exists()


@pytest.mark.parametrize("missing", [
    {"retention_deletion_enabled": False}, {"retention_audio_days": None},
    {"retention_policy_ref": " "}, {"retention_holds_path": ""},
    {"retention_holds_path": "/nowhere/holds"}])
def test_deletion_needs_every_approval(owner: Settings, db: Database,
                                       missing: dict[str, Any]) -> None:
    old_call(owner, db)
    with pytest.raises(NotAllowed):
        erase(owner.model_copy(update={**APPROVED, **missing}))
    assert len(files(owner)) == 1


def test_the_file_name_goes_with_the_audio(owner: Settings, db: Database) -> None:
    due, young = UUID(old_call(owner, db)), UUID(old_call(owner, db, at=NEW))
    store = LocalAudioStore(owner.audio_storage_path)
    for call in (due, young):
        file_names.save(store, call, "ravi.wav")
    assert erase(owner.model_copy(update=APPROVED)) == [due]
    assert file_names.read(store, [due, young]) == {young: "ravi.wav"}


@pytest.mark.parametrize(("by", "ok"), [("ADM-A", "ADM-A"), ("SUP-A", "SUP-A"),
                                        ("MON-A", "ADM-A"), ("SUP-A", "AUD-A"),
                                        ("SUP-A", "NOBODY")])
def test_two_people_with_the_right_roles_approve(owner: Settings, db: Database, by: str,
                                                 ok: str) -> None:
    old_call(owner, db)
    with pytest.raises(NotAllowed):
        erase(owner.model_copy(update=APPROVED), by=by, ok=ok)
    assert len(files(owner)) == 1


def test_a_line_that_is_not_a_call_id_stops_everything(owner: Settings, db: Database) -> None:
    old_call(owner, db)
    Path(owner.retention_holds_path).write_text("the call of 3 May\n")
    with pytest.raises(NotAllowed, match="Line 1"):
        erase(owner.model_copy(update=APPROVED))
    assert len(files(owner)) == 1


def test_approved_deletion_removes_the_audio_and_keeps_the_record(owner: Settings, db: Database
                                                                  ) -> None:
    cfg = owner.model_copy(update=APPROVED)
    gone = old_call(cfg, db, lines=("hello",))
    kept = {old_call(cfg, db, at=NEW), old_call(cfg, db, prison="prison-b")}
    incident = old_call(cfg, db)
    alert(db, incident)
    assert [str(i) for i in erase(cfg)] == [gone]
    assert files(cfg) == kept | {incident}
    assert query(db.owner, "SELECT count(*) FROM transcripts") == [(1,)]
    assert query(db.owner, "SELECT audio_sha256 IS NOT NULL FROM calls WHERE id=:c", c=gone
                 ) == [(True,)]  # still says what was there
    log = query(db.owner, "SELECT action, object FROM audit_log ORDER BY seq")
    assert [tuple(r) for r in log] == [("retention_delete_approved", f"call:{gone}"),
                                       ("retention_audio_deleted", f"call:{gone}")]
    assert erase(cfg) == []  # nothing is left to do

    async def chain() -> int | None:
        engine = make_engine(db.owner)
        try:
            async with transaction(make_sessions(engine)) as s:
                from sqlalchemy import select
                return audit.broken_entry(list(await s.scalars(
                    select(AuditLog).order_by(AuditLog.seq))))
        finally:
            await engine.dispose()

    assert asyncio.run(chain()) is None


def test_a_hold_added_later_is_respected(owner: Settings, db: Database) -> None:
    call = old_call(owner, db)
    Path(owner.retention_holds_path).write_text(call)
    assert erase(owner.model_copy(update=APPROVED)) == [] and files(owner) == {call}
    assert NOW - timedelta(days=90) > datetime.fromisoformat(OLD)
