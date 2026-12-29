"""Start everything on a developer's machine: python -m vigilvoice.dev

Starts this project's two Docker services if they are not running, checks the settings
and the database, then starts the API, the workers that are switched on and the built
dashboard. Ctrl+C stops what it started; the Docker services keep running. It never
migrates, resets or writes to the database, and never touches another container.

    --no-dashboard   the API and workers only
    --web-port 3000  the dashboard's port
"""

import argparse
import asyncio
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from .check import api_problems, database_problems, notes, worker_problems
from .config import Settings
from .detection import detection_configured
from .livekit_service import configured

BACKEND = Path(__file__).parent.parent
ROOT = BACKEND.parent
API_PORT = 8000


def used(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def plan(cfg: Settings) -> list[str]:
    """The workers that have something to do with these settings."""
    kinds = []
    if configured(cfg):
        kinds.append("live")
    if detection_configured(cfg):
        kinds.append("detection")
    if getattr(cfg, "gemini_file_enabled", False) and cfg.gemini_api_key.get_secret_value():
        kinds.append("upload")
    return kinds


def follow(name: str, process: "subprocess.Popen[str]") -> None:
    assert process.stdout
    for line in process.stdout:
        print(f"[{name}] {line}", end="", flush=True)


def ready(process: "subprocess.Popen[str]", seconds: float = 30) -> bool:
    until = time.monotonic() + seconds
    while time.monotonic() < until and process.poll() is None:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{API_PORT}/v1/ready", timeout=3):
                return True
        except OSError:
            time.sleep(0.3)
    return False


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m vigilvoice.dev")
    parser.add_argument("--no-dashboard", action="store_true")
    parser.add_argument("--web-port", type=int, default=3000)
    args = parser.parse_args()
    os.chdir(BACKEND)  # .env and var/ are here
    cfg = Settings()
    if not cfg.dashboard_origin:
        cfg = cfg.model_copy(update={"dashboard_origin": f"http://localhost:{args.web_port}"})
    if problems := [*api_problems(cfg), *worker_problems(cfg)]:
        sys.exit("\n".join(problems))
    web = not args.no_dashboard
    for port in [API_PORT, *([args.web_port] if web else [])]:
        if used(port):
            sys.exit(f"Port {port} is in use. Stop what is using it first.")

    # --no-recreate: a container that exists is started as it is, never replaced.
    compose = subprocess.run(["docker", "compose", "-f", str(ROOT / "deploy" / "compose.yaml"),
                              "up", "-d", "--no-recreate", "--wait"]) if shutil.which(
                                  "docker") else None
    if compose is None or compose.returncode:
        sys.exit("The Docker services did not start. Is Docker running, and is deploy/.env set?")
    if problems := asyncio.run(database_problems(cfg)):
        sys.exit("\n".join(problems))
    for line in notes(cfg):
        print(f"note   {line}")

    env = {**os.environ, "DASHBOARD_ORIGIN": cfg.dashboard_origin, "PYTHONUNBUFFERED": "1"}
    running: dict[str, subprocess.Popen[str]] = {}

    def start(name: str, *command: str, cwd: Path = BACKEND) -> "subprocess.Popen[str]":
        # Its own group, so that Ctrl+C reaches it once, from here.
        running[name] = process = subprocess.Popen(
            command, cwd=cwd, env=env, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, start_new_session=True)
        threading.Thread(target=follow, args=(name, process), daemon=True).start()
        return process

    def interrupt(*_: object) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    code = 0
    try:
        api = start("api", sys.executable, "-m", "vigilvoice.serve", "--port", str(API_PORT))
        if not ready(api):
            raise SystemExit("The API did not start. Its messages are above.")
        for kind in plan(cfg):
            start(kind, sys.executable, "-m", "vigilvoice.worker", kind)
        if web:
            if not (ROOT / "dashboard" / "out" / "index.html").exists():
                print("note   The dashboard is not built. In dashboard/: npm ci && npm run build")
            elif node := shutil.which("node"):
                env["PORT"] = str(args.web_port)
                start("dashboard", node, "scripts/serve.mjs", cwd=ROOT / "dashboard")
                print(f"\nOpen http://localhost:{args.web_port}. Ctrl+C stops everything.\n")
            else:
                print("note   Node.js was not found, so the dashboard was not started.")
        while api.poll() is None:
            for name, process in list(running.items()):
                if name != "api" and process.poll() is not None:
                    print(f"note   {name} stopped (exit code {process.returncode}).")
                    del running[name]
            time.sleep(0.5)
        print("The API stopped, so everything is being stopped.")
        code = 1
    except KeyboardInterrupt:
        print("\nStopping.")
    finally:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        for process in reversed(list(running.values())):
            process.terminate()
        for name, process in running.items():
            try:
                process.wait(20)
            except subprocess.TimeoutExpired:
                print(f"note   {name} did not stop in time and was ended.")
                process.kill()
    raise SystemExit(code)


if __name__ == "__main__":
    main()
