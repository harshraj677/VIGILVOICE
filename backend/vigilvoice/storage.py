"""Private storage for original recordings.

Keys are built from the call ID only, never from the uploaded file name.
Originals are written once, hashed while being written and then made read-only.

With RECORDING_KEY_FILE set, new files are encrypted with one key each (recording_crypto.py).
Without it, and for files stored before it was set, they are not: do not put real recordings
here. A SHA-256 is always that of the recording itself, encrypted or not.
"""

import asyncio
import hashlib
import logging
import os
import shutil
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO
from uuid import UUID, uuid4

from .config import Settings
from .errors import TOO_LARGE, ApiError
from .recording_crypto import Damaged, KeyProblem, KeyRing, Opened, Sealer, is_sealed

log = logging.getLogger(__name__)
CHUNK = 1024 * 1024


class Plain:
    """A recording that is stored as it is. Read like Opened."""

    def __init__(self, file: BinaryIO) -> None:
        self._file, self.size = file, os.fstat(file.fileno()).st_size

    def read(self, start: int = 0, end: int | None = None) -> Iterator[bytes]:
        left = (self.size if end is None else min(end, self.size)) - start
        self._file.seek(start)
        while left > 0 and (chunk := self._file.read(min(CHUNK, left))):
            left -= len(chunk)
            yield chunk


class LocalAudioStore:
    def __init__(self, root: Path, warn_percent: float = 80, stop_percent: float = 95,
                 ring: KeyRing | None = None) -> None:
        self.ring = ring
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

        def pieces() -> Iterator[bytes]:
            size = 0
            while chunk := source.read(CHUNK):
                size += len(chunk)
                if size > max_bytes:
                    raise ApiError(413, TOO_LARGE)
                yield chunk

        return key, self.put(key, pieces())

    def put(self, key: str, pieces: Iterator[bytes]) -> str:
        """Write the whole file or nothing, encrypted if there is a key. Returns the SHA-256
        of what was given. Takes the place of a file that is there: callers check first."""
        final = self.path(key)
        temp = final.with_name(f".{uuid4().hex}.part")
        digest = hashlib.sha256()
        try:
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as out:
                sealer = Sealer(out, key, self.ring) if self.ring else None
                for chunk in pieces:
                    digest.update(chunk)
                    (sealer or out).write(chunk)
                if sealer:
                    sealer.finish()
                out.flush()
                os.fsync(out.fileno())
            if final.exists():  # Windows cannot replace a read-only file
                os.chmod(final, stat.S_IRUSR | stat.S_IWUSR)
            os.replace(temp, final)
        finally:
            temp.unlink(missing_ok=True)
        os.chmod(final, stat.S_IRUSR)
        return digest.hexdigest()

    @contextmanager
    def open(self, key: str) -> Iterator[Plain | Opened]:
        """The recording as it was given to us. Raises KeyProblem or Damaged."""
        path = self.path(key)
        with path.open("rb") as f:
            if not is_sealed(path):
                yield Plain(f)
            elif self.ring is None:
                raise KeyProblem("This recording is encrypted and RECORDING_KEY_FILE is not set.")
            else:
                yield Opened(f, key, self.ring)

    def readable(self, key: str, folder: Path) -> Path:
        """A path that another program can read. An encrypted recording is opened into
        `folder`, which the caller removes. A plain one is not copied."""
        path = self.path(key)
        if not is_sealed(path):
            return path
        copy = folder / "original"
        fd = os.open(copy, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as out, self.open(key) as recording:
            for chunk in recording.read():
                out.write(chunk)
        return copy

    async def save_original(self, call_id: UUID, source: BinaryIO, max_bytes: int) -> tuple[str, str]:
        """Return (key, sha256). Runs in a thread so requests are not blocked."""
        return await asyncio.to_thread(self._write, call_id, source, max_bytes)

    def sha256(self, key: str) -> str:
        digest = hashlib.sha256()
        with self.open(key) as recording:
            for chunk in recording.read():
                digest.update(chunk)
        return digest.hexdigest()

    def intact(self, key: str, sha256: str) -> bool:
        """A missing key is an error, not damage: the recording must not be replaced."""
        try:
            return self.sha256(key) == sha256
        except (FileNotFoundError, Damaged):
            return False

    def replace(self, new_key: str, key: str) -> None:
        """Put a checked copy in place of a damaged or missing original."""
        source, target = self.path(new_key), self.path(key)
        if is_sealed(source):  # it is tied to its name, so it is written again
            with self.open(new_key) as recording:
                self.put(key, recording.read())
            self.delete(new_key)
            return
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


def audio_store(cfg: Settings) -> LocalAudioStore:
    """The store these settings describe. A key file that cannot be used stops the start:
    recordings must not be stored unencrypted because of a mistake."""
    ring = KeyRing.load(Path(cfg.recording_key_file)) if cfg.recording_key_file else None
    return LocalAudioStore(cfg.audio_storage_path, cfg.disk_warn_percent, cfg.disk_stop_percent,
                           ring)
