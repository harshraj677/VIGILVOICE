"""Which code a running program has: so that an old one is seen, and not guessed at.

CONTRACT goes up when the dashboard needs something that an older API does not have. BUILD is
a hash of the package's files as they were when this program started. A program keeps the code
it started with, so two that differ are not the same version, whatever is on the disk now.
"""
import hashlib
from datetime import UTC, datetime
from pathlib import Path

CONTRACT = 2  # dashboard/src/lib/version.ts has the same number


def fingerprint(folder: Path) -> str:
    found = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.suffix in (".py", ".json")):
        found.update(path.relative_to(folder).as_posix().encode() + b"\0")
        found.update(path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return found.hexdigest()[:12]


BUILD = fingerprint(Path(__file__).parent)
STARTED = datetime.now(UTC)
