"""The API's watch over live calls, for when the worker cannot act.

It runs in the API process, so a dead worker's monitored calls are still ended.
If the API and every worker are down at once, nothing ends them.
"""

import asyncio
import logging

from .config import Settings
from .live import ApiLive
from .livekit_service import Rooms, configured

log = logging.getLogger(__name__)


async def check(cfg: Settings, repo: ApiLive, rooms: Rooms) -> None:
    for prison_id in await repo.open_prisons():
        for call_id, uncaptured in await repo.watch(prison_id, cfg.worker_stale_s,
                                                    cfg.capture_start_s):
            try:
                await rooms.delete(str(call_id))
                if uncaptured:  # otherwise the worker closes it, with what it heard
                    await repo.close_uncaptured(prison_id, call_id)
            except Exception as e:  # tried again next time
                log.error("call %s: the room could not be closed: %s", call_id, type(e).__name__)


async def run(cfg: Settings, repo: ApiLive, rooms: Rooms) -> None:
    if not configured(cfg):
        return
    while True:
        await asyncio.sleep(cfg.watchdog_s)
        try:
            await check(cfg, repo, rooms)
        except Exception as e:
            log.error("live watchdog failed: %s", type(e).__name__)
