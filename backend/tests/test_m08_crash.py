"""Module 08: the call is cut off when the worker or a caller dies, with a REAL LiveKit.

The worker is its own process, and is killed (SIGKILL) while both parties talk. That is what
a crash looks like: it can tidy nothing up. The voices are tones. Repeated, because the bug
that Module 02 fixed did not show every time.
"""

import asyncio
import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from conftest import DEV, LOCAL, ROOT, Database, query
from fastapi.testclient import TestClient
from test_livekit_integration import monitored_call, real  # noqa: F401

from vigilvoice.api import create_app
from vigilvoice.config import Settings
from vigilvoice.dev_publish import publish, tone
from vigilvoice.livekit_service import LiveKitRooms

pytestmark = pytest.mark.skipif(os.name != "posix", reason="needs SIGKILL")


@contextmanager
def worker_process(cfg: Settings) -> Iterator["subprocess.Popen[bytes]"]:
    """The program that `vigilvoice.dev` starts, for the test's own database."""
    assert "vigilvoice_test_" in cfg.worker_database_url
    env = {**os.environ, "WORKER_DATABASE_URL": cfg.worker_database_url,
           "DATABASE_URL": cfg.database_url, "APP_ENV": "development", "GEMINI_API_KEY": "",
           "LIVEKIT_URL": cfg.livekit_url, "LIVEKIT_API_KEY": cfg.livekit_api_key,
           "LIVEKIT_API_SECRET": cfg.livekit_api_secret.get_secret_value(),
           "AUDIO_STORAGE_PATH": str(cfg.audio_storage_path), "DISK_STOP_PERCENT": "100",
           "STATE_PATH": str(cfg.state_path)}
    process = subprocess.Popen([sys.executable, "-m", "vigilvoice.live_worker"], cwd=ROOT,
                               env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        yield process
    finally:
        process.kill()
        process.wait(10)


def voiced(pcm: bytes) -> float:
    """Seconds in which the outside party (the right channel) is heard."""
    right = memoryview(pcm[:len(pcm) // 4 * 4]).cast("h")[1::2]
    width = 1600
    return sum(any(right[i:i + width]) for i in range(0, len(right), width)) / 10


def wait_for(what: str, seconds: float, ready: Any) -> None:
    end = time.monotonic() + seconds
    while not ready():
        assert time.monotonic() < end, f"waited too long: {what}"
        time.sleep(0.1)


async def talk_until(cfg: Settings, api: TestClient, sid: str, tokens: dict[str, Any],
                     strike: Any) -> dict[str, Any]:
    """Both talk; `strike` happens; returns how it ended for them and how long it took."""
    talking = {side: asyncio.create_task(publish(t["url"], t["token"], tone(440)))
               for side, t in tokens.items()}

    def state() -> Any:
        return api.get(f"/v1/live-sessions/{sid}", headers=DEV).json()

    try:
        async with asyncio.timeout(25):
            while (body := await asyncio.to_thread(state))["monitoring"] != "monitored":
                assert body["failure"] is None, body
                await asyncio.sleep(0.1)
        await asyncio.sleep(3)  # the file is written once a second: the last second can be lost
        struck = time.monotonic()
        left = await strike(talking)
        async with asyncio.timeout(60):
            ended = await asyncio.gather(*(talking[s] for s in left))
        assert ended == [False] * len(left)  # the server cut them off
        rooms = LiveKitRooms(cfg)
        try:
            async with asyncio.timeout(10):
                while await rooms.identities(sid) is not None:
                    await asyncio.sleep(0.1)
        finally:
            await rooms.close()
        return {"seconds": time.monotonic() - struck, **await asyncio.to_thread(state)}
    finally:
        for task in talking.values():
            task.cancel()
        await asyncio.gather(*talking.values(), return_exceptions=True)


@pytest.mark.parametrize("attempt", range(3))
def test_a_killed_worker_ends_the_call(real: Settings, db: Database, attempt: int) -> None:  # noqa: F811
    cfg = real.model_copy(update={"worker_stale_s": 3, "watchdog_s": 0.5})
    query(db.owner, "DELETE FROM live_workers")
    with TestClient(create_app(cfg), base_url=LOCAL, client=("127.0.0.1", 5000)) as api, \
            worker_process(cfg) as process:
        wait_for("the worker's heartbeat", 20, lambda: bool(
            query(db.owner, "SELECT 1 FROM live_workers")))
        sid, tokens = monitored_call(api, db)

        async def strike(_: Any) -> list[str]:
            process.send_signal(signal.SIGKILL)
            await asyncio.to_thread(process.wait, 10)
            return ["inmate", "outside"]

        end = asyncio.run(talk_until(cfg, api, sid, tokens, strike))
        assert end["failure"] == "worker_lost" and end["seconds"] < 15
        assert api.post("/v1/live-sessions/" + sid + "/tokens", json={"role": "inmate"},
                        headers=DEV).status_code == 409  # nobody can come back
        # A new worker finishes the record and does not take the call up again.
        with worker_process(cfg):
            wait_for("the call is closed", 25, lambda: query(
                db.owner, "SELECT status FROM live_sessions") == [("ended",)])
        assert query(db.owner, "SELECT status, audio_key IS NOT NULL FROM calls") == [
            ("partial", True)]
    left = [p.name for p in (cfg.audio_storage_path / "originals").iterdir()]
    assert left == [sid]  # the growing file was completed and is gone


@pytest.mark.parametrize("attempt", range(2))
def test_a_crashed_calling_app_ends_the_call(real: Settings, db: Database,  # noqa: F811
                                             attempt: int) -> None:
    """The inmate's app disappears without a word. Recording must not go on."""
    cfg = real.model_copy(update={"watchdog_s": 0.5})
    query(db.owner, "DELETE FROM live_workers")
    with TestClient(create_app(cfg), base_url=LOCAL, client=("127.0.0.1", 5000)) as api, \
            worker_process(cfg):
        wait_for("the worker's heartbeat", 20, lambda: bool(
            query(db.owner, "SELECT 1 FROM live_workers")))
        sid, tokens = monitored_call(api, db)
        app = subprocess.Popen(
            [sys.executable, "-c", "import asyncio, sys\n"
             "from vigilvoice.dev_publish import publish, tone\n"
             "asyncio.run(publish(sys.stdin.readline().strip(), sys.stdin.readline().strip(),"
             " tone(440)))"], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL)
        assert app.stdin is not None
        app.stdin.write(f"{tokens['inmate']['url']}\n{tokens['inmate']['token']}\n".encode())
        app.stdin.flush()
        try:
            async def strike(_: Any) -> list[str]:
                app.send_signal(signal.SIGKILL)
                await asyncio.to_thread(app.wait, 10)
                return ["outside"]

            end = asyncio.run(talk_until(cfg, api, sid, {"outside": tokens["outside"]}, strike))
        finally:
            app.kill()
            app.wait(10)
        wait_for("the call is closed", 20, lambda: query(
            db.owner, "SELECT status FROM live_sessions") == [("ended",)])
        body = (cfg.audio_storage_path / "originals" / sid).read_bytes()[44:]
        print("MEASURED", round(end["seconds"], 1), "s until cut off; recording", len(body) / 64000, "s, voice", voiced(body), "s")
        size = (cfg.audio_storage_path / "originals" / sid).stat().st_size
        time.sleep(1.5)
        assert (cfg.audio_storage_path / "originals" / sid).stat().st_size == size
        assert end["seconds"] < 25
        # What the other person said to nobody is not kept, except the first seconds.
        assert voiced(body) < 3 + 6
