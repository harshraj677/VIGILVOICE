"""Recordings encrypted on disk, each with its own key.

    python -m vigilvoice.recording_crypto new-key PATH    make a key file

AES-256-GCM from the `cryptography` package does all the encryption. A recording is cut into
pieces, so that playback can start in the middle, and the pieces are numbered in the nonce in
the way known as STREAM (Hoang, Reyhanitabar, Rogaway and Vizar, 2015): a piece that is
changed, moved, repeated or missing at the end is refused.

Each file has a new random key. That key is stored in the file's header, itself encrypted
with the master key from RECORDING_KEY_FILE. The header and the pieces are also tied to the
file's name, so one recording cannot be put in the place of another.

The key file holds one base64 key on each line. The first encrypts; the others can only open
older recordings. It must be readable by its owner alone. WHOEVER LOSES IT LOSES THE
RECORDINGS: keep a copy apart from the backups of the recordings. A key management service
is not connected.
"""

import argparse
import base64
import hashlib
import os
import secrets
import stat
import struct
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"VVREC\x00\x00\x01"
KEY_BYTES, TAG, PIECE = 32, 16, 64 * 1024
# magic, master key id, nonce of the wrapped key, wrapped key, nonce prefix
HEADER = struct.Struct(">8s8s12s48s7s")
MAX_PIECES = 2**32


class KeyProblem(RuntimeError):
    """The key file cannot be used, or does not hold the key of this recording."""


class Damaged(RuntimeError):
    """This is not what was stored: it was changed, cut short or moved."""


def key_id(key: bytes) -> bytes:
    return hashlib.sha256(b"vigilvoice key id" + key).digest()[:8]


@dataclass(frozen=True)
class KeyRing:
    keys: dict[bytes, bytes] = field(repr=False)  # never in a log
    first: bytes = field(repr=False)

    @classmethod
    def of(cls, *keys: bytes) -> "KeyRing":
        if not keys or any(len(k) != KEY_BYTES for k in keys):
            raise KeyProblem("A recording key must have 32 bytes.")
        if len(set(keys)) != len(keys):
            raise KeyProblem("The key file holds the same key twice.")
        return cls({key_id(k): k for k in keys}, key_id(keys[0]))

    @classmethod
    def load(cls, path: Path) -> "KeyRing":
        """Messages name the problem and never the contents."""
        try:
            fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        except OSError as e:
            raise KeyProblem(f"RECORDING_KEY_FILE cannot be read ({type(e).__name__}).") from None
        with os.fdopen(fd, "rb") as f:
            info = os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise KeyProblem("RECORDING_KEY_FILE is not a file.")
            if os.name == "posix" and info.st_mode & 0o077:
                raise KeyProblem("RECORDING_KEY_FILE can be read by other accounts. "
                                 "Run: chmod 600 on it.")
            lines = f.read(64 * 1024).split()
        try:
            keys = [base64.b64decode(line, validate=True) for line in lines]
        except ValueError:
            raise KeyProblem("RECORDING_KEY_FILE does not hold base64 keys.") from None
        return cls.of(*keys)


def _nonce(prefix: bytes, number: int, last: bool) -> bytes:
    if number >= MAX_PIECES:
        raise ValueError("the recording is too long")
    return prefix + struct.pack(">I?", number, last)


class Sealer:
    """Write a recording, encrypted, to `out`. Call finish(), or it cannot be opened."""

    def __init__(self, out: BinaryIO, name: str, ring: KeyRing) -> None:
        key, wrap, self._prefix = (secrets.token_bytes(n) for n in (KEY_BYTES, 12, 7))
        start = MAGIC + ring.first
        wrapped = AESGCM(ring.keys[ring.first]).encrypt(wrap, key, start + name.encode())
        head = HEADER.pack(MAGIC, ring.first, wrap, wrapped, self._prefix)
        self._out, self._cipher, self._about = out, AESGCM(key), head + name.encode()
        self._waiting, self._number = bytearray(), 0
        out.write(head)

    def write(self, data: bytes) -> None:
        self._waiting += data
        while len(self._waiting) > PIECE:  # the last piece is known only at the end
            self._put(bytes(self._waiting[:PIECE]), False)
            del self._waiting[:PIECE]

    def finish(self) -> None:
        self._put(bytes(self._waiting), True)
        self._waiting.clear()

    def _put(self, piece: bytes, last: bool) -> None:
        nonce = _nonce(self._prefix, self._number, last)
        self._out.write(self._cipher.encrypt(nonce, piece, self._about))
        self._number += 1


class Opened:
    """An encrypted recording. Opening it checks the key, the name, and that the end is there."""

    def __init__(self, file: BinaryIO, name: str, ring: KeyRing) -> None:
        self._file = file
        head = file.read(HEADER.size)
        if len(head) < HEADER.size:
            raise Damaged("the recording is cut short")
        magic, which, wrap, wrapped, self._prefix = HEADER.unpack(head)
        if magic != MAGIC:
            raise Damaged("this is not an encrypted recording")
        if which not in ring.keys:
            raise KeyProblem("The key of this recording is not in RECORDING_KEY_FILE.")
        try:
            key = AESGCM(ring.keys[which]).decrypt(wrap, wrapped, magic + which + name.encode())
        except InvalidTag:
            raise Damaged("the header was changed, or the recording was moved") from None
        self._cipher, self._about = AESGCM(key), head + name.encode()
        body = os.fstat(file.fileno()).st_size - HEADER.size
        self._pieces = -(-body // (PIECE + TAG))
        self.size = body - TAG * self._pieces
        if self._pieces < 1 or self.size < 0:
            raise Damaged("the recording is cut short")
        self._piece(self._pieces - 1)

    def _piece(self, number: int) -> bytes:
        self._file.seek(HEADER.size + number * (PIECE + TAG))
        try:
            return self._cipher.decrypt(
                _nonce(self._prefix, number, number == self._pieces - 1),
                self._file.read(PIECE + TAG), self._about)
        except InvalidTag:
            raise Damaged("the recording was changed or cut short") from None

    def read(self, start: int = 0, end: int | None = None) -> Iterator[bytes]:
        """The bytes from start up to end. Nothing is given out before it is checked."""
        end = self.size if end is None else min(end, self.size)
        for number in range(start // PIECE, -(-end // PIECE)):
            at = number * PIECE
            yield self._piece(number)[max(start - at, 0):end - at]


def is_sealed(path: Path) -> bool:
    with path.open("rb") as f:
        return f.read(len(MAGIC)) == MAGIC


def new_key_file(path: Path) -> None:
    """Never replaces a file: a lost key cannot be made again."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(base64.b64encode(secrets.token_bytes(KEY_BYTES)) + b"\n")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m vigilvoice.recording_crypto")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("new-key", help="make a key file").add_argument("path", type=Path)
    path: Path = parser.parse_args().path
    try:
        new_key_file(path)
    except FileExistsError:
        sys.exit(f"{path} exists. It was left alone.")
    print(f"Made {path}. Keep a copy in another safe place: without it, recordings are lost.")


if __name__ == "__main__":
    main()
