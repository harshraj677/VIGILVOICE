"""Serve both mobile apps in a browser, connected to the system that start.py runs.

    cd backend && .venv/bin/python ../deploy/integration/mobile.py

Start start.py first, and build the apps once: npm run build:calling and npm run build:officer.
The officer app is on 3200 and the calling app on 8100. Both use the API on 8010 and so the
integration database. The backend has no device sign-in yet (gap G7), so the calling app goes
through mobile/stand-in/device_api.py. Here the stand-in signs in as INT-MON with a password:
DEV_AUTH stays off. Invented people and acted speech only. Ctrl+C stops both.
"""

import os
import secrets
import shutil
import signal
import subprocess
import sys
from collections.abc import Generator
from pathlib import Path

import httpx
import uvicorn

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "mobile" / "stand-in"))

from device_api import State, make_app  # noqa: E402

API, OFFICER, CALLING = "http://127.0.0.1:8010", 3200, 8100


class SignIn(httpx.Auth):
    """Signs in with the password, and again when the session has ended (15 idle minutes)."""

    def __init__(self, staff: str, password: str) -> None:
        self.who, self.token = {"staffNo": staff, "password": password}, ""

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        request.headers["Cookie"] = f"vv_session={self.token}"
        if (yield request).status_code != 401:
            return
        answer = yield httpx.Request("POST", f"{API}/v1/auth/login", json=self.who)
        if answer.is_success:
            self.token = answer.cookies["vv_session"]
            request.headers["Cookie"] = f"vv_session={self.token}"
            yield request


def digits(n: int) -> str:
    return "".join(secrets.choice("0123456789") for _ in range(n))


def main() -> None:
    for app in ("calling-web", "officer-web"):
        if not (ROOT / "mobile" / "dist" / app / "index.html").exists():
            sys.exit(f"mobile/dist/{app} is missing. Build it first.")
    note = ROOT / "backend" / "var" / "integration" / "sign-in.txt"
    try:
        password = dict(line.split() for line in note.read_text().splitlines())["INT-MON"]
        sign_in = SignIn("INT-MON", password)
        httpx.get(f"{API}/v1/dashboard/me", auth=sign_in).raise_for_status()
    except (OSError, httpx.HTTPError) as e:
        sys.exit(f"Run start.py first. {type(e).__name__}")
    backend = httpx.AsyncClient(base_url=API, auth=sign_in, timeout=15, trust_env=False)
    state = State(digits(8), digits(6), secrets.token_urlsafe(16), "INT-P1", "INT-ORDER-1", None)
    officer = subprocess.Popen(
        [shutil.which("node") or "node", str(ROOT / "mobile" / "scripts" / "serve-officer.mjs")],
        env={**os.environ, "PORT": str(OFFICER), "VIGILVOICE_API": API}, start_new_session=True)
    signal.signal(signal.SIGTERM, signal.getsignal(signal.SIGINT))
    print(f"Officer app      http://localhost:{OFFICER}   sign in as INT-MON or INT-SUP\n"
          f"Calling app      http://localhost:{CALLING}\nDevice code      {state.code}\n"
          f"Prisoner number  {state.prisoner}\nPIN              {state.pin}\n"
          f"Other side       http://localhost:{CALLING}/outside#{state.outside_key}\n", flush=True)
    try:
        uvicorn.run(make_app(state, backend), host="127.0.0.1", port=CALLING,
                    log_level="warning", access_log=False)
    finally:
        officer.terminate()
        officer.wait(10)


if __name__ == "__main__":
    main()
