"""Start one worker with a heartbeat and a clean stop.

    python -m vigilvoice.worker live | detection | upload | emotion

It runs the worker of that module unchanged. Ctrl+C and SIGTERM let it finish what it
is saving; a call being captured is then closed properly. Starting a worker directly
still works, but System health cannot tell that it is running.
"""

import argparse
import asyncio
import logging
import signal
import sys
from collections.abc import Awaitable, Callable

from . import detection_worker, emotion_worker, live_worker, upload_worker
from .check import worker_problems
from .config import Settings
from .heartbeat import beating

Main = Callable[[], Awaitable[int | None]]
WORKERS: dict[str, Main] = {"live": live_worker.main, "detection": detection_worker.main,
                            "upload": lambda: upload_worker.main(False),
                            "emotion": emotion_worker.main}


async def run(kind: str, cfg: Settings, main: Main | None = None) -> int:
    task = asyncio.current_task()
    assert task
    try:
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, task.cancel)
    except NotImplementedError:  # Windows: SIGTERM ends the process at once
        pass
    try:
        async with beating(cfg.state_path, kind, cfg.worker_heartbeat_s):
            return await (main or WORKERS[kind])() or 0
    except asyncio.CancelledError:
        logging.getLogger("vigilvoice.worker").info("%s worker stopped", kind)
        return 0


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="python -m vigilvoice.worker")
    parser.add_argument("kind", choices=sorted(WORKERS))
    kind = parser.parse_args().kind
    cfg = Settings()
    if problems := worker_problems(cfg):
        sys.exit("\n".join(problems))
    raise SystemExit(asyncio.run(run(kind, cfg)))


if __name__ == "__main__":
    main()
