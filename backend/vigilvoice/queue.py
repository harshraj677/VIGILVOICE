"""Upload jobs. A job holds a call ID and nothing else.

A job is confirmed only after its result is saved, so it may run twice.
"""

from pathlib import Path
from typing import Any, Protocol

from redis.asyncio import Redis
from redis.exceptions import ResponseError

from .files import write_atomic

STREAM = "jobs:upload"  # PROPOSED name
GROUP = "upload-workers"
IDLE_MS = 60 * 60_000  # longer than any job, so a running job is not taken over


class Job:
    def __init__(self, id: str, call_id: str) -> None:
        self.id, self.call_id = id, call_id


class JobQueue(Protocol):
    async def put(self, call_id: str) -> None: ...
    async def take(self) -> list[Job]: ...
    async def confirm(self, job: Job) -> None: ...


class RedisJobQueue:
    """Redis Streams. Tested against a simulated server only."""

    def __init__(self, redis: Redis, consumer: str = "upload-1") -> None:
        self.redis, self.consumer = redis, consumer

    async def put(self, call_id: str) -> None:
        await self.redis.xadd(STREAM, {"callId": call_id})

    async def _ensure_group(self) -> None:
        try:
            await self.redis.xgroup_create(STREAM, GROUP, id="0", mkstream=True)
        except ResponseError as e:
            if "BUSYGROUP" not in str(e):
                raise

    async def take(self) -> list[Job]:
        await self._ensure_group()
        # Abandoned jobs first, then new ones.
        claimed: Any = await self.redis.xautoclaim(STREAM, GROUP, self.consumer, IDLE_MS)
        rows = list(claimed[1])
        fresh: Any = await self.redis.xreadgroup(GROUP, self.consumer, {STREAM: ">"}, count=10)
        for _, items in fresh or []:
            rows += items
        return [Job(str(i), str(f["callId"])) for i, f in rows]

    async def confirm(self, job: Job) -> None:
        await self.redis.xack(STREAM, GROUP, job.id)


class FileJobQueue:
    """Temporary stand-in when REDIS_URL is empty. For one worker only."""

    def __init__(self, root: Path) -> None:
        self.root = root / "jobs"

    async def put(self, call_id: str) -> None:
        write_atomic(self.root / f"{call_id}.job", call_id)

    async def take(self) -> list[Job]:
        return [Job(p.name, p.read_text("utf-8")) for p in sorted(self.root.glob("*.job"))]

    async def confirm(self, job: Job) -> None:
        (self.root / job.id).unlink(missing_ok=True)


def make_queue(redis_url: str, state: Path) -> JobQueue:
    if redis_url:
        return RedisJobQueue(Redis.from_url(redis_url, decode_responses=True))
    return FileJobQueue(state)
