"""Check the audit chain against checkpoints kept outside the database.

    python -m vigilvoice.verify_audit [--checkpoint PATH]

Reads as the owner. Each successful run appends the newest position and hash to
the checkpoint file. A later run fails if that entry was removed or rewritten.
Anyone who can change both the database and the file can still hide a change,
so keep the file where the database administrator cannot write.
"""

import argparse
import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from . import audit
from .config import Settings
from .db import make_engine, make_sessions, transaction
from .models import AuditLog


async def verify_chain(url: str, checkpoint: Path) -> list[str]:
    """Return the problems found. Add a checkpoint only if there are none."""
    engine = make_engine(url)
    try:
        async with transaction(make_sessions(engine)) as s:
            rows = list(await s.scalars(select(AuditLog).order_by(AuditLog.seq)))
    finally:
        await engine.dispose()
    problems = []
    broken = audit.broken_entry(rows)
    if broken is not None:
        problems.append(f"the chain is broken at seq {broken}")
    hashes = {row.seq: row.hash for row in rows}
    saved = checkpoint.read_text("utf-8").splitlines() if checkpoint.exists() else []
    for number, line in enumerate(saved, 1):
        try:
            point = json.loads(line)
            seq, digest = int(point["seq"]), str(point["hash"])
        except (ValueError, KeyError, TypeError):
            problems.append(f"checkpoint line {number} cannot be read")
            continue
        if hashes.get(seq) != digest:
            problems.append(f"the entry at seq {seq} was removed or rewritten")
    if not problems and rows:
        checkpoint.parent.mkdir(parents=True, exist_ok=True)
        with checkpoint.open("a", encoding="utf-8") as out:
            out.write(json.dumps({"seq": rows[-1].seq, "hash": rows[-1].hash,
                                  "takenAt": datetime.now(UTC).isoformat()}) + "\n")
    return problems


def main() -> None:
    cfg = Settings()
    parser = argparse.ArgumentParser()
    parser.add_argument("--checkpoint", type=Path, default=cfg.audit_checkpoint_path)
    path: Path = parser.parse_args().checkpoint
    if not path.exists():
        print(f"No checkpoint at {path}: removal or rewriting cannot be detected on this run.")
    problems = asyncio.run(verify_chain(cfg.migration_database_url, path))
    for problem in problems:
        print(f"FAILED: {problem}")
    if problems:
        raise SystemExit(1)
    print("The audit chain is consistent.")


if __name__ == "__main__":
    main()
