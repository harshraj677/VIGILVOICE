"""A sign of life from each worker, as a small file beside the job queue.

`python -m vigilvoice.worker <kind>` writes it from the worker's own event loop, so a
worker that hangs stops beating. The API reads it from the same STATE_PATH. On another
machine there is no file, and the state of the worker is then unknown, never `running`.
It holds times, for the bridge which sides of which calls it carries, and a short code while
the setup stops the worker from doing its work (provider.py). Never words from a call, a key
or a provider's message.

`set_problem` keeps, as a short code, why a worker cannot work, so that the API can tell an
officer what a waiting recording waits for.
"""

import asyncio
import json
import logging
import os
import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .build import BUILD
from .files import write_atomic

log = logging.getLogger(__name__)
KEEP = timedelta(days=1)  # files of workers that ended are removed after this
CODE = re.compile(r"[a-z_]{1,40}(:[A-Za-z0-9]{1,20})?")
_faults: dict[str, str] = {}  # by kind of worker, of this process


def fault(kind: str, code: str | None) -> None:
    """Say what stops this worker, or None when it works again. Shown with the next beat."""
    if code is None:
        _faults.pop(kind, None)
    else:
        _faults[kind] = code


@dataclass(frozen=True)
class Beat:
    at: datetime
    stopped: bool  # it ended by itself; without this, an old `at` means it died or hangs
    about: dict[str, Any] = field(default_factory=dict)
    build: str | None = None  # the code it started with. None: older than this field
    fault: str | None = None  # what stops it from working, as a code

    def alive(self, now: datetime, stale_s: float) -> bool:
        return not self.stopped and now - self.at <= timedelta(seconds=stale_s)


def _read(path: Path) -> Beat | None:
    try:
        data = json.loads(path.read_text("utf-8"))
        at = datetime.fromisoformat(data["at"])
        about, code = data.get("about"), data.get("fault")
        return Beat(at, data["stopped"] is True, about if isinstance(about, dict) else {},
                    str(data["build"]) if data.get("build") else None,
                    code if isinstance(code, str) and CODE.fullmatch(code) else None) \
            if at.tzinfo else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def latest(state: Path, kind: str, stale_s: float = 10) -> Beat | None:
    """The newest beat of any worker of this kind. One that is alive comes first."""
    now = datetime.now(UTC)
    beats = [b for p in (state / "workers").glob(f"{kind}-*.json") if (b := _read(p))]
    return max(beats, key=lambda b: (b.alive(now, stale_s), b.at), default=None)


def _problem_file(state: Path, kind: str) -> Path:
    return state / "workers" / f"problem-{kind}.json"


def set_problem(state: Path, kind: str, code: str | None) -> None:
    """Why this kind of worker cannot work, or None once it can."""
    path = _problem_file(state, kind)
    try:
        if code is None:
            path.unlink(missing_ok=True)
        else:
            write_atomic(path, json.dumps({"code": code}))
    except OSError as e:  # never a reason to stop working
        log.warning("could not write the worker's problem: %s", type(e).__name__)


def problem(state: Path, kind: str) -> str | None:
    try:
        code = json.loads(_problem_file(state, kind).read_text("utf-8"))["code"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return code if isinstance(code, str) else None


@asynccontextmanager
async def beating(state: Path, kind: str, every_s: float,
                  about: Callable[[], dict[str, Any]] | None = None) -> AsyncIterator[None]:
    folder = state / "workers"
    path = folder / f"{kind}-{os.getpid()}.json"

    def write(stopped: bool) -> None:
        try:
            write_atomic(path, json.dumps({"at": datetime.now(UTC).isoformat(),
                                           "stopped": stopped, "build": BUILD,
                                           "fault": _faults.get(kind),
                                           **({"about": about()} if about else {})}))
        except OSError as e:  # never a reason to stop working
            log.warning("could not write the heartbeat: %s", type(e).__name__)

    async def repeat() -> None:
        while True:
            await asyncio.sleep(every_s)
            write(False)

    for old in folder.glob(f"{kind}-*.json"):
        beat = _read(old)
        if beat is None or datetime.now(UTC) - beat.at > KEEP:
            old.unlink(missing_ok=True)
    fault(kind, None)
    write(False)
    task = asyncio.create_task(repeat())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        write(True)
