"""Everything needed to try the two apps, with invented people, in a database of its own.

    ../backend/.venv/bin/python stand-in/test_system.py

It creates a temporary database, fills it with synthetic people, and starts the backend, its
live and detection workers, the device API stand-in and the officer app. Ctrl+C stops all of
it and deletes the temporary database. Your development database, backend/.env and a running
VIGILVOICE are not touched. Build the apps first: npm run build:calling, npm run build:officer.

Live transcription and detection use GEMINI_API_KEY from backend/.env if it is set, with
synthetic or acted speech only.
"""

import argparse
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from uuid import uuid4

MOBILE = Path(__file__).resolve().parent.parent
BACKEND = MOBILE.parent / "backend"
API, DEVICE, OFFICER = 8200, 8100, 3200


def main() -> None:
    parser = argparse.ArgumentParser(description="Temporary test system for the mobile apps")
    parser.add_argument("--room-url", help="LiveKit as the app sees it, for an emulator")
    args = parser.parse_args()
    for folder in ("calling-web", "officer-web"):
        if not (MOBILE / "dist" / folder / "index.html").exists():
            sys.exit(f"Run npm run build:{folder.split('-')[0]} first.")
    for port in (API, DEVICE, OFFICER):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                sys.exit(f"Port {port} is in use.")
    os.chdir(BACKEND)
    sys.path[:0] = [str(BACKEND / "tests"), str(BACKEND)]
    from alembic import command
    from conftest import make_database, query  # the same temporary databases as the tests

    def interrupt(*_: object) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    folder = Path(tempfile.mkdtemp(prefix="vigilvoice-mobile-"))
    try:
        for db in make_database():
            command.upgrade(db.alembic(), "head")
            query(db.owner, "INSERT INTO officers(staff_no,name,role,prison_id) VALUES "
                  "('TEST-MON','Test Monitor','monitor','test-prison')")
            inmate = str(uuid4())
            query(db.owner, "INSERT INTO inmates(id,prison_id,prisoner_no,name) "
                  "VALUES (:i,'test-prison','P-0001','Invented Person')", i=inmate)
            for n, relation, private in ((1, "mother", False), (2, "advocate", True)):
                query(db.owner, "INSERT INTO approved_contacts(id,inmate_id,phone_e164,relation,"
                      "privileged,verified_at) VALUES (:c,:i,:n,:r,:p,now())", c=str(uuid4()),
                      i=inmate, n=f"+91000000000{n}", r=relation, p=private)
            serve(db, folder, args.room_url)
    except KeyboardInterrupt:
        pass
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        print("Stopped. The temporary database is deleted.")


def serve(db: object, folder: Path, room_url: str | None) -> None:
    env = {**os.environ, "DATABASE_URL": db.api, "WORKER_DATABASE_URL": db.worker,  # type: ignore[attr-defined]
           "APP_ENV": "development", "DEV_AUTH": "true",
           "DASHBOARD_ORIGIN": f"http://localhost:{OFFICER}",
           "AUDIO_STORAGE_PATH": str(folder / "audio"), "STATE_PATH": str(folder / "state")}
    running: list[subprocess.Popen[bytes]] = []

    def start(*command: str, show: bool = False, extra: dict[str, str] | None = None) -> None:
        log = None if show else open(folder / f"{len(running)}.log", "wb")
        # Its own group, so that Ctrl+C reaches it once, from here.
        running.append(subprocess.Popen(command, env={**env, **(extra or {})}, stdout=log,
                                        stderr=log, start_new_session=True))

    python = (sys.executable, "-m")
    try:
        start(*python, "vigilvoice.serve", "--port", str(API))
        until = time.monotonic() + 30
        while True:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{API}/v1/ready", timeout=2)
                break
            except OSError:
                if time.monotonic() > until or running[0].poll() is not None:
                    print((folder / "0.log").read_text()[-1500:])
                    sys.exit("The backend did not start.")
                time.sleep(0.3)
        start(*python, "vigilvoice.worker", "live")
        start(*python, "vigilvoice.worker", "detection")
        start("node", str(MOBILE / "scripts" / "serve-officer.mjs"),
              extra={"PORT": str(OFFICER), "VIGILVOICE_API": f"http://127.0.0.1:{API}"})
        start(sys.executable, str(MOBILE / "stand-in" / "device_api.py"), "--officer", "TEST-MON",
              "--prisoner", "P-0001", "--api", f"http://127.0.0.1:{API}", "--port", str(DEVICE),
              *(["--room-url", room_url] if room_url else []), show=True)
        time.sleep(3)
        print(f"  Officer app      http://localhost:{OFFICER}   staff number TEST-MON\n\n"
              "Ctrl+C stops everything and deletes the temporary database.\n", flush=True)
        while running[0].poll() is None and running[-1].poll() is None:
            time.sleep(0.5)
        print("A part stopped, so everything is being stopped.")
    finally:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        for process in reversed(running):
            if process.poll() is None:
                process.terminate()
        for process in running:
            try:
                process.wait(15)
            except subprocess.TimeoutExpired:
                process.kill()


if __name__ == "__main__":
    main()
