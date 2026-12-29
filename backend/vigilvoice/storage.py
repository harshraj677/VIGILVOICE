"""Private storage for original recordings.

Keys are built from the call ID only, never from the uploaded file name.
Originals are written once, hashed while being written and then made read-only.

PENDING: encryption at rest with one key per recording (M1-02). Files are
stored unencrypted, so do not put real recordings here.
"""

import asyncio
import hashlib
import logging
import os
import shutil
import stat
from pathlib import Path
from typing import BinaryIO
from uuid import UUID, uuid4

from .errors import TOO_LARGE, ApiError

log = logging.getLogger(__name__)
CHUNK = 1024 * 1024


class LocalAudioStore:
    def __init__(self, root: Path, warn_percent: float = 80, stop_percent: float = 95) -> None:
        self.root = Path(os.path.abspath(root))
        self.warn_percent = warn_percent
        self.stop_percent = stop_percent

    def path(self, key: str) -> Path:
        # Not resolve(): on Windows it can change form while the folder is being made.
        path = Path(os.path.normpath(self.root / key))
        if not path.is_relative_to(self.root):
            raise ValueError("audio key leaves the storage folder")
        return path

    def _percent_used(self) -> float:
        usage = shutil.disk_usage(self.root)
        return 100 * (usage.total - usage.free) / usage.total

    def full(self) -> bool:
        self.root.mkdir(parents=True, exist_ok=True)
        return self._percent_used() >= self.stop_percent

    def check_space(self) -> None:
        percent = self._percent_used()
        if percent >= self.stop_percent:
            log.error("audio disk %.0f%% full, refusing new recordings", percent)
            raise ApiError(503, "Storage is full. New recordings cannot be saved.")
        if percent >= self.warn_percent:
            log.warning("audio disk %.0f%% full", percent)

    def _write(self, call_id: UUID, source: BinaryIO, max_bytes: int) -> tuple[str, str]:
        key = f"originals/{call_id}"
        final = self.path(key)
        final.parent.mkdir(parents=True, exist_ok=True)
        self.check_space()
        if final.exists():
            raise FileExistsError(key)
        temp = final.with_name(f".{uuid4().hex}.part")
        digest, size = hashlib.sha256(), 0
        try:
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as out:
                while chunk := source.read(CHUNK):
                    size += len(chunk)
                    if size > max_bytes:
                        raise ApiError(413, TOO_LARGE)
                    digest.update(chunk)
                    out.write(chunk)
                out.flush()
                os.fsync(out.fileno())
            os.replace(temp, final)
        finally:
            temp.unlink(missing_ok=True)
        os.chmod(final, stat.S_IRUSR)
        return key, digest.hexdigest()

    async def save_original(self, call_id: UUID, source: BinaryIO, max_bytes: int) -> tuple[str, str]:
        """Return (key, sha256). Runs in a thread so requests are not blocked."""
        return await asyncio.to_thread(self._write, call_id, source, max_bytes)

    def sha256(self, key: str) -> str:
        with self.path(key).open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()

    def intact(self, key: str, sha256: str) -> bool:
        try:
            return self.sha256(key) == sha256
        except FileNotFoundError:
            return False

    def replace(self, new_key: str, key: str) -> None:
        """Put a checked copy in place of a damaged or missing original."""
        source, target = self.path(new_key), self.path(key)
        if target.exists():  # Windows cannot replace a read-only file
            os.chmod(target, stat.S_IRUSR | stat.S_IWUSR)
        os.chmod(source, stat.S_IRUSR | stat.S_IWUSR)
        os.replace(source, target)
        os.chmod(target, stat.S_IRUSR)

    def delete(self, key: str) -> None:
        """Only for a new copy that will not be used."""
        path = self.path(key)
        if path.exists():
            os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
            path.unlink()
