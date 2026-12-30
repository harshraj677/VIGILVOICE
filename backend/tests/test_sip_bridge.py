"""Phones on the exchange in a live call: REAL Asterisk, bridge, LiveKit, API, live worker and
PostgreSQL, each as it is started in use. The phones are the small ones of test_sip_pbx.py.

Each phone sends its own synthetic tone, so sound that reaches the wrong side is found.
Nothing is transcribed: no key for it is given to any part.
"""

import asyncio
import io
import math
import re
import json
import socket
import subprocess
import sys
import threading
import time
import wave
from array import array
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
from conftest import DEV, ROOT, Database, query
from test_live import person
from test_livekit_integration import loudest, real, wave_of  # noqa: F401
from test_sip_pbx import HOST, Exchange, Phone, free_ports, run_exchange

from vigilvoice import sip_bridge
from vigilvoice.config import Settings
from vigilvoice.sip_bridge import AUDIO, HANGUP, IDENTITY, Api, Bridge, Refused, Stream

INMATE_HZ, OUTSIDE_HZ = 440, 880
LOUD = 2000


def to_linear(code: int) -> int:
    """G.711 mu-law, as the standard defines it."""
    code = ~code & 0xFF
    size = (((code & 0x0F) << 3) + 0x84 << ((code & 0x70) >> 4)) - 0x84
    return -size if code & 0x80 else size


LINEAR = [to_linear(code) for code in range(256)]


def mulaw_tone(hz: int) -> bytes:
    """One second, which repeats without a click."""
    return bytes(min(range(256), key=lambda code: abs(LINEAR[code] - wanted)) for wanted in
                 (int(8000 * math.sin(2 * math.pi * hz * i / 8000)) for i in range(8000)))


TONES = {"1001": mulaw_tone(INMATE_HZ), "1002": mulaw_tone(OUTSIDE_HZ)}


class Talking:
    """A phone in a call with 700: it sends its tone and keeps the last second it heard."""

    def __init__(self, phone: Phone) -> None:
        self.phone, self.speaking, self.over = phone, True, False
        answer = phone.call("700")
        assert answer.status == 200, answer.first
        self.answer, self.sip_call_id = answer, answer.headers["call-id"]
        self.port = int(re.findall(r"m=audio (\d+)", answer.body)[0])
        self.heard = b""
        self.lock = threading.Lock()
        for work in (self._send, self._receive):
            threading.Thread(target=work, daemon=True).start()

    def _send(self) -> None:
        count, started, tone = 0, time.monotonic(), TONES[self.phone.number]
        while not self.over:
            if self.speaking:
                at = count * 160 % 8000
                head = (0x80000000 | count & 0xFFFF).to_bytes(4, "big") + \
                    (count * 160).to_bytes(4, "big") + b"test"
                self.phone.rtp.sendto(head + tone[at:at + 160], (HOST, self.port))
            count += 1
            time.sleep(max(started + count * 0.02 - time.monotonic(), 0))

    def _receive(self) -> None:
        while not self.over:
            try:
                sound = self.phone.rtp.recv(2048)[12:]
            except OSError:
                continue
            with self.lock:
                self.heard = (self.heard + sound)[-8000:]

    def hears(self, hz: int) -> float:
        """How loud this pitch was in the last second. The meter is for 16 kHz: each sample
        counts twice."""
        with self.lock:
            samples = [LINEAR[code] for code in self.heard for _ in (0, 1)]
        return loudest(tuple(samples), hz) if len(samples) >= 16_000 else 0

    def unbroken(self) -> float:
        """The part of the last second, in steps of 20 ms, that had sound in it."""
        with self.lock:
            steps = [self.heard[i:i + 160] for i in range(0, len(self.heard), 160)]
        return sum(max(LINEAR[code] for code in step) > LOUD for step in steps) / len(steps)

    def hang_up(self) -> None:
        self.over = True
        assert self.phone.hang_up(self.answer) == 200

    def was_hung_up(self, seconds: float = 10) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                message = self.phone.next()
            except TimeoutError:
                continue
            if message.first.startswith("BYE"):
                self.phone.reply(message, "200 OK")
                self.over = True
                return True
        return False


def until(seconds: float, what: Callable[[], Any], why: str) -> None:
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end, why
        time.sleep(0.2)


@dataclass
class Service:
    pbx: Exchange
    db: Database
    api: httpx.Client
    env: dict[str, str]
    folder: Path
    workers: list[subprocess.Popen[bytes]]  # the live worker first
    printed: Path = field(init=False)
    bridging: subprocess.Popen[bytes] = field(init=False)

    def session(self) -> str:
        made = self.api.post("/v1/live-sessions", json=person(self.db))
        assert made.status_code == 201, made.text
        return str(made.json()["sessionId"])

    def status(self, sid: str) -> Any:
        return self.api.get(f"/v1/live-sessions/{sid}").json()

    def notices(self, sid: str) -> None:
        for side in ("inmate", "outside"):
            assert self.api.post(f"/v1/live-sessions/{sid}/notice",
                                 json={"side": side}).status_code == 200

    def log(self) -> str:
        return self.printed.read_text("utf-8")

    def recorded(self, sid: str) -> tuple[tuple[int, ...], tuple[int, ...]]:
        """What the live worker kept of the inmate and of the outside party."""
        kept = self.api.get(f"/v1/recordings/{sid}/audio")
        assert kept.status_code == 200, kept.text
        with wave.open(io.BytesIO(kept.content)) as recording:
            assert recording.getparams()[:3] == (2, 2, 16_000)
            both = array("h", recording.readframes(recording.getnframes()))
        return tuple(both[0::2]), tuple(both[1::2])

    @contextmanager
    def bridge(self, sid: str = "", lines: dict[str, str] | None = None) -> Iterator[None]:
        """The command itself, for one call, or for lines: extension and inmate."""
        what = ["--session", sid] if sid else [
            x for line in (lines or {}).items() for x in ("--line", "=".join(line))]
        self.printed = self.folder / f"bridge-{sid or 'lines'}.txt"
        with self.printed.open("w") as out:
            process = self.bridging = subprocess.Popen(
                [sys.executable, "-m", "vigilvoice.sip_bridge", "--officer", DEV["x-dev-officer"],
                 *what, "--api", str(self.api.base_url).rstrip("/")],
                cwd=ROOT, env=self.env, stdout=out, stderr=subprocess.STDOUT)
        try:
            until(15, lambda: "connected to the exchange" in self.log(), "no bridge")
            yield
        finally:
            process.kill()
            process.wait()


@pytest.fixture
def service(real: Settings, db: Database, tmp_path: Path) -> Iterator[Service]:  # noqa: F811
    yield from run_service(real, db, tmp_path, [["-m", "vigilvoice.worker", "live"]])


def run_service(real: Settings, db: Database, tmp_path: Path, workers: list[list[str]],
                pbx_env: dict[str, str] | None = None, **more: str) -> Iterator[Service]:
    audio = free_ports(2, (socket.SOCK_STREAM,))
    port = audio + 1
    for pbx in run_exchange(tmp_path, AUDIO_PORT=str(audio), **(pbx_env or {})):
        env = {**pbx.env, "DATABASE_URL": db.api, "WORKER_DATABASE_URL": db.worker,
               "APP_ENV": "development", "DEV_AUTH": "true", "GEMINI_API_KEY": "",
               "GEMINI_LIVE_ENABLED": "false", "LIVEKIT_URL": real.livekit_url,
               "LIVEKIT_API_KEY": real.livekit_api_key,
               "LIVEKIT_API_SECRET": real.livekit_api_secret.get_secret_value(),
               "DISK_STOP_PERCENT": "101", "PARTY_LEFT_S": "6",
               "AUDIO_STORAGE_PATH": str(tmp_path / "audio"),
               "STATE_PATH": str(tmp_path / "state"), "PYTHONUNBUFFERED": "1", **more}
        with (tmp_path / "service.txt").open("w") as out:
            processes = [subprocess.Popen([sys.executable, *command], cwd=ROOT, env=env,
                                          stdout=out, stderr=subprocess.STDOUT)
                         for command in (["-m", "vigilvoice.serve", "--port", str(port)],
                                         *workers)]
        try:
            with httpx.Client(base_url=f"http://{HOST}:{port}", headers=DEV, timeout=10) as api:
                def alive() -> bool:
                    try:
                        return bool(api.get("/v1/live/health").json().get("captureAvailable"))
                    except httpx.HTTPError:
                        return False

                until(30, alive, "the service did not start")
                yield Service(pbx, db, api, env, tmp_path, processes[1:])
        finally:
            for process in processes:
                process.terminate()
                process.wait(15)


def test_two_phones_in_a_monitored_call(service: Service) -> None:
    """One long test, as starting the parts takes most of the time."""
    sid = service.session()
    with service.bridge(sid):
        # A stream the exchange did not announce is refused, whatever ID it gives.
        with socket.create_connection((HOST, int(service.env["AUDIO_PORT"])), 5) as stranger:
            stranger.settimeout(10)
            stranger.sendall(sip_bridge.message(IDENTITY, uuid4().bytes))
            assert stranger.recv(100) == sip_bridge.message(HANGUP)

        inmate = Talking(service.pbx.phone("1001"))
        outside = Talking(service.pbx.phone("1002"))
        until(15, lambda: len(service.status(sid)["participants"]) == 2, service.log())
        time.sleep(1.5)
        # Before the notice nobody is captured, so nobody hears the other either.
        assert service.status(sid)["monitoring"] == "pending"
        assert inmate.hears(OUTSIDE_HZ) < 100 and outside.hears(INMATE_HZ) < 100

        service.notices(sid)
        until(15, lambda: service.status(sid)["monitoring"] == "monitored", service.log())
        until(10, lambda: inmate.hears(OUTSIDE_HZ) > LOUD and outside.hears(INMATE_HZ) > LOUD,
              "the parties do not hear each other")
        assert inmate.hears(INMATE_HZ) < LOUD / 4 and outside.hears(OUTSIDE_HZ) < LOUD / 4
        time.sleep(2)
        steady = inmate.unbroken(), outside.unbroken()
        print("unbroken", steady)
        assert min(steady) >= 0.9, steady

        # The inmate's phone loses its network for some seconds: seen, and then over.
        inmate.speaking = False
        until(12, lambda: service.status(sid)["missingAudio"] == ["inmate"], "not noticed")
        assert service.status(sid)["monitoring"] == "unmonitored"
        inmate.speaking = True
        until(12, lambda: service.status(sid)["monitoring"] == "monitored", "did not recover")

        # It hangs up and dials again: the same side of the same call, a new SIP call.
        inmate.hang_up()
        until(10, lambda: "the phone hung up" in service.log(), service.log())
        time.sleep(1.5)
        again = Talking(service.pbx.phone("1001"))
        until(10, lambda: again.hears(OUTSIDE_HZ) > LOUD, service.log())
        until(10, lambda: outside.hears(INMATE_HZ) > LOUD, service.log())
        time.sleep(1)

        # The officer ends the call: both phones are hung up.
        assert service.api.post(f"/v1/live-sessions/{sid}/end").status_code == 200
        assert again.was_hung_up() and outside.was_hung_up()

        # A phone that dials into a call that is over is not kept waiting.
        assert Talking(service.pbx.phone("1001")).was_hung_up()
        until(20, lambda: service.status(sid)["status"] == "ended", "still open")

    body = service.status(sid)
    assert body["failure"] is None, body
    assert {p["side"]: p["joins"] for p in body["participants"]} == {"inmate": 2, "outside": 1}

    # Every stored track belongs to one SIP call, and it is the right one.
    joined = {track: (call, side, extension, sip) for call, side, track, extension, sip in
              re.findall(r"joined: call=(\S+) side=(\S+) track=(\S+) extension=(\S+) "
                         r"sip_call_id=(\S+)", service.log())}
    stored = query(service.db.owner, "SELECT track_sid, side FROM live_tracks WHERE call_id = :c "
                   "ORDER BY id", c=sid)
    assert {joined[sid_] for sid_, _ in stored} == {
        (sid, "inmate", "1001", inmate.sip_call_id), (sid, "inmate", "1001", again.sip_call_id),
        (sid, "outside", "1002", outside.sip_call_id)}
    assert all(joined[track][1] == side for track, side in stored)

    # The worker's own recording: 16 kHz, 16-bit, the inmate left and the outside party right.
    left, right = service.recorded(sid)
    assert loudest(left, INMATE_HZ) > LOUD and loudest(right, OUTSIDE_HZ) > LOUD
    assert loudest(left, OUTSIDE_HZ) < LOUD / 4 and loudest(right, INMATE_HZ) < LOUD / 4


def test_two_calls_stay_apart_and_failures_end_a_call(service: Service, tmp_path: Path) -> None:
    def phones(sid: str) -> list[Talking]:
        both = [Talking(service.pbx.phone(number)) for number in ("1001", "1002")]
        until(15, lambda: len(service.status(sid)["participants"]) == 2, service.log())
        service.notices(sid)
        until(20, lambda: service.status(sid)["monitoring"] == "monitored", service.log())
        return both

    # One worker, two calls at once: one of phones, one of other pitches without the exchange.
    sid, other = service.session(), service.session()
    others = {"inmate": 1500, "outside": 2500}
    publishers = []
    with service.bridge(sid):
        for side, hz in others.items():
            with wave.open(str(tmp_path / f"{side}.wav"), "wb") as tone:
                tone.setparams((1, 2, 16_000, 0, "NONE", ""))
                tone.writeframes(array("h", wave_of(hz, 60_000)).tobytes())
            publishers.append(subprocess.Popen(
                [sys.executable, "-m", "vigilvoice.dev_publish", "--officer", DEV["x-dev-officer"],
                 "--session", other, "--side", side, "--wav", str(tmp_path / f"{side}.wav"),
                 "--api", str(service.api.base_url).rstrip("/")], cwd=ROOT, env=service.env,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        try:
            until(20, lambda: len(service.status(other)["participants"]) == 2, "no second call")
            service.notices(other)
            phones(sid)
            until(20, lambda: service.status(other)["monitoring"] == "monitored", "not captured")
            time.sleep(4)
            assert {service.status(c)["monitoring"] for c in (sid, other)} == {"monitored"}
            for call in (sid, other):
                assert service.api.post(f"/v1/live-sessions/{call}/end").status_code == 200
                until(20, lambda c=call: service.status(c)["status"] == "ended",  # type: ignore
                      "still open")
        finally:
            for publisher in publishers:
                publisher.kill()
                publisher.wait()
    pitches = (INMATE_HZ, OUTSIDE_HZ, *others.values())
    for call, mine in ((sid, (INMATE_HZ, OUTSIDE_HZ)), (other, tuple(others.values()))):
        for sound, own in zip(service.recorded(call), mine, strict=True):
            levels = {hz: round(loudest(sound, hz)) for hz in pitches}
            print("own pitch", own, "levels", levels, "samples", len(sound))
            assert levels.pop(own) > LOUD and max(levels.values()) < LOUD / 4, levels

    # The bridge dies: the exchange hangs up both phones, and the call does not stay open.
    sid = service.session()
    with service.bridge(sid):
        both = phones(sid)
        service.bridging.kill()
        assert all(phone.was_hung_up() for phone in both)
        until(60, lambda: service.status(sid)["status"] == "ended", "still open")
        print("bridge killed:", service.status(sid)["endReason"], service.status(sid)["failure"])
        assert service.status(sid)["monitoring"] != "monitored"

    # The live worker dies: nobody may talk on unmonitored.
    sid = service.session()
    with service.bridge(sid):
        both = phones(sid)
        service.workers[0].kill()
        assert all(phone.was_hung_up(40) for phone in both)
        assert service.status(sid)["failure"] == "worker_lost"
        assert service.status(sid)["monitoring"] == "failed"


def test_the_call_ends_when_a_phone_does_not_come_back(service: Service) -> None:
    sid = service.session()
    with service.bridge(sid):
        inmate = Talking(service.pbx.phone("1001"))
        outside = Talking(service.pbx.phone("1002"))
        until(15, lambda: len(service.status(sid)["participants"]) == 2, service.log())
        service.notices(sid)
        until(15, lambda: service.status(sid)["monitoring"] == "monitored", service.log())
        inmate.hang_up()
        assert outside.was_hung_up(20)
        until(20, lambda: service.status(sid)["status"] == "ended", "still open")
    [reason] = query(service.db.owner, "SELECT payload->>'reason' FROM live_events WHERE "
                     "call_id = :c AND type = 'session.ended'", c=sid)
    assert reason[0] == "party_left"


def test_a_phone_cannot_claim_another_extension() -> None:
    """Its Call-ID ends up in the announcement; line ends and commas in it change nothing."""
    async def go() -> list[dict[str, str]]:
        reader = asyncio.StreamReader()
        reader.feed_data(b"Event: UserEvent\r\nUserEvent: VigilvoiceAudio\r\nExtension: 1001\r\n"
                         b"SipCallId: x\r\nExtension: 1002\r\n\r\n")
        reader.feed_eof()
        return [event async for event in sip_bridge.events(reader)]

    [event] = asyncio.run(go())
    assert event["Extension"] == "1001"


def test_the_announcement_may_come_first_or_last() -> None:
    async def go() -> None:
        bridge = Bridge(sip_bridge.Exchange(_env_file=None), None)  # type: ignore
        first, last, stream = uuid4(), uuid4(), Stream("1001", "abc")
        bridge._stream(first).set_result(stream)
        assert await bridge._stream(first) == stream
        waiting = asyncio.ensure_future(bridge._stream(last))
        bridge._stream(last).set_result(stream)
        assert await waiting == stream

    asyncio.run(go())


def test_a_broken_connection_reads_as_a_hang_up() -> None:
    async def go() -> list[tuple[int, bytes]]:
        reader = asyncio.StreamReader()
        reader.feed_data(sip_bridge.message(AUDIO, b"ab") + bytes([AUDIO, 1]))
        reader.feed_eof()
        return [await sip_bridge.receive(reader), await sip_bridge.receive(reader)]

    assert asyncio.run(go()) == [(AUDIO, b"ab"), (HANGUP, b"")]


@contextmanager
def signed_in_api() -> Iterator[tuple[str, list[str], set[str]]]:
    """An API as with DEV_AUTH off: only a session it gave out itself lets a request in."""
    asked: list[str] = []
    sessions: set[str] = set()

    class Answers(BaseHTTPRequestHandler):
        def log_message(self, *_: Any) -> None: ...

        def answer(self) -> None:
            body = self.rfile.read(int(self.headers.get("content-length", 0)))
            asked.append(self.path)
            cookie, status, said = "", 200, {}
            if self.path == "/v1/auth/login":
                if json.loads(body) == {"staffNo": "BRIDGE", "password": "right"}:
                    cookie = f"vv_session=s{len(asked)}"
                    sessions.add(cookie)
                else:
                    status, said = 401, {"detail": "wrong"}
            elif self.path == "/dev" and self.headers.get("x-dev-officer") == "BRIDGE":
                pass  # as with DEV_AUTH on
            elif self.headers.get("cookie") not in sessions:
                status, said = 401, {"detail": "Sign in again"}
            self.send_response(status)
            if cookie:
                self.send_header("set-cookie", f"{cookie}; Path=/; HttpOnly")
            self.end_headers()
            self.wfile.write(json.dumps(said).encode())

        do_GET = do_POST = answer

    server = HTTPServer((HOST, 0), Answers)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://{HOST}:{server.server_port}", asked, sessions
    finally:
        server.shutdown()
        server.server_close()


def test_the_bridge_signs_in_and_again_when_its_session_has_ended() -> None:
    with signed_in_api() as (base, asked, sessions):
        api = Api(base, "BRIDGE", "right")
        api.ask("/a")
        api.ask("/b")
        assert asked == ["/v1/auth/login", "/a", "/b"]
        sessions.clear()  # 15 minutes without a call
        api.ask("/c")
        assert asked[3:] == ["/c", "/v1/auth/login", "/c"]


def test_a_refused_sign_in_says_so_without_the_password() -> None:
    with signed_in_api() as (base, asked, _):
        with pytest.raises(Refused, match="/v1/auth/login: 401 wrong"):
            Api(base, "BRIDGE", "not-it").ask("/a")
        assert asked == ["/v1/auth/login"]  # one try: more would lock the account
        # Without a password there is only the header, which this API does not accept.
        with pytest.raises(Refused, match="/a: 401 Sign in again"):
            Api(base, "BRIDGE").ask("/a")
        assert Api(base, "BRIDGE").ask("/dev") == {}
    with pytest.raises(SystemExit):
        Api("http://example.com", "BRIDGE", "right")
