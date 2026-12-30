"""Calls from the exchange, through transcription and threat detection to alerts.

REAL: Asterisk, the bridge, LiveKit, the live and detection workers with their Gemini and Sarvam
adapters, PostgreSQL and the API. FAKE: Google and Sarvam, which are servers in this file, on this
computer. They hear the sound that reaches them and answer by its pitch, and are told nothing
about calls. Each phone has its own pitch, so sound in the wrong call would show as its words.
This says nothing about how well the real models hear or judge.
"""

import asyncio
import json
import logging
import re
import secrets
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from conftest import DEV, Database, query
from test_gemini_live import FakeGoogle, pitch
from test_live import person
from test_livekit_integration import real  # noqa: F401
from test_sarvam_live import FakeRealtime
from test_sip_bridge import Service, Talking, mulaw_tone, run_service, until
from test_sip_pbx import HOST, Phone
from websockets.asyncio.server import ServerConnection, serve
from websockets.sync.client import connect

from vigilvoice.config import Settings

PITCHES = {"1001": 440, "1002": 880, "1003": 1500, "1004": 2500}
WORDS = {"1001": "I will bring a knife and stab him tomorrow.",
         "1002": "Please calm down and think of mother.",
         "1003": "I cannot breathe, call the doctor now.",
         "1004": "The blue soap comes on Friday."}
TONES = {number: mulaw_tone(hz) for number, hz in PITCHES.items()}


def heard(hz: float) -> str:
    return WORDS[min(PITCHES, key=lambda number: abs(PITCHES[number] - hz))]


class Google(FakeGoogle):
    """Speech. `cut` breaks every session, as a fault of the network does."""

    def __init__(self) -> None:
        super().__init__()
        self.open: set[ServerConnection] = set()

    async def handle(self, ws: ServerConnection) -> None:
        self.open.add(ws)
        try:
            await super().handle(ws)
        finally:
            self.open.discard(ws)

    async def answer(self, ws: ServerConnection, at: list[int], pieces: list[bytes],
                     said: set[str]) -> None:
        middle = pieces[at[len(at) // 2] // 100]
        await ws.send(json.dumps({"serverContent": {"inputTranscription": {
            "text": heard(pitch(middle)), "languageCode": "en-IN"}}}))
        await ws.send(json.dumps({"voiceActivity": {
            "type": "ACTIVITY_END", "audioOffset": f"{(at[-1] + 100) / 1000:.3f}s"}}))

    async def cut(self) -> int:
        sessions = list(self.open)
        for ws in sessions:
            await ws.close(1011, "Internal error encountered.")
        return len(sessions)


class Sarvam(FakeRealtime):
    def __init__(self) -> None:
        super().__init__()
        self.open: set[ServerConnection] = set()

    async def handle(self, ws: ServerConnection) -> None:
        self.open.add(ws)
        try:
            await super().handle(ws)
        finally:
            self.open.discard(ws)

    def words(self, hz: int) -> tuple[str, str]:
        return heard(hz), "en-IN"


class Judge:
    """Google's text model: a finding for the knife, the breath, and a code word IF its meaning
    was sent as a hint. The first request fails, as an overloaded server's does."""

    def __init__(self) -> None:
        self.windows: list[dict[str, Any]] = []

    def answer(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        window = json.loads(body["input"])
        self.windows.append(window)
        if len(self.windows) == 1:
            return 503, {"error": {"code": 503, "status": "UNAVAILABLE"}}
        found = []
        codes = {h["id"] for h in window.get("hints", []) if h["kind"] == "code_word"
                 and h["meaning"] == "a mobile phone"}
        for line in window["lines"]:
            for words, category, now in (("stab him", "planned_violence", "days"),
                                         ("cannot breathe", "distress", "now"),
                                         ("blue soap", "prohibited_activity", "days")):
                if words in line["text"] and (words != "blue soap" or line["id"] in codes):
                    found.append({
                        "evidence": [{"segment_id": line["id"], "quote": words}],
                        "interpretation": "FAKE", "indicators": [], "category": category,
                        "explanation": f"FAKE: the words '{words}' were said.",
                        "alternatives": [], "specificity": "some", "immediacy": now,
                        "certainty": "high", "language": "english"})
        return 200, {"id": f"int-{len(self.windows)}", "status": "completed",
                     "steps": [{"type": "model_output", "content": [
                         {"type": "text", "text": json.dumps({"findings": found[:10]})}]}],
                     "usage": {"total_input_tokens": 1, "total_output_tokens": 1}}


class Fakes:
    def __init__(self) -> None:
        self.google, self.sarvam, self.judge = Google(), Sarvam(), Judge()
        self.loop = asyncio.new_event_loop()
        self.env: dict[str, str] = {}

    def run(self, work: Any) -> Any:
        return asyncio.run_coroutine_threadsafe(work, self.loop).result(10)


@contextmanager
def stand_ins() -> Iterator[Fakes]:
    """Also used by tools/sip_demo/dashboard_demo.py."""
    fakes = Fakes()
    logging.getLogger("websockets.server").setLevel(logging.CRITICAL)  # a killed worker
    threading.Thread(target=fakes.loop.run_forever, daemon=True).start()

    async def start(handle: Any) -> Any:
        return await serve(handle, HOST, 0)

    judge = fakes.judge

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            status, answer = judge.answer(json.loads(
                self.rfile.read(int(self.headers["content-length"]))))
            out = json.dumps(answer).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *_: Any) -> None:
            pass

    speech, sarvam = (fakes.run(start(x.handle)) for x in (fakes.google, fakes.sarvam))
    http = ThreadingHTTPServer((HOST, 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    fakes.env = {
        "FAKE_GOOGLE_LIVE": f"http://{HOST}:{speech.sockets[0].getsockname()[1]}",
        "FAKE_GOOGLE_DETECTION": f"http://{HOST}:{http.server_port}",
        "FAKE_SARVAM": f"ws://{HOST}:{sarvam.sockets[0].getsockname()[1]}/ws",
        "GEMINI_API_KEY": "not-a-real-key", "SARVAM_API_KEY": "not-a-real-key",
        "GEMINI_LIVE_ENABLED": "true", "DETECTION_ENABLED": "true",
        "AI_PROVIDER": "GEMINI", "TRANSCRIPTION_PROVIDER": "", "DETECTION_PROVIDER": "",
        "AI_FALLBACK_PROVIDER": "", "DETECTION_DEBOUNCE_S": "1", "DETECTION_RETRY_S": "1",
        # A mistake must not reach the internet.
        "HTTPS_PROXY": f"http://{HOST}:9", "HTTP_PROXY": "", "NO_PROXY": f"{HOST},localhost"}
    yield fakes
    http.shutdown()
    fakes.run(fakes.google.cut())
    for server in (speech, sarvam):
        server.close()
    fakes.loop.call_soon_threadsafe(fakes.loop.stop)


@pytest.fixture
def ai() -> Iterator[Fakes]:
    with stand_ins() as fakes:
        yield fakes


class Speaking(Talking):
    """A phone that says its pitch when it is told to, and is silent otherwise."""

    def __init__(self, phone: Phone) -> None:
        self.left = 0  # frames of 20 ms still to say
        super().__init__(phone)

    def _send(self) -> None:
        count, started, tone = 0, time.monotonic(), TONES[self.phone.number]
        while not self.over:
            at = count * 160 % 8000
            sound = tone[at:at + 160] if self.left > 0 else b"\xff" * 160
            self.left = max(self.left - 1, 0)
            head = (0x80000000 | count & 0xFFFF).to_bytes(4, "big") + \
                (count * 160).to_bytes(4, "big") + b"test"
            self.phone.rtp.sendto(head + sound, (HOST, self.port))
            count += 1
            time.sleep(max(started + count * 0.02 - time.monotonic(), 0))


Phones = dict[str, Speaking]


def dial(service: Service, *numbers: str) -> Phones:
    return {number: Speaking(service.pbx.phone(number)) for number in numbers}


def say(phones: Phones, seconds: float = 1.5) -> None:
    """All at once: the worst case for a mix-up."""
    for phone in phones.values():
        phone.left = int(seconds * 50)


def transcript(service: Service, sid: str) -> list[tuple[str, str]]:
    return [(x["channel"], x["text"]) for x in service.api.get(
        f"/v1/live-sessions/{sid}/transcript").json()["segments"]]


def alerts(service: Service, sid: str) -> list[dict[str, Any]]:
    return list(service.api.get("/v1/alerts", params={"callId": sid}).json()["alerts"])


def monitored(service: Service, sid: str) -> Callable[[], bool]:
    return lambda: bool(service.status(sid)["monitoring"] == "monitored")


def begin(service: Service, who: dict[str, str]) -> str:
    made = service.api.post("/v1/live-sessions", json=who)
    assert made.status_code == 201, made.text
    return str(made.json()["sessionId"])


def join(service: Service, sid: str, *numbers: str) -> Phones:
    phones = dial(service, *numbers)
    until(20, lambda: len(service.status(sid)["participants"]) == 2, service.log())
    service.notices(sid)
    until(20, monitored(service, sid), service.log())
    # The bridge sees the worker, and lets sound through, up to 2.7 s after this. Until then the
    # other phone hears nothing either, so nothing is said that is not captured.
    time.sleep(4)
    return phones


class Feed:
    """What the dashboard is sent while the calls go on."""

    def __init__(self, service: Service) -> None:
        self.got: list[dict[str, Any]] = []
        ticket = service.api.post("/v1/live/ws-tickets").json()["ticket"]
        base = str(service.api.base_url).rstrip("/")
        self.socket = connect(base.replace("http", "ws", 1) + "/v1/live/events",
                              proxy=None, additional_headers=DEV).__enter__()
        self.socket.send(json.dumps({"type": "auth", "ticket": ticket}))
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        try:
            for raw in self.socket:
                self.got.append(json.loads(raw))
        except Exception:  # closed at the end of the test
            pass

    def of(self, kind: str, sid: str) -> list[dict[str, Any]]:
        return [e for e in self.got if e["type"] == kind and sid in json.dumps(e)]


LINE_2 = {n: secrets.token_hex(12) for n in ("SIP_PASSWORD_1003", "SIP_PASSWORD_1004")}
LIVE, DETECTION = (["-m", "tests.local_ai_worker", kind] for kind in ("live", "detection"))


def test_two_sip_calls_at_once_with_transcripts_and_alerts(
        real: Settings, db: Database, tmp_path: Path, ai: Fakes) -> None:  # noqa: F811
    codes = tmp_path / "code-words.json"
    codes.write_text(json.dumps({"blue soap": "a mobile phone"}), "utf-8")
    for service in run_service(real, db, tmp_path, [LIVE, LIVE, DETECTION], LINE_2, **ai.env,
                               LIVE_MAX_CALLS="1", CODE_WORDS_FILE=str(codes)):
        first, second = person(db), person(db)
        feed = Feed(service)
        with service.bridge(lines={"1001": first["inmateId"], "1003": second["inmateId"]}):
            # Nobody has a call open: a phone is not put anywhere.
            assert Talking(service.pbx.phone("1001")).was_hung_up()

            a, b = begin(service, first), begin(service, second)
            phones_a = join(service, a, "1001", "1002")
            phones_b = join(service, b, "1003", "1004")
            assert monitored(service, a)() and monitored(service, b)()
            print("active SIP channels:", service.pbx.cli("core show channels count").split("\n")[0])
            assert "4 active channels" in service.pbx.cli("core show channels count")

            owners = dict(query(db.owner, "SELECT call_id::text, lease_owner FROM live_sessions "
                                "WHERE status = 'active'"))
            assert len(set(owners.values())) == 2, owners  # a worker each

            for _ in range(2):  # the same words twice: still one alert for each finding
                say(phones_a | phones_b)
                time.sleep(4)
            a_says = {("inmate", WORDS["1001"]), ("outside", WORDS["1002"])}
            b_says = {("inmate", WORDS["1003"]), ("outside", WORDS["1004"])}
            for sid, says in ((a, a_says), (b, b_says)):
                until(15, lambda sid=sid: len(transcript(service, sid)) >= 4,  # type: ignore
                      f"lines missing: {transcript(service, sid)}")
                lines = transcript(service, sid)
                print("transcript", lines)
                assert len(lines) == 4 and set(lines) == says
                assert service.status(sid)["transcription"] == "ok"

            until(30, lambda: len(alerts(service, a)) == 1 and len(alerts(service, b)) == 2,
                  "alerts missing")
            check_alerts(service, a, {"planned_violence": ("stab him", "inmate")})
            check_alerts(service, b, {"distress": ("cannot breathe", "inmate"),
                                      "prohibited_activity": ("blue soap", "outside")})
            # The dashboard was told as it happened: words while they were spoken, then lines.
            for sid, says in ((a, a_says), (b, b_says)):
                counts = {kind: len(feed.of(kind, sid)) for kind in
                          ("transcript.partial", "transcript.final", "alert.created")}
                print("events", counts)
                assert counts["transcript.partial"] and counts["transcript.final"] == 4
                assert counts["alert.created"] == len(alerts(service, sid))
            # No request to the model held lines of both calls.
            for window in ai.judge.windows:
                said = {line["text"] for line in window["lines"]}
                assert said <= {t for _, t in a_says} or said <= {t for _, t in b_says}, said

            # One phone of A hangs up and comes back. B does not notice.
            phones_a["1001"].hang_up()
            until(10, lambda: any(not p["connected"] for p in service.status(a)["participants"]),
                  "not seen")
            assert monitored(service, b)()
            phones_a |= dial(service, "1001")
            until(15, lambda: monitored(service, a)() and all(
                p["connected"] for p in service.status(a)["participants"]), service.log())

            # The provider drops every session in the middle. Both calls are heard again.
            assert ai.run(ai.google.cut()) >= 4
            time.sleep(1)
            say(phones_a | phones_b)
            for sid, says in ((a, a_says), (b, b_says)):
                until(25, lambda sid=sid: len(transcript(service, sid)) >= 6,  # type: ignore
                      f"not transcribed again: {transcript(service, sid)}")
                assert len(transcript(service, sid)) == 6 and set(transcript(service, sid)) == says

            # A ends; B goes on. The same phones then have a new call, with its own transcript.
            assert service.api.post(f"/v1/live-sessions/{a}/end").status_code == 200
            assert all(phone.was_hung_up() for phone in phones_a.values())
            until(20, lambda: service.status(a)["status"] == "ended", "still open")
            assert monitored(service, b)()
            c = begin(service, first)
            phones_c = join(service, c, "1001", "1002")
            say(phones_b | phones_c)
            until(20, lambda: len(transcript(service, c)) == 2 and len(transcript(service, b)) == 8,
                  f"{transcript(service, c)} {transcript(service, b)}")
            assert set(transcript(service, c)) == a_says and len(transcript(service, a)) == 6

            # The worker of one call dies: that call ends and says why. The other is captured on.
            service.workers[0].kill()
            until(40, lambda: "worker_lost" in {service.status(x)["failure"] for x in (b, c)},
                  "the lost worker was not noticed")
            [dead] = [x for x in (b, c) if service.status(x)["failure"]]
            alive, phones = (c, phones_c) if dead == b else (b, phones_b)
            assert all(p.was_hung_up() for p in (phones_b if dead == b else phones_c).values())
            before = len(transcript(service, alive))
            say(phones)
            until(15, lambda: len(transcript(service, alive)) == before + 2, "not heard any more")
            assert monitored(service, alive)()
            assert service.api.post(f"/v1/live-sessions/{alive}/end").status_code == 200
            until(20, lambda: service.status(alive)["status"] == "ended", "still open")

        # After the whole calls were read again: still one alert for each finding.
        until(30, lambda: not query(db.owner, "SELECT 1 FROM detection_jobs WHERE status IN "
                                    "('queued', 'running')"), "analysis not finished")
        assert [len(alerts(service, x)) for x in (a, b, c)] == [1, 2, 1]
        assert ai.judge.windows[1]["lines"], "the failed request was not made again"

        # Every stored track belongs to the SIP call the bridge joined to that session.
        joined = {track: (call, side) for call, side, track in re.findall(
            r"joined: call=(\S+) side=(\S+) track=(\S+) ", service.log())}
        sip = re.findall(r"joined: .*extension=(\S+) sip_call_id=(\S+)", service.log())
        stored = query(db.owner, "SELECT track_sid, call_id::text, side FROM live_tracks")
        assert {t: (call, side) for t, call, side in stored} == joined
        assert len(joined) == 7 == len({call_id for _, call_id in sip})


def check_alerts(service: Service, sid: str, expected: dict[str, tuple[str, str]]) -> None:
    found = {x["category"]: x for x in alerts(service, sid)}
    assert set(found) == set(expected)
    own = set(transcript(service, sid))
    for category, (quote, side) in expected.items():
        alert = found[category]
        print("alert", category, alert["severity"], alert["status"])
        assert alert["callId"] == sid and alert["requiresHumanReview"] is True
        assert alert["status"] == "open" and alert["closure"] is None \
            and alert["acknowledgedAt"] is None
        proof = service.api.get(f"/v1/alerts/{alert['alertId']}/evidence").json()
        shown = json.dumps(proof)
        assert quote in shown and side in shown
        other = {t for t in WORDS.values() if t not in {text for _, text in own}}
        assert not any(text in shown for text in other)


def test_sarvam_transcribes_a_sip_call_and_gemini_takes_over(
        real: Settings, db: Database, tmp_path: Path, ai: Fakes) -> None:  # noqa: F811
    for service in run_service(real, db, tmp_path, [LIVE], None, **ai.env | {
            "TRANSCRIPTION_PROVIDER": "SARVAM", "AI_FALLBACK_PROVIDER": "GEMINI"}):
        who = person(db)
        with service.bridge(lines={"1001": who["inmateId"]}):
            sid = begin(service, who)
            phones = join(service, sid, "1001", "1002")
            say(phones)
            until(20, lambda: len(transcript(service, sid)) == 2, "Sarvam's lines are missing")
            ai.sarvam.mode = "no_credit"  # the balance is spent, and its sessions break
            for ws in list(ai.sarvam.open):
                ai.run(ws.close(1011, "Internal error"))
            time.sleep(1)
            say(phones)
            until(30, lambda: len(transcript(service, sid)) == 4, "nobody took over")
            assert set(transcript(service, sid)) == {
                ("inmate", WORDS["1001"]), ("outside", WORDS["1002"])}
            service.api.post(f"/v1/live-sessions/{sid}/end")
            until(20, lambda: service.status(sid)["status"] == "ended", "still open")
        used = query(db.owner, "SELECT provider, count(*) FROM transcription_streams WHERE "
                     "call_id = :c AND error_code IS NULL GROUP BY 1", c=sid)
        print("sessions by provider", used)
        assert {name for name, _ in used} >= {"google"}
        [kept] = query(db.owner, "SELECT provider FROM transcripts WHERE call_id = :c", c=sid)
        assert kept[0] == "sarvam+google"
