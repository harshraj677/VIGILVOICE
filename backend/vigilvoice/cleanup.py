"""Find, and with --delete remove, files that nothing uses. Report only by default.

    python -m vigilvoice.cleanup                 report
    python -m vigilvoice.cleanup --delete        remove what the report lists

Looks for:
  - .part files an upload left when it was interrupted;
  - originals no call refers to (a crash between saving the file and the call);
  - worker folders (vigilvoice-work-*) in the temporary directory, left by a crash.
Only files older than --grace-hours (default 24) are touched, so an upload or a
worker still running is never disturbed. A call whose original is missing is
reported, never changed. So is the recording of a live call that was never completed:
it may be the only copy of that call. Each removal is audited. Runs as the worker
role, which sees every prison's calls.
"""

import argparse
import asyncio
import logging
import os
import re
import shutil
import stat
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select

from . import audit
from .config import Settings
from .db import WORKER_ROLE, Sessions, make_app_engine, make_sessions, transaction, verify
from .models import Call
from .storage import LocalAudioStore
from .upload_worker import TEMP_PREFIX

log = logging.getLogger("vigilvoice.cleanup")
ACTOR = "system:cleanup"
ORIGINAL = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


@dataclass
class Found:
    partial_uploads: list[Path] = field(default_factory=list)
    orphans: list[Path] = field(default_factory=list)
    work_folders: list[Path] = field(default_factory=list)
    unexpected: list[Path] = field(default_factory=list)  # reported, never removed
    unfinished: list[Path] = field(default_factory=list)  # live recordings: the same
    missing: list[str] = field(default_factory=list)  # call IDs; reported, never changed

    def removable(self) -> list[Path]:
        return [*self.partial_uploads, *self.orphans, *self.work_folders]


def old(path: Path, cutoff: float) -> bool:
    try:
        return path.stat().st_mtime < cutoff
    except FileNotFoundError:
        return False


async def survey(cfg: Settings, sessions: Sessions, grace_hours: float,
                 temp_root: Path | None = None) -> Found:
    found = Found()
    cutoff = time.time() - grace_hours * 3600
    async with transaction(sessions) as s:
        calls = [(str(i), str(k)) for i, k in await s.execute(
            select(Call.id, Call.audio_key).where(Call.audio_key.is_not(None)))]
        unstored = {str(i) for i in await s.scalars(
            select(Call.id).where(Call.source == "live", Call.audio_key.is_(None)))}
    keys = {key for _, key in calls}
    root = Path(os.path.abspath(cfg.audio_storage_path))
    originals = root / "originals"
    if originals.is_dir():
        for path in sorted(originals.iterdir()):
            key = f"originals/{path.name}"
            if path.name.startswith(".") and path.name.endswith(".part"):
                if old(path, cutoff):
                    found.partial_uploads.append(path)
            elif path.name.endswith(".live") or path.name in unstored:
                if old(path, cutoff):
                    found.unfinished.append(path)
            elif not path.is_file() or not ORIGINAL.match(path.name):
                found.unexpected.append(path)
            elif key not in keys and old(path, cutoff):
                found.orphans.append(path)
    store = LocalAudioStore(root)
    for call_id, key in calls:
        try:
            present = store.path(key).is_file()
        except ValueError:  # a key that leaves the folder: nothing to look at
            present = False
        if not present:
            found.missing.append(call_id)
    temp = temp_root or Path(tempfile.gettempdir())
    for path in sorted(temp.glob(f"{TEMP_PREFIX}*")):
        if path.is_dir() and old(path, cutoff):
            found.work_folders.append(path)
    return found


def _remove(path: Path) -> int:
    """Bytes freed. Originals are read-only, so they are made writable first."""
    if path.is_dir():
        size = sum(p.stat().st_size for p in path.rglob("*") if p.is_file())

        def writable(function: Callable[[str], object], name: str, _: object) -> None:
            os.chmod(name, stat.S_IRWXU)  # read-only on Windows: allow, then try again
            function(name)

        shutil.rmtree(path, onexc=writable)
        return size
    size = path.stat().st_size
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    path.unlink()
    return size


async def remove(sessions: Sessions, found: Found) -> int:
    removed = 0
    for path in found.removable():
        kind = ("orphan_original" if path in found.orphans else
                "partial_upload" if path in found.partial_uploads else "worker_folder")
        name = (f"originals/{path.name}" if kind != "worker_folder" else path.name)
        size = await asyncio.to_thread(_remove, path)
        async with transaction(sessions) as s:
            await audit.append(s, ACTOR, "storage_file_removed", f"file:{name}",
                               {"kind": kind, "bytes": size})
        log.info("removed %s %s (%d bytes)", kind, name, size)
        removed += 1
    return removed


def report(found: Found) -> str:
    lines = [f"partial uploads: {len(found.partial_uploads)}",
             f"originals no call uses: {len(found.orphans)}",
             f"worker folders: {len(found.work_folders)}",
             f"live recordings never completed (left alone): {len(found.unfinished)}",
             f"unexpected files (left alone): {len(found.unexpected)}",
             f"calls whose original is missing (left alone): {len(found.missing)}"]
    lines += [f"  missing: call {c}" for c in found.missing]
    lines += [f"  never completed: {p.name}" for p in found.unfinished]
    lines += [f"  unexpected: {p.name}" for p in found.unexpected]
    return "\n".join(lines)


async def main(delete: bool, grace_hours: float) -> int:
    cfg = Settings()
    engine = make_app_engine(cfg.worker_database_url, WORKER_ROLE)
    try:
        await verify(engine)
        sessions = make_sessions(engine)
        found = await survey(cfg, sessions, grace_hours)
        print(report(found))
        if delete:
            print(f"removed: {await remove(sessions, found)}")
        elif found.removable():
            print("Nothing removed. Run again with --delete to remove the files counted above.")
        return 1 if found.missing else 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="python -m vigilvoice.cleanup")
    parser.add_argument("--delete", action="store_true", help="remove what is found")
    parser.add_argument("--grace-hours", type=float, default=24.0,
                        help="leave anything younger than this (default 24)")
    args = parser.parse_args()
    if args.grace_hours < 1:
        parser.error("--grace-hours must be 1 or more")
    raise SystemExit(asyncio.run(main(args.delete, args.grace_hours)))
