"""Start Modules 01 to 08 together, beside another VIGILVOICE on the same computer.

    cd backend && .venv/bin/python ../deploy/integration/start.py

Local integration only, with invented people. It needs backend/.env of this worktree (its own
database, vigilvoice_integration) and the built dashboard. It starts the API on 8010, the
three workers and the dashboard on 3010. Ctrl+C stops what it started. The first start adds
four invented officers and writes their passwords to backend/var/integration/sign-in.txt,
which Git ignores.
"""

import asyncio
import os
import secrets
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
# full.py starts a second setup beside this one, with its own name, database and ports.
NAME = os.environ.get("VIGILVOICE_SETUP", "integration")
API, WEB = int(os.environ.get("API_PORT", "8010")), int(os.environ.get("WEB_PORT", "3010"))
OFFICERS = {"INT-MON": "monitor", "INT-SUP": "supervisor", "INT-AUD": "auditor", "INT-ADM": "admin"}
WORKERS = ("live", "detection", "upload")
os.chdir(BACKEND)  # .env and var/ are here
# Google sometimes answers 503 for minutes. With the usual 3 tries an analysis is then given up.
os.environ.setdefault("DETECTION_MAX_ATTEMPTS", "8")
sys.path.insert(0, str(BACKEND))

from vigilvoice.check import api_problems, database_problems, notes, worker_problems  # noqa: E402
from vigilvoice.config import Settings  # noqa: E402
from vigilvoice.officers import set_password  # noqa: E402
from vigilvoice.setup_db import add_dev_inmate, add_dev_officer  # noqa: E402


def people(cfg: Settings) -> None:
    note = BACKEND / "var" / NAME / "sign-in.txt"
    if note.exists():
        return
    lines = []
    for staff, role in OFFICERS.items():
        asyncio.run(add_dev_officer(cfg, staff, "integration-prison", role))
        password = secrets.token_urlsafe(15)
        asyncio.run(set_password(cfg, staff, password))
        lines.append(f"{staff} {password}\n")
    asyncio.run(add_dev_inmate(cfg, "INT-P1", "INT-MON", False))
    asyncio.run(add_dev_inmate(cfg, "INT-P2", "INT-MON", True))  # a lawyer: private calls
    note.parent.mkdir(parents=True, exist_ok=True)
    note.touch(mode=0o600)
    note.write_text("".join(lines))


def main() -> None:
    cfg = Settings()
    if not cfg.database_url.endswith(f"/vigilvoice_{NAME}"):
        sys.exit(f"The settings do not name the {NAME} database. Nothing was started.")
    if problems := [*api_problems(cfg), *worker_problems(cfg), *asyncio.run(database_problems(cfg))]:
        sys.exit("\n".join(problems))
    people(cfg)
    for line in notes(cfg):
        print(f"note   {line}")
    kinds = (*WORKERS, "emotion") if cfg.emotion_enabled else WORKERS
    running: list[subprocess.Popen[bytes]] = []

    def start(*command: str, cwd: Path = BACKEND, **more: str) -> None:
        running.append(subprocess.Popen(command, cwd=cwd, env={**os.environ, **more},
                                        start_new_session=True))

    def interrupt(*_: object) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    try:
        start(sys.executable, "-m", "vigilvoice.serve", "--port", str(API))
        until = time.monotonic() + 30
        while True:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{API}/v1/ready", timeout=2).close()
                break
            except OSError:
                if time.monotonic() > until or running[0].poll() is not None:
                    sys.exit("The API did not start. Its messages are above.")
                time.sleep(0.3)
        for kind in kinds:
            start(sys.executable, "-m", "vigilvoice.worker", kind)
        start(shutil.which("node") or "node", "scripts/serve.mjs", cwd=ROOT / "dashboard",
              PORT=str(WEB), VIGILVOICE_API=f"http://127.0.0.1:{API}")
        print(f"\nDashboard  http://localhost:{WEB}\nCall page  http://127.0.0.1:{API}/call\n"
              f"Sign-in    backend/var/{NAME}/sign-in.txt\nCtrl+C stops everything.\n", flush=True)
        api, *workers, web = running
        told: set[int] = set()
        while api.poll() is None and web.poll() is None:
            for name, process in zip(kinds, workers, strict=True):
                if process.poll() is not None and process.pid not in told:
                    told.add(process.pid)
                    print(f"\nThe {name} worker stopped. The rest goes on without it. Its messages "
                          "are above. Start again once the cause is gone.\n", flush=True)
            time.sleep(0.5)
        print("The API or the dashboard stopped, so everything is being stopped.")
    except KeyboardInterrupt:
        print("Stopping.")
    finally:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        for process in reversed(running):
            process.terminate()
        for process in running:
            try:
                process.wait(20)
            except subprocess.TimeoutExpired:
                process.kill()


if __name__ == "__main__":
    main()
