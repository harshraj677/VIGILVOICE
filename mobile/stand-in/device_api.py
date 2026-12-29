"""DEVELOPMENT STAND-IN for the device API, which the backend does not have yet (gap G7).

It answers the documented /v1/device/* requests for ONE invented prisoner, and passes them
to the backend's real live-call routes. It is not authentication for real use: the backend
sees a development officer. It exists so that the calling app can be written and tested
against the real contract, and it is deleted when the backend has these routes.

    ../backend/.venv/bin/python stand-in/device_api.py --officer MON-A --prisoner P-0001

- Listens on this machine only. An emulator or a USB phone reaches it through its own tunnel.
- The device code, PIN and outside key are new each time and shown only here.
- The app never receives officer access, a prison ID, a transcript, an alert or a full number.
- The backend refuses it outside development.
"""

import argparse
import asyncio
import hmac
import json
import secrets
import sys
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator, Literal
from urllib.parse import urlsplit
from uuid import UUID

import httpx
import uvicorn
from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

HERE = Path(__file__).parent
MOBILE = HERE.parent
HOSTS = ("localhost", "127.0.0.1", "10.0.2.2")  # 10.0.2.2: this machine, seen from an emulator
SESSION_S = 15 * 60
TRIES, LOCK_S = 5, 60
STATUS_CACHE_S = 0.8  # the backend audits each look at a call


class Problem(Exception):
    def __init__(self, status: int, detail: str, code: str) -> None:
        self.status, self.detail, self.code = status, detail, code


@dataclass
class Session:
    ends: float
    calls: set[str] = field(default_factory=set)


@dataclass
class State:
    code: str
    pin: str
    outside_key: str
    prisoner: str
    authority: str
    room_url: str | None
    devices: dict[str, str] = field(default_factory=dict)
    sessions: dict[str, Session] = field(default_factory=dict)
    failures: int = 0
    locked_until: float = 0
    current: str | None = None  # the call that the outside test page may join
    seen: dict[str, tuple[float, dict[str, Any]]] = field(default_factory=dict)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Enrol(Strict):
    code: str


class SignIn(Strict):
    prisonerNo: str
    pin: str


class NewCall(Strict):
    contactId: UUID


class Ack(Strict):
    side: Literal["inmate"]


class Help(Strict):
    eventId: UUID


def same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def make_app(state: State, backend: httpx.AsyncClient) -> FastAPI:
    async def ask(method: str, path: str, body: Any = None, **params: Any) -> Any:
        """A request to the real backend. Its refusals are passed on without details."""
        try:
            r = await backend.request(method, path, json=body, params=params or None)
        except httpx.HTTPError:
            raise Problem(503, "The service is unavailable.", "unavailable") from None
        if r.is_success:
            return r.json() if r.content else None
        try:
            code = r.json().get("code")
        except (ValueError, AttributeError):
            code = None
        known = {404: "not_found", 409: "call_ended", 422: "refused"}
        status = r.status_code if r.status_code in known else 503
        raise Problem(status, "This call cannot be made. Ask an officer.",
                      code or known.get(status, "unavailable"))

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        if state.current:  # do not leave a test call open
            try:
                await ask("POST", f"/v1/live-sessions/{state.current}/end")
            except Problem:
                pass
        await backend.aclose()

    app = FastAPI(title="VIGILVOICE device API stand-in", lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(Problem)
    async def problem(_: Request, e: Problem) -> JSONResponse:
        return JSONResponse({"detail": e.detail, "code": e.code}, e.status)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, e: RequestValidationError) -> JSONResponse:
        return JSONResponse({"detail": [{k: d[k] for k in ("type", "loc", "msg")}
                                        for d in e.errors()]}, 422)

    @app.middleware("http")
    async def local_only(request: Request, call_next: Any) -> Response:
        origin = request.headers.get("origin")
        if (request.url.hostname not in HOSTS or "x-forwarded-for" in request.headers
                or (origin and urlsplit(origin).hostname not in HOSTS)):
            return JSONResponse({"detail": "Only on this machine.", "code": "not_local"}, 403)
        response: Response = await call_next(request)
        response.headers.update({"X-Content-Type-Options": "nosniff",
                                 "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
                                 "X-VigilVoice-Stand-In": "development"})
        if request.url.path.startswith("/v1/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def device(request: Request) -> str:
        found = state.devices.get(request.headers.get("x-device-id", ""))
        if not found or not same(found, request.headers.get("x-device-key", "")):
            raise Problem(401, "This device is not registered.", "device_unknown")
        return found

    def session(request: Request, _: str = Depends(device)) -> Session:
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        found = state.sessions.get(token)
        if found is None or found.ends <= time.monotonic():
            state.sessions.pop(token, None)
            raise Problem(401, "Sign in again.", "session_ended")
        return found

    def own(call_id: UUID, s: Session) -> str:
        if str(call_id) not in s.calls:
            raise Problem(404, "Not found", "not_found")
        return str(call_id)

    async def prisoner() -> dict[str, Any]:
        people = (await ask("GET", "/v1/dashboard/people", q=state.prisoner))["people"]
        found = [p for p in people if p["prisonerNo"] == state.prisoner]
        if not found:
            raise Problem(503, "The test prisoner does not exist.", "unavailable")
        return found[0]

    async def token_for(call_id: str, role: str) -> dict[str, Any]:
        t = await ask("POST", f"/v1/live-sessions/{call_id}/tokens", {"role": role})
        return {"roomToken": t["token"], "roomUrl": state.room_url or t["url"],
                "roomTokenExpiresInSeconds": t["expiresInSeconds"]}

    async def look(call_id: str) -> dict[str, Any]:
        at, found = state.seen.get(call_id, (0.0, {}))
        if time.monotonic() - at > STATUS_CACHE_S:
            found = await ask("GET", f"/v1/live-sessions/{call_id}")
            state.seen[call_id] = (time.monotonic(), found)
        return found

    @app.get("/v1/ready")
    async def ready() -> Any:
        return await ask("GET", "/v1/ready")

    # The documented routes, and those marked PROPOSED, which the contract lacks.

    @app.post("/v1/device/enrol")  # PROPOSED
    async def enrol(body: Enrol) -> dict[str, Any]:
        attempt(same(body.code, state.code), "That code is not valid.", "code_refused")
        device_id, key = f"dev-{secrets.token_hex(4)}", secrets.token_urlsafe(32)
        state.devices[device_id] = key
        return {"deviceId": device_id, "deviceKey": key, "deviceName": "Test device"}

    def attempt(ok: bool, message: str, code: str) -> None:
        now = time.monotonic()
        if now < state.locked_until:
            raise Problem(429, "Too many attempts. Ask an officer.", "locked")
        if ok:
            state.failures = 0
            return
        state.failures += 1
        if state.failures >= TRIES:
            state.failures, state.locked_until = 0, now + LOCK_S
        raise Problem(401, message, code)

    @app.post("/v1/device/session")
    async def sign_in(body: SignIn, _: str = Depends(device)) -> dict[str, Any]:
        right = same(body.prisonerNo, state.prisoner) & same(body.pin, state.pin)
        attempt(right, "The number or PIN is not right.", "sign_in_refused")
        person = await prisoner()
        if state.current:  # the app stopped during a call: nobody here is in it any more
            await ask("POST", f"/v1/live-sessions/{state.current}/end")
            state.current = None
        state.sessions.clear()  # one person at a time
        token = secrets.token_urlsafe(32)
        state.sessions[token] = Session(time.monotonic() + SESSION_S)
        return {"sessionToken": token, "expiresInSeconds": SESSION_S,
                "contacts": [{"contactId": c["contactId"], "relation": c["relation"],
                              "phoneEnding": c["phoneEnding"], "private": c["privileged"]}
                             for c in person["contacts"] if c["verified"]]}

    @app.post("/v1/device/session/end", status_code=204)  # PROPOSED
    async def sign_out(request: Request, s: Session = Depends(session)) -> None:
        state.sessions.pop(request.headers["authorization"].removeprefix("Bearer "), None)
        for call_id in s.calls & {state.current}:
            await ask("POST", f"/v1/live-sessions/{call_id}/end")
            state.current = None

    @app.post("/v1/device/calls", status_code=201)
    async def call(body: NewCall, s: Session = Depends(session)) -> dict[str, Any]:
        person = await prisoner()  # the backend checks the contact again
        live = await ask("POST", "/v1/live-sessions", {
            "inmateId": person["inmateId"], "contactId": str(body.contactId),
            "authorityRef": state.authority})
        call_id = live["callId"]
        s.calls.add(call_id)
        state.current = call_id
        return {"callId": call_id, "monitored": live["monitored"],
                **await token_for(call_id, "inmate")}

    @app.post("/v1/device/calls/{call_id}/token")  # PROPOSED
    async def renew(call_id: UUID, s: Session = Depends(session)) -> dict[str, Any]:
        return await token_for(own(call_id, s), "inmate")

    @app.get("/v1/device/calls/{call_id}")  # PROPOSED
    async def status(call_id: UUID, s: Session = Depends(session)) -> dict[str, Any]:
        live = await look(own(call_id, s))
        left = datetime_seconds(live["expiresAt"])
        # Not the failure code, transcript, tracks or prisoner: the caller may not have them.
        return {"status": live["status"], "monitored": live["monitored"],
                "monitoring": live["monitoring"], "secondsLeft": max(0, left),
                "otherSideNotice": live["notice"]["outside"] is not None,
                "ended": live["status"] in ("ending", "ended")}

    @app.post("/v1/device/calls/{call_id}/notice-ack", status_code=204)
    async def notice(call_id: UUID, body: Ack, s: Session = Depends(session)) -> None:
        await ask("POST", f"/v1/live-sessions/{own(call_id, s)}/notice", {"side": body.side})

    @app.post("/v1/device/calls/{call_id}/help", status_code=204)
    async def ask_help(call_id: UUID, body: Help, s: Session = Depends(session)) -> None:
        await ask("POST", f"/v1/live-sessions/{own(call_id, s)}/help",
                  {"eventId": str(body.eventId)})

    @app.post("/v1/device/calls/{call_id}/end")
    async def end(call_id: UUID, s: Session = Depends(session)) -> dict[str, Any]:
        live = await ask("POST", f"/v1/live-sessions/{own(call_id, s)}/end")
        if state.current == str(call_id):
            state.current = None
        began, ended = live["captureStartedAt"], live["endedAt"]
        return {"durationSec": max(0, datetime_seconds(began) * -1 + datetime_seconds(ended))
                if began and ended else None}

    # The other side of a test call: a page on this machine, in place of a real phone.

    def outside(request: Request) -> str:
        if not same(request.headers.get("x-outside-key", ""), state.outside_key):
            raise Problem(401, "Open the page from the address that was printed.", "refused")
        if state.current is None:
            raise Problem(404, "No call is waiting.", "no_call")
        return state.current

    @app.get("/v1/test/outside")
    async def waiting(call_id: str = Depends(outside)) -> dict[str, Any]:
        live = await look(call_id)
        if live["status"] in ("ending", "ended"):
            raise Problem(404, "No call is waiting.", "no_call")
        return {"callId": call_id, "monitored": live["monitored"],
                "monitoring": live["monitoring"]}

    @app.post("/v1/test/outside/join")
    async def join(call_id: str = Depends(outside)) -> dict[str, Any]:
        """Pressed after the notice was read. The backend decides what else must be true."""
        if (await look(call_id))["monitored"]:
            await ask("POST", f"/v1/live-sessions/{call_id}/notice", {"side": "outside"})
        return await token_for(call_id, "outside")

    @app.get("/outside")
    async def page() -> FileResponse:
        return FileResponse(HERE / "outside.html")

    @app.get("/outside/livekit.js")
    async def library() -> FileResponse:
        return FileResponse(MOBILE / "node_modules/livekit-client/dist/livekit-client.umd.js",
                            media_type="text/javascript")

    built = MOBILE / "dist" / "calling-web"
    if built.is_dir():
        app.mount("/", StaticFiles(directory=built, html=True))
    return app


def datetime_seconds(value: str) -> int:
    """Seconds from now until this time. Negative if it has passed."""
    from datetime import UTC, datetime
    return round((datetime.fromisoformat(value) - datetime.now(UTC)).total_seconds())


async def check(state: State, backend: httpx.AsyncClient) -> None:
    """Refuse early, in words, if the backend cannot take part."""
    try:
        r = await backend.get("/v1/dashboard/people", params={"q": state.prisoner})
    except httpx.HTTPError:
        sys.exit("The VIGILVOICE backend is not running. Start it first.")
    if not r.is_success:
        sys.exit(f"The backend refused this officer ({r.status_code}). Development sign-in, "
                 "and a monitor or supervisor, are needed.")
    found = [p for p in r.json()["people"] if p["prisonerNo"] == state.prisoner]
    if not found:
        sys.exit(f"There is no prisoner {state.prisoner} in this officer's prison. "
                 "Use an invented one.")
    if not any(c["verified"] for c in found[0]["contacts"]):
        sys.exit(f"{state.prisoner} has no verified contact.")


def main() -> None:
    p = argparse.ArgumentParser(description="Development stand-in for the device API")
    p.add_argument("--officer", required=True, help="staff number of a synthetic monitor")
    p.add_argument("--prisoner", required=True, help="prisoner number of an INVENTED person")
    p.add_argument("--authority", default="SYNTHETIC-TEST")
    p.add_argument("--api", default="http://127.0.0.1:8000")
    p.add_argument("--port", type=int, default=8100)
    p.add_argument("--room-url", help="LiveKit as the app sees it, e.g. ws://10.0.2.2:7880")
    p.add_argument("--json", action="store_true", help="print the codes as JSON, for tests")
    args = p.parse_args()
    if urlsplit(args.api).hostname not in ("127.0.0.1", "localhost"):
        sys.exit("--api must be on this machine.")
    digits = lambda n: "".join(secrets.choice("0123456789") for _ in range(n))  # noqa: E731
    state = State(digits(8), digits(6), secrets.token_urlsafe(16), args.prisoner,
                  args.authority, args.room_url)

    def client() -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=args.api, headers={"x-dev-officer": args.officer},
                                 timeout=15, trust_env=False)

    async def before() -> None:
        async with client() as c:
            await check(state, c)

    asyncio.run(before())
    at = f"http://localhost:{args.port}"
    codes = {"deviceCode": state.code, "prisonerNo": state.prisoner, "pin": state.pin,
             "app": at, "outside": f"{at}/outside#{state.outside_key}"}
    if args.json:
        print(json.dumps(codes), flush=True)
    else:
        print("\nDEVELOPMENT STAND-IN. Synthetic people and acted speech only.\n\n"
              f"  Calling app      {codes['app']}\n  Device code      {codes['deviceCode']}\n"
              f"  Prisoner number  {codes['prisonerNo']}\n  PIN              {codes['pin']}\n"
              f"  Other side       {codes['outside']}\n", flush=True)
    uvicorn.run(make_app(state, client()), host="127.0.0.1", port=args.port,
                log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
