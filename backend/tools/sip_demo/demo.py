"""The SIP demo: two software phones hold a synthetic call that VIGILVOICE monitors.

    python tools/sip_demo/demo.py            open the dashboard and type commands
    python tools/sip_demo/demo.py --check    run every step by itself, check it, and stop

    phone 1001 and 1002 -> Asterisk -> sip_bridge -> LiveKit -> live worker -> dashboard

It starts its own exchange, LiveKit, database, API, workers and dashboard, and removes them at
the end with everything they stored. All ports are on this computer only, so no real phone can
reach it: nothing but the voices made by speech.ps1 is ever captured. The live worker is the
normal one, without a key: transcription and detection are off, and no sound leaves here.
Windows only, for its voices. Needs Docker, Node.js, and the backend installed with [dev].
"""

import argparse
import io
import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave
from array import array
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

HERE = Path(__file__).parent
BACKEND = HERE.parents[1]
ROOT = BACKEND.parent
sys.path[:0] = [str(BACKEND), str(BACKEND / "tests")]
from test_sip_pbx import HOST, Message, Phone  # noqa: E402  the software phone of the tests

API_PORT, WEB_PORT, SIP_PORT, AMI_PORT, AUDIO_PORT = 8020, 3020, 5070, 5048, 9192
RTP = 11000
PROJECT = "vigilvoice-sip-demo"
STAFF = "TEST-001"
SCRIPT: list[dict[str, Any]] = json.loads((HERE / "script.json").read_text("utf-8"))
QUIET = b"\xff" * 160  # 20 ms of silence in G.711


def say(text: str) -> None:
    print(f"{time.strftime('%H:%M:%S')}  {text}", flush=True)


def mulaw(sample: int) -> int:
    """One 16-bit sample in G.711 mu-law, as the standard defines it."""
    sign, size = (0x80, -sample) if sample < 0 else (0, sample)
    size = min(size, 32635) + 0x84
    power = size.bit_length() - 8
    return ~(sign | power << 4 | size >> power + 3 & 0x0F) & 0xFF


class SoftPhone:
    """A phone in a call with 700. It sends silence, or the voice it is given."""

    def __init__(self, number: str, password: str) -> None:
        self.number, self.phone = number, Phone(number, password, SIP_PORT)
        self.over, self.sending, self.received = threading.Event(), True, 0
        self.voice: queue.Queue[bytes] = queue.Queue()
        self.sip = threading.Lock()
        if (code := self.phone.register(300)) != 200:
            raise RuntimeError(f"Extension {number} could not sign in: {code}")
        self.answer: Message = self.phone.call("700")
        if self.answer.status != 200:
            raise RuntimeError(f"700 did not answer {number}: {self.answer.first}")
        self.port = int(re.findall(r"m=audio (\d+)", self.answer.body)[0])
        self.phone.sip.settimeout(0.3)
        self.phone.rtp.settimeout(0.3)
        for work in (self._send, self._receive, self._listen):
            threading.Thread(target=work, daemon=True).start()

    def _send(self) -> None:
        count, began = 0, time.monotonic()
        while not self.over.is_set():
            if self.sending:
                try:
                    sound = self.voice.get_nowait()
                except queue.Empty:
                    sound = QUIET
                head = (0x80000000 | count & 0xFFFF).to_bytes(4, "big") + \
                    (count * 160 & 0xFFFFFFFF).to_bytes(4, "big") + b"demo"
                try:
                    self.phone.rtp.sendto(head + sound, (HOST, self.port))
                except OSError as e:  # Windows reports that an earlier packet was refused
                    say(f"phone {self.number}: a sound packet was not sent: {e}")
            count += 1
            time.sleep(max(began + count * 0.02 - time.monotonic(), 0))

    def _receive(self) -> None:
        while not self.over.is_set():
            try:
                self.phone.rtp.recv(2048)
                self.received += 1
            except OSError:
                pass

    def _listen(self) -> None:
        while not self.over.is_set():
            with self.sip:
                try:
                    message = self.phone.next()
                except OSError:
                    continue
                if message.first.startswith("BYE"):
                    self.phone.reply(message, "200 OK")
                    self.over.set()
                    say(f"phone {self.number}: the call was ended")
            time.sleep(0.01)

    def speak(self, sound: bytes) -> None:
        """Returns when it has been said, or the call is over."""
        for i in range(0, len(sound), 160):
            self.voice.put(sound[i:i + 160].ljust(160, b"\xff"))
        while not self.voice.empty() and self.sending and not self.over.wait(0.05):
            pass

    def hang_up(self) -> None:
        if not self.over.is_set():
            self.over.set()
            with self.sip:
                self.phone.sip.settimeout(5)
                self.phone.hang_up(self.answer)
            say(f"phone {self.number}: hung up")


class Demo:
    def __init__(self, folder: Path, web: bool) -> None:
        self.folder, self.web = folder, web
        self.running: dict[str, subprocess.Popen[bytes]] = {}
        self.phones: dict[str, SoftPhone] = {}
        self.call = ""
        self.password = secrets.token_urlsafe(12)
        owner, api, worker, livekit = (secrets.token_hex(24) for _ in range(4))
        db = "127.0.0.1:5563/vigilvoice_sip_demo"
        # Nothing of this computer's own settings: no key, no other database.
        kept = {k: v for k, v in os.environ.items() if not re.match(
            r"(GEMINI|GOOGLE|SARVAM|AI_|DATABASE|WORKER_|MIGRATION_|TEST_DATABASE|LIVEKIT|"
            r"DETECTION|RECORDING_|LIVE_)", k, re.I)}
        self.env = {
            **kept, "PYTHONPATH": str(BACKEND), "PYTHONUNBUFFERED": "1",
            "DEMO_DB_PASSWORD": owner, "DEMO_LIVEKIT_KEYS": f"demo: {livekit}",
            "MIGRATION_DATABASE_URL": f"postgresql+asyncpg://postgres:{owner}@{db}",
            "DATABASE_URL": f"postgresql+asyncpg://vigilvoice_api:{api}@{db}",
            "WORKER_DATABASE_URL": f"postgresql+asyncpg://vigilvoice_worker:{worker}@{db}",
            "LIVEKIT_URL": "ws://127.0.0.1:18880", "LIVEKIT_API_KEY": "demo",
            "LIVEKIT_API_SECRET": livekit, "APP_ENV": "development", "DEV_AUTH": "true",
            "DASHBOARD_ORIGIN": f"http://localhost:{WEB_PORT}", "PORT": str(WEB_PORT),
            "VIGILVOICE_API": f"http://127.0.0.1:{API_PORT}",
            "AUDIO_STORAGE_PATH": str(folder / "audio"), "STATE_PATH": str(folder / "state"),
            "AUDIT_CHECKPOINT_PATH": str(folder / "audit.jsonl"), "RECORDING_KEY_FILE": "",
            "GEMINI_API_KEY": "", "GEMINI_LIVE_ENABLED": "false", "GEMINI_FILE_ENABLED": "false",
            "DETECTION_ENABLED": "false",
            # A mistake here must not reach the internet.
            "HTTPS_PROXY": "http://127.0.0.1:9", "NO_PROXY": "127.0.0.1,localhost",
            "PBX_ADDRESS": HOST, "SIP_PORT": str(SIP_PORT), "AMI_PORT": str(AMI_PORT),
            "AUDIO_PORT": str(AUDIO_PORT), "RTP_START": str(RTP), "RTP_END": str(RTP + 9),
            **{n: secrets.token_hex(12)
               for n in ("SIP_PASSWORD_1001", "SIP_PASSWORD_1002", "AMI_PASSWORD")}}
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{API_PORT}", timeout=15,
                                 headers={"x-dev-officer": STAFF}, trust_env=False)

    # Starting and stopping

    def command(self, *command: str, cwd: Path | None = None, typed: str | None = None) -> str:
        done = subprocess.run(command, cwd=cwd or self.folder, env=self.env, input=typed,
                              text=True, capture_output=True, timeout=300)
        if done.returncode:
            raise RuntimeError(f"{' '.join(command[:6])} failed:\n{done.stdout}{done.stderr}")
        return done.stdout

    def compose(self, *arguments: str) -> None:
        """The exchange is deploy/asterisk, unchanged, under another name and other ports."""
        for project, file in ((PROJECT, HERE / "compose.yaml"),
                              (f"{PROJECT}-pbx", ROOT / "deploy" / "asterisk" / "compose.yaml")):
            self.command("docker", "compose", "-p", project, "--env-file", os.devnull,
                         "-f", str(file), *arguments)

    def start(self, name: str, *command: str, cwd: Path | None = None) -> None:
        with (self.folder / f"{name}.log").open("ab") as out:
            self.running[name] = subprocess.Popen(command, cwd=cwd or self.folder, env=self.env,
                                                  stdin=subprocess.DEVNULL, stdout=out,
                                                  stderr=subprocess.STDOUT)

    def stop(self, name: str) -> None:
        if process := self.running.pop(name, None):
            process.kill()
            process.wait()

    def log(self, name: str) -> str:
        return (self.folder / f"{name}.log").read_text("utf-8", "replace")

    def worker(self) -> None:
        self.start("live", sys.executable, "-m", "vigilvoice.worker", "live")
        self.until(30, lambda: self.get("/v1/live/health")["captureAvailable"],
                   "the live worker did not start", "live")

    def up(self) -> None:
        self.make_voices()
        self.serve("P-1")
        self.worker()
        self.dashboard()

    def make_voices(self) -> None:
        say("making the synthetic voices")
        self.command("powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                     str(HERE / "speech.ps1"), "-Out", str(self.folder))
        self.voices = []
        for i in range(len(SCRIPT)):
            with wave.open(str(self.folder / f"{i}.wav")) as spoken:
                assert spoken.getparams()[:3] == (1, 2, 8000)
                samples = array("h", spoken.readframes(spoken.getnframes()))
            self.voices.append(bytes(map(mulaw, samples)))

    def serve(self, *prisoners: str) -> None:
        """The exchange, LiveKit, a new database with its invented people, and the API."""
        say("starting the exchange, LiveKit and an empty database")
        self.compose("up", "-d", "--build", "--wait")
        py = sys.executable
        self.command(py, "-m", "vigilvoice.setup_db")
        self.command(py, "-m", "alembic", "upgrade", "head", cwd=BACKEND)
        self.command(py, "-m", "vigilvoice.setup_db", "--dev-officer", STAFF)
        self.all_people = [dict(re.findall(r"(\w+Id)=(\S+)", self.command(
            py, "-m", "vigilvoice.setup_db", "--dev-inmate", number, "--officer", STAFF)))
            for number in prisoners]
        self.people = self.all_people[0]
        self.command(py, "-m", "vigilvoice.officers", "set-password", STAFF, "--stdin",
                     typed=self.password + "\n")
        say("starting the API and the workers")
        self.start("api", py, "-m", "vigilvoice.serve", "--port", str(API_PORT))
        self.until(30, lambda: self.get("/v1/ready")["ready"], "the API did not start", "api")

    def dashboard(self) -> None:
        if self.web:
            node = shutil.which("node")
            if not node or not (ROOT / "dashboard" / "out" / "index.html").exists():
                raise RuntimeError("Build the dashboard first. In dashboard/: npm ci, then "
                                   "npm run build. Or use --no-dashboard.")
            self.start("dashboard", node, "scripts/serve.mjs", cwd=ROOT / "dashboard")

    def down(self) -> None:
        say("stopping and removing the demo")
        for phone in self.phones.values():
            phone.over.set()
        for name in list(self.running):
            self.stop(name)
        self.compose("down", "-v", "-t", "2")

    # The API, as the dashboard uses it

    def get(self, path: str) -> Any:
        return self.http.get(path).raise_for_status().json()

    def post(self, path: str, body: Any = None) -> Any:
        return self.http.post(path, json=body or {}).raise_for_status().json()

    def status(self) -> Any:
        return self.get(f"/v1/live-sessions/{self.call}")

    def until(self, seconds: float, what: Callable[[], Any], why: str, log: str = "") -> None:
        end = time.monotonic() + seconds
        while True:
            try:
                if what():
                    return
            except httpx.HTTPError:
                pass
            if time.monotonic() > end:
                raise RuntimeError(why + (f"\n{self.log(log)[-2000:]}" if log else ""))
            time.sleep(0.3)

    # What the demo can do

    def new_call(self) -> None:
        if self.call and self.status()["status"] != "ended":
            raise RuntimeError("The last call is still open. Type end first.")
        self.stop("bridge")
        self.call = self.post("/v1/live-sessions", {
            **self.people, "authorityRef": "TEST-ORDER-1"})["sessionId"]
        (self.folder / "bridge.log").write_bytes(b"")
        self.start("bridge", sys.executable, "-m", "vigilvoice.sip_bridge", "--officer", STAFF,
                   "--session", self.call, "--api", f"http://127.0.0.1:{API_PORT}")
        self.until(20, lambda: "connected to the exchange" in self.log("bridge"),
                   "the bridge did not start", "bridge")
        self.phones = {side: self.dial(side) for side in ("inmate", "outside")}
        self.until(15, lambda: sum(p["connected"] for p in self.status()["participants"]) == 2,
                   "the phones did not join", "bridge")
        say(f"both phones are in call {self.call[:8]}. Nothing is captured before the notices")

    def dial(self, side: str) -> SoftPhone:
        number = {"inmate": "1001", "outside": "1002"}[side]
        phone = SoftPhone(number, self.env[f"SIP_PASSWORD_{number}"])
        say(f"phone {number} ({side}): signed in and dialled 700")
        return phone

    def notices(self) -> None:
        for side in ("inmate", "outside"):
            self.post(f"/v1/live-sessions/{self.call}/notice", {"side": side})
        say("the notice is recorded for both sides")

    def talk(self) -> None:
        self.until(300, lambda: self.status()["monitoring"] == "monitored"
                   or self.status()["status"] == "ended", "capture was not confirmed", "live")
        say("monitored: the live worker captures both sides. The voices speak")
        time.sleep(1)
        for line, voice in zip(SCRIPT, self.voices, strict=True):
            self.phones[line["side"]].speak(voice)
            time.sleep(2)
        say("the voices have finished")

    def end(self) -> None:
        self.post(f"/v1/live-sessions/{self.call}/end")
        self.until(40, lambda: self.status()["status"] == "ended", "the call did not end", "live")
        say(f"the call ended: {self.status()['endReason']}")

    def crash(self) -> None:
        say("the live worker is killed in the middle of the call")
        self.stop("live")
        self.until(40, lambda: self.status()["status"] in ("ending", "ended"),
                   "the call went on without a worker", "api")
        say(f"the call was ended, reason {self.status()['failure']}. Starting a new worker")
        self.worker()
        self.until(40, lambda: self.status()["status"] == "ended", "it did not close", "live")

    def show(self) -> None:
        now = self.status()
        say(f"status {now['status']}, monitoring {now['monitoring']}, transcription "
            f"{now['transcription']}, missing audio {now['missingAudio'] or 'none'}, "
            f"failure {now['failure'] or 'none'}, end reason {now['endReason'] or 'none'}")


def check(demo: Demo) -> None:
    """Every step of the demo, with what must be true after it."""
    passed = 0

    def ok(name: str, good: Any, seen: Any = "") -> None:
        nonlocal passed
        if not good:
            raise RuntimeError(f"FAILED: {name}: {seen}")
        passed += 1
        say(f"  PASS {name} {seen}")

    demo.new_call()
    now = demo.status()
    ok("before the notices nothing is captured", now["monitoring"] == "pending" and
       not now["tracks"] and not now["captureStartedAt"])
    demo.notices()
    demo.talk()
    now = demo.status()
    audio = {t["side"]: t["audioMs"] for t in now["tracks"]}
    ok("the worker took both phones' tracks", set(audio) == {"inmate", "outside"})
    ok("the call is shown as monitored", now["monitoring"] == "monitored")
    demo.phones["inmate"].hang_up()
    demo.until(10, lambda: any(not p["connected"] for p in demo.status()["participants"]),
               "the hang-up was not seen")
    demo.phones["inmate"] = demo.dial("inmate")
    demo.until(15, lambda: demo.status()["monitoring"] == "monitored" and all(
        p["connected"] for p in demo.status()["participants"]), "it did not come back", "live")
    ok("a phone that hangs up and dials again is back in the same call",
       {p["side"]: p["joins"] for p in demo.status()["participants"]}
       == {"inmate": 2, "outside": 1})

    demo.phones["inmate"].sending = False
    demo.until(12, lambda: demo.status()["missingAudio"] == ["inmate"], "lost sound not noticed")
    ok("lost sound is shown as unmonitored", demo.status()["monitoring"] == "unmonitored")
    demo.phones["inmate"].sending = True
    demo.until(12, lambda: demo.status()["monitoring"] == "monitored", "it did not recover")
    ok("and it recovers", True)

    demo.end()
    demo.until(10, lambda: all(p.over.is_set() for p in demo.phones.values()),
               "a phone was left in the call")
    now = demo.status()
    audio = {t["side"]: sum(x["audioMs"] for x in now["tracks"] if x["side"] == t["side"])
             for t in now["tracks"]}
    ok("the worker received sound from both sides", min(audio.values()) > 10_000,
       str({side: f"{ms / 1000:.0f} s" for side, ms in audio.items()}))
    kept = demo.http.get(f"/v1/recordings/{demo.call}/audio").raise_for_status().content
    with wave.open(io.BytesIO(kept)) as recording:
        both = array("h", recording.readframes(recording.getnframes()))
    peaks = {"inmate": max(both[0::2]), "outside": max(both[1::2])}
    ok("and it was the voices, not silence", min(peaks.values()) > 3000, f"(peaks {peaks})")
    ok("ended by the officer, no failure, both phones hung up",
       now["endReason"] == "ended_by_officer" and now["failure"] is None and now["recorded"])

    demo.new_call()
    demo.notices()
    demo.until(20, lambda: demo.status()["monitoring"] == "monitored", "not monitored", "live")
    demo.crash()
    ok("a worker that dies ends the call, and the failure is shown",
       demo.status()["failure"] == "worker_lost" and demo.status()["monitoring"] == "failed")
    demo.until(10, lambda: all(p.over.is_set() for p in demo.phones.values()),
               "a phone was left in the call")
    say(f"ALL {passed} CHECKS PASSED")


HELP = """
  call      two software phones join a new call. Then, in the dashboard: Live monitoring,
            open the call, and press Record notice for both sides. The voices then speak
  notice    record both notices from here instead
  hangup    the inmate's phone hangs up         redial    it dials 700 again
  mute      its network stops sending sound     unmute    it comes back
  crash     the live worker is killed: the call must end and show why
  status    print the state of the call         end       the officer ends it
  quit      stop, and remove everything the demo stored
"""


def talk(demo: Demo) -> None:
    say(f"dashboard: http://localhost:{WEB_PORT}   staff number {STAFF}   "
        f"password {demo.password}")
    print(HELP)

    def speak() -> None:
        try:
            demo.talk()
        except Exception as e:
            say(f"the voices stopped: {e}")

    def call() -> None:
        demo.new_call()
        threading.Thread(target=speak, daemon=True).start()

    def redial() -> None:
        demo.phones["inmate"] = demo.dial("inmate")

    def sound(on: bool) -> None:
        demo.phones["inmate"].sending = on

    actions: dict[str, Callable[[], Any]] = {
        "call": call, "notice": demo.notices, "redial": redial, "crash": demo.crash,
        "hangup": lambda: demo.phones["inmate"].hang_up(), "mute": lambda: sound(False),
        "unmute": lambda: sound(True), "status": demo.show, "end": demo.end}
    while (typed := input("demo> ").strip().lower()) != "quit":
        if typed in actions:
            try:
                actions[typed]()
            except Exception as e:  # a wrong step must not end the demo
                say(f"not done: {e or type(e).__name__}")
        elif typed:
            print(HELP)


def main() -> None:
    parser = argparse.ArgumentParser(prog="demo.py")
    parser.add_argument("--check", action="store_true", help="run and check every step, then stop")
    parser.add_argument("--no-dashboard", action="store_true")
    args = parser.parse_args()
    if sys.platform != "win32":
        sys.exit("The demo uses the voices of Windows.")
    with tempfile.TemporaryDirectory(prefix="vigilvoice-sip-demo-",
                                     ignore_cleanup_errors=True) as folder:
        demo = Demo(Path(folder), not args.no_dashboard)
        failed = ""
        try:
            demo.up()
            (check if args.check else talk)(demo)
        except (KeyboardInterrupt, EOFError):
            pass
        except Exception as e:
            failed = str(e) or type(e).__name__
            for name in ("bridge", "live", "api"):
                if (demo.folder / f"{name}.log").exists():
                    print(f"--- {name}\n{demo.log(name)[-1500:]}")
            print("--- exchange\n" + subprocess.run(
                ["docker", "logs", "--tail", "15", f"{PROJECT}-pbx-asterisk-1"],
                capture_output=True, text=True).stdout)
        finally:
            demo.down()
    if failed:
        sys.exit(failed)


if __name__ == "__main__":
    main()
