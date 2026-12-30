"""The recording of a live call: a stereo WAV, the inmate left, the outside party right.

It is written straight from the tracks, never from the transcriber's queue, and on the
clock the transcript uses: a line at 12,300 ms is heard 12.3 s into the file. Where
nothing arrived there is silence.

The file grows during the call as originals/<call>.live, so a crash loses about a
second. When the call is closed, by this worker or a later one, it is given its header,
hashed, made read-only and renamed to originals/<call>, where playback finds it like an
uploaded recording. The database takes the hash once (migration 0011).

Only monitored calls have one. The recorder belongs to Ingest, which never joins a
private call, and the database refuses audio on such a call (migration 0001).
With RECORDING_KEY_FILE set it is encrypted when the call is closed. WHILE THE CALL LASTS THE
GROWING FILE IS NOT: only its owner can read it, and it is removed afterwards.
"""

import asyncio
import contextlib
import hashlib
import os
import stat
import struct
from array import array
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, cast
from uuid import UUID

from .live_pipeline import BYTES_PER_MS, RATE
from .livekit_service import SIDES
from .storage import LocalAudioStore, Plain

HEADER_BYTES = 44
STEREO_PER_MS = 2 * BYTES_PER_MS
WRITE_EVERY_S = 1.0


@dataclass(frozen=True)
class Recording:
    key: str
    sha256: str
    duration_ms: int


def header(audio_bytes: int) -> bytes:
    return struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + audio_bytes, b"WAVE", b"fmt ", 16,
                       1, 2, RATE, RATE * 4, 4, 16, b"data", audio_bytes)


class LiveRecorder:
    def __init__(self, store: LocalAudioStore, call_id: UUID) -> None:
        self.store, self.path = store, store.path(f"originals/{call_id}.live")
        self.stop = asyncio.Event()
        self.failed = False
        self._waiting: list[tuple[int, int, bytes]] = []
        self._file: BinaryIO | None = None

    async def open(self) -> None:
        """Before any audio is taken. Fails if the disk is full, or the file is there."""
        try:
            self._file = await asyncio.to_thread(self._create)
        except BaseException:
            self.failed = True
            raise

    def _create(self) -> BinaryIO:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.store.check_space()
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
        file = cast(BinaryIO, os.fdopen(fd, "w+b"))
        file.write(header(0))
        return file

    def write(self, side: str, start_ms: int, pcm: bytes) -> None:
        """Never waits: a slow disk must not hold up the call."""
        self._waiting.append((SIDES.index(side), start_ms, pcm))

    async def run(self) -> None:
        """Write what has come every second, until `stop` is set and all is written."""
        assert self._file is not None
        try:
            last = False
            while not last:
                last = self.stop.is_set()
                waiting, self._waiting = self._waiting, []
                await asyncio.to_thread(self._put, self._file, waiting)
                if not last:
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(self.stop.wait(), WRITE_EVERY_S)
        except BaseException:
            self.failed = True
            raise
        finally:
            await asyncio.to_thread(self._file.close)

    @staticmethod
    def _put(file: BinaryIO, frames: list[tuple[int, int, bytes]]) -> None:
        for channel, start_ms, pcm in frames:
            at, length = HEADER_BYTES + start_ms * STEREO_PER_MS, 2 * len(pcm)
            file.seek(at)  # the other side may be there already, or nothing at all
            both = array("h", file.read(length).ljust(length, b"\0"))
            both[channel::2] = array("h", pcm)
            file.seek(at)
            file.write(both.tobytes())
        file.flush()


class NoRecorder:
    """In the place of LiveRecorder where LIVE_RECORDING_ENABLED is false: keeps nothing."""

    failed = False

    def __init__(self) -> None:
        self.stop = asyncio.Event()

    async def open(self) -> None:
        pass

    def write(self, side: str, start_ms: int, pcm: bytes) -> None:
        pass

    async def run(self) -> None:
        await self.stop.wait()


def complete(store: LocalAudioStore, call_id: UUID) -> Recording | None:
    """Finish the file of a call that is over. Safe to repeat, and after a crash at any
    point. None: no audio was recorded."""
    key = f"originals/{call_id}"
    growing, final = store.path(f"{key}.live"), store.path(key)
    if growing.exists():
        audio = growing.stat().st_size - HEADER_BYTES
        audio -= audio % 4  # a crash can leave half a sample
        if audio <= 0:
            growing.unlink()
            return None
        if final.exists() and not store.ring:
            raise FileExistsError(key)  # a recording is never replaced
        with growing.open("r+b") as f:
            f.truncate(HEADER_BYTES + audio)
            f.write(header(audio))
            f.flush()
            os.fsync(f.fileno())
        if store.ring:
            _seal(store, key, growing)
        else:
            os.replace(growing, final)
    elif not final.exists():
        return None
    os.chmod(final, stat.S_IRUSR)
    with store.open(key) as recording:
        size = recording.size
    return Recording(key, store.sha256(key), (size - HEADER_BYTES) // STEREO_PER_MS)


def _seal(store: LocalAudioStore, key: str, growing: Path) -> None:
    """Encrypt the finished file, then remove it. After a crash in between, both are there."""
    if store.path(key).exists():
        with growing.open("rb") as f:
            if not store.intact(key, hashlib.file_digest(f, "sha256").hexdigest()):
                raise FileExistsError(key)
    else:
        with growing.open("rb") as f:
            store.put(key, Plain(f).read())
    growing.unlink()
