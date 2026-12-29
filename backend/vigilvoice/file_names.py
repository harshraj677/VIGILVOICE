"""The name a recording had when it was uploaded, so that an officer finds it again.

It stands in a small file of its own beside the recordings, encrypted with the same keys: a
file name often holds a person's name. It is never part of a path, never logged and never in
the audit log, which cannot be changed. It is deleted together with the audio (retention.py).
"""
from __future__ import annotations

import logging
import unicodedata
from collections.abc import Iterable
from uuid import UUID

from .recording_crypto import Damaged, KeyProblem
from .storage import LocalAudioStore

log = logging.getLogger(__name__)
LONGEST = 200


def key_of(call_id: UUID) -> str:
    return f"names/{call_id}"


def clean(name: str | None) -> str | None:
    """The last part of the name, without anything that hides or turns letters round."""
    last = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    # Invisible joiners belong to Hindi and Kannada spelling. The other marks do not.
    kept = "".join(c for c in unicodedata.normalize("NFC", last)
                   if c in "\u200c\u200d" or unicodedata.category(c)[0] != "C")
    kept = " ".join(kept.split())
    if len(kept) > LONGEST:  # the ending says what kind of file it is
        kept = f"{kept[:LONGEST - 12]}…{kept[-11:]}"
    return kept or None


def save(store: LocalAudioStore, call_id: UUID, name: str | None) -> None:
    """A name that cannot be kept is no reason to refuse a recording."""
    kept = clean(name)
    if kept is None:
        return
    try:
        path = store.path(key_of(call_id))
        path.parent.mkdir(parents=True, exist_ok=True)
        store.put(key_of(call_id), iter([kept.encode()]))
    except (OSError, KeyProblem) as e:
        log.warning("call %s: its file name was not kept (%s)", call_id, type(e).__name__)


def read(store: LocalAudioStore, call_ids: Iterable[UUID]) -> dict[UUID, str]:
    """The names that are known. Recordings from before this was kept have none."""
    found = {}
    for call_id in call_ids:
        try:
            with store.open(key_of(call_id)) as kept:
                found[call_id] = b"".join(kept.read()).decode()
        except FileNotFoundError:
            continue
        except (OSError, ValueError, Damaged, KeyProblem) as e:
            log.warning("call %s: its file name cannot be read (%s)", call_id, type(e).__name__)
    return found
