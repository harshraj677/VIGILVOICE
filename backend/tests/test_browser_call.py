"""REAL browsers (Chrome and Edge, headless), REAL LiveKit and WebRTC, real PostgreSQL,
and real officer sign-in in production mode. Everything is on this one computer.

Two things are FAKE: each browser's microphone is a WAV file of beeps, and the
transcriber measures pitch instead of writing words. Skipped without LiveKit or
without an installed browser. The last test uses synthetic speech and REAL Google
transcription instead, and runs only when asked for: see test_gemini_real.py.
"""

import asyncio
import io
import math
import re
import struct
import threading
import wave
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from difflib import SequenceMatcher
from pathlib import Path
from statistics import median
from typing import Any

import pytest
import uvicorn

from browser import Browser, Tab, installed
from conftest import Database, query
from test_call_page import PASSWORD, give_passwords
from test_gemini_real import SPEECH, normal, real_settings, speech
from test_live import person, work
from test_livekit_integration import Measuring, pitch_of, primed, real
from vigilvoice.api import create_app
from vigilvoice.config import Settings
from vigilvoice.gemini_live import GeminiLiveTranscriber
from vigilvoice.live import WorkerLive
from vigilvoice.live_pipeline import RATE
from vigilvoice.live_recording import complete
from vigilvoice.live_worker import Supervisor, audio_store
from vigilvoice.livekit_service import LiveKitRooms

__all__ = ["real"]  # a fixture used by name
PITCH = {"inmate": 500, "outside": 1500}  # Hz
OTHER = {"inmate": "outside", "outside": "inmate"}
# What a page is playing from the other person: its loudest frequency over two seconds.
HEARD = """(async () => {
  const audio = document.querySelector("#call audio");
  if (!audio || audio.muted) return 0;
  const context = new AudioContext();
  await context.resume();
  const analyser = new AnalyserNode(context, { fftSize: 4096 });
  context.createMediaStreamSource(audio.srcObject).connect(analyser);
  const bins = new Float32Array(analyser.frequencyBinCount);
  let loudest = -Infinity, bin = 0;
  for (let i = 0; i < 40; i++) {
    await new Promise((done) => setTimeout(done, 50));
    analyser.getFloatFrequencyData(bins);
    bins.forEach((db, at) => { if (db > loudest) { loudest = db; bin = at; } });
  }
  const hz = bin * context.sampleRate / analyser.fftSize;
  await context.close();
  return loudest > -90 ? Math.round(hz) : 0;
})()"""


def beeps(path: Path, hz: int) -> Path:
    """Short beeps with pauses: a steady tone would be removed as background noise."""
    rate = 48_000
    samples = [int(12_000 * math.sin(2 * math.pi * hz * i / rate)) if i % 14_400 < 9_600 else 0
               for i in range(rate * 6)]
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", ""))
        w.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return path


@asynccontextmanager
async def serving(cfg: Settings, port: int = 0) -> AsyncIterator[str]:
    """The service as `python -m vigilvoice.serve` runs it, on a free port or this one."""
    server = uvicorn.Server(uvicorn.Config(create_app(cfg), host="127.0.0.1", port=port,
                                           log_level="warning", proxy_headers=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    async with asyncio.timeout(15):
        while not server.started:
            await asyncio.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    finally:
        server.should_exit = True
        await asyncio.to_thread(thread.join, 15)


class Stage:
    """The officer's desk and the two parties, each as on a device of its own."""

    def __init__(self, site: str, desk: Tab, parties: dict[str, Tab]) -> None:
        self.site, self.desk, self.parties = site, desk, parties
        self.links: dict[str, str] = {}

    async def start(self, private: bool) -> str:
        """The officer signs in, starts the call and copies both links."""
        desk = self.desk
        await desk.open(f"{self.site}/call")
        await desk.until("#sign-in h2", "Officer sign-in")
        await desk.type("#sign-in [name=staffNo]", "MON-A")
        await desk.type("#sign-in [name=password]", PASSWORD)
        await desk.click("#sign-in button")
        await desk.until("#choose h2", "Start a call")
        if private:
            await desk.until("#choose-private", "private call with a lawyer")
        else:
            await desk.type("#authority input", "ORDER-1")
        await desk.click("#choose button")
        await desk.until("#monitoring", "Private call" if private else "Waiting for both people")
        # The computer's own clipboard is left alone.
        await desk.js("navigator.clipboard.writeText = async (text) => { window.copied = text; }")
        for side in self.parties:
            await desk.click(f"[data-link={side}]")
            await desk.until(f"[data-link={side}]", "Copied")
            self.links[side] = await desk.js("window.copied")
            assert self.links[side].startswith(f"{self.site}/call#ey")
        return str(await desk.js("location.hash")).removeprefix("#call=")

    async def join_both(self) -> None:
        for side, tab in self.parties.items():
            await self.read_notice(side, "monitored", "This call will be recorded.")
            await tab.click("[data-do=join]")
        for tab in self.parties.values():
            await tab.until("#call-state", "Connected. You can talk.")
        await self.desk.until("#monitoring", "Recorded and monitored")

    async def read_notice(self, side: str, kind: str, says: str) -> None:
        tab = self.parties[side]
        await tab.open(self.links[side])
        await tab.until(f"#notice [data-notice={kind}]", says)
        assert await tab.js("location.href") == f"{self.site}/call#used"  # the token is gone
        assert await tab.js("document.cookie + localStorage.length + sessionStorage.length") == "00"

    async def hear_each_other(self) -> None:
        heard = await asyncio.gather(*(tab.js(HEARD) for tab in self.parties.values()))
        for side, hz in zip(self.parties, heard):
            assert abs(hz - PITCH[OTHER[side]]) < 60, (side, "hears", hz)

    def problems(self) -> list[str]:
        """Errors in any page, blocked content included. Not signed in is not an error."""
        return [p for tab in (self.desk, *self.parties.values()) for p in tab.problems
                if not ("401" in p and p.rstrip().endswith(("/v1/live/contacts", "/v1/auth/me")))
                and "favicon.ico" not in p]


@asynccontextmanager
async def stage(cfg: Settings, repo: WorkerLive, tmp: Path, transcriber: Any,
                voices: tuple[Path, Path] | None = None) -> AsyncIterator[Stage]:
    programs = installed()
    one, two = voices or (beeps(tmp / "one.wav", PITCH["inmate"]),
                          beeps(tmp / "two.wav", PITCH["outside"]))
    rooms, stop = LiveKitRooms(cfg), asyncio.Event()
    working = asyncio.create_task(Supervisor(cfg, repo, rooms, transcriber).run(stop))
    try:
        async with (serving(cfg) as site,
                    Browser(programs[0], tmp / "one", one) as a,
                    Browser(programs[-1], tmp / "two", two) as b):
            yield Stage(site, await a.tab(), {"inmate": await a.tab(), "outside": await b.tab()})
    finally:
        stop.set()
        await working
        await rooms.close()


async def choose(tab: Tab, language: str) -> None:
    await tab.js(f"""(() => {{ const e = document.querySelector('#language'); e.value = {language!r};
        e.dispatchEvent(new Event('change', {{bubbles: true}})) }})()""")


@pytest.mark.parametrize("language, title, wrong, start", [
    ("kn", "ಅಧಿಕಾರಿಗಳ ಸೈನ್-ಇನ್", "ಪಾಸ್‌ವರ್ಡ್ ತಪ್ಪಾಗಿದೆ", "ಕರೆ ಆರಂಭಿಸಿ"),
    ("hi", "अधिकारी साइन-इन", "पासवर्ड गलत है", "कॉल शुरू करें")])
def test_an_officer_starts_a_call_in_another_language(
        cfg_live: Settings, db: Database, tmp_path: Path, language: str, title: str, wrong: str, start: str) -> None:
    person(db)

    async def go() -> None:
        async with (serving(cfg_live) as site,
                    Browser(installed()[0], tmp_path / "one", beeps(tmp_path / "one.wav", 500)) as browser):
            tab = await browser.tab()
            await tab.open(f"{site}/call")
            await tab.until("#sign-in h2", "Officer sign-in")
            await choose(tab, language)
            await tab.until("#sign-in h2", title)
            for password, where, says in (("wrong password here", "#message", wrong), (PASSWORD, "#choose h2", start)):
                await tab.js("document.querySelector('#sign-in').reset()")
                await tab.type("#sign-in [name=staffNo]", "MON-A")
                await tab.type("#sign-in [name=password]", password)
                await tab.click("#sign-in button")
                await tab.until(where, says)
            english = """[...document.querySelectorAll('main *')].filter(e => !e.closest('[lang=en], [hidden]')
                && !e.closest('option:not(:checked)')).flatMap(e => [...e.childNodes].filter(n => n.nodeType === 3)
                .map(n => n.data.trim()).concat(e.placeholder || [])).filter(x => /[A-Za-z]{2,}/.test(x))"""
            # Only names stay: the system, and this contact of prisoner "Test" and relation "test".
            left = [x for x in await tab.js(english) if x != "VIGILVOICE"]
            assert len(left) == 1 and re.fullmatch(r"[0-9a-f]{8} Test [^A-Za-z]* test[^A-Za-z]*", left[0]), left
            await tab.command("Page.reload")  # the choice is in the address
            await tab.until("#choose h2", start)
            assert await tab.js("localStorage.length + sessionStorage.length") == 0

    asyncio.run(go())


@pytest.fixture
def cfg_live(real: Settings, db: Database) -> Settings:
    if not installed():
        pytest.skip("no Chrome or Edge is installed")
    give_passwords(db)
    cfg = real.model_copy(update={"app_env": "production", "contact_policy_ref": "TEST-POLICY", "dev_auth": False, "party_left_s": 3})
    primed(cfg)
    return cfg


def test_two_browsers_hold_a_monitored_call(cfg_live: Settings, db: Database,
                                            tmp_path: Path) -> None:
    person(db)

    async def call(repo: WorkerLive) -> str:
        async with stage(cfg_live, repo, tmp_path, Measuring()) as s:
            call_id = await s.start(private=False)
            inmate, outside = s.parties["inmate"], s.parties["outside"]
            # Each reads the notice before their microphone is used.
            await s.read_notice("inmate", "monitored", "This call will be recorded.")
            await inmate.click("[data-do=join]")
            await inmate.until("#call-state", "Waiting for the other person")
            await s.desk.until("#inmate-state", "Joined")
            assert await s.desk.seen("#outside-state") == "Not joined"
            await s.read_notice("outside", "monitored", "यह कॉल रिकॉर्ड की जाएगी")
            await outside.click("[data-do=join]")
            for tab in s.parties.values():
                await tab.until("#call-state", "Connected. You can talk.")
                assert "recorded and monitored" in await tab.seen("#call-label")
            await s.desk.until("#monitoring", "Recorded and monitored")
            await s.hear_each_other()
            assert await inmate.seen("#talked") != "0:00"
            # Everyone reads the page in a language of their own, in the middle of the call.
            for tab, language, where, says in (
                    (s.desk, "kn", "#monitoring", "ರೆಕಾರ್ಡ್ ಆಗುತ್ತಿದೆ, ನಿಗಾದಲ್ಲಿದೆ"), (outside, "hi", "#call-state", "आप बात कर सकते हैं"),
                    (inmate, "kn", "#call-label", "ನಿಗಾದಲ್ಲಿದೆ")):
                await choose(tab, language)
                await tab.until(where, says)
                assert await tab.js("document.documentElement.lang") == language
            assert await s.desk.seen("#inmate-state") == "ಸೇರಿದ್ದಾರೆ"
            await s.desk.until("#lines", "ಕೈದಿ: ")
            await s.hear_each_other()
            for tab in (s.desk, inmate, outside):
                await choose(tab, "en")
            # Lines reach the officer's page as they are saved, each on its own side.
            await s.desk.until("#lines", "Inmate: ")
            await s.desk.until("#lines", "Outside party: ")
            # An officer who reloads the page still has the call.
            await s.desk.command("Page.reload")
            await s.desk.until("#monitoring", "Recorded and monitored")
            assert await s.desk.seen("#inmate-state") == "Joined"

            await outside.click("[data-do=leave]")
            await outside.until("#message", "You ended the call.")
            await inmate.until("#call-state", "The other person has left.")
            await inmate.until("#message", "The call has ended.")
            await s.desk.until("#desk-end", "a person left. The recording is stored.")
            assert s.problems() == []
            for side, tab in s.parties.items():
                assert await tab.js("document.querySelectorAll('audio').length") == 0
                await tab.open("about:blank")
                await tab.open(s.links[side])  # the same link again
                await tab.until("#message", "This call has ended.")
            return call_id

    call_id = work(cfg_live, call)
    [(status, reason, monitored)] = query(
        db.owner, "SELECT l.status, l.end_reason, c.monitored FROM live_sessions l "
        "JOIN calls c ON c.id = l.call_id WHERE l.call_id = :c", c=call_id)
    assert (status, reason, monitored) == ("ended", "party_left", True)
    accepted = query(db.owner, "SELECT actor FROM audit_log WHERE action='live_notice_recorded'")
    assert sorted(r[0] for r in accepted) == ["device:inmate", "device:outside"]
    # Each voice is on its own channel of the recording, and in its own lines.
    recording = complete(audio_store(cfg_live), call_id)  # already stored: read again
    [(sha256,)] = query(db.owner, "SELECT audio_sha256 FROM calls WHERE id = :c", c=call_id)
    assert recording and recording.sha256 == sha256
    with wave.open(io.BytesIO((cfg_live.audio_storage_path / recording.key).read_bytes())) as w:
        both = struct.unpack(f"<{w.getnframes() * 2}h", w.readframes(w.getnframes()))
    for channel, side in enumerate(("inmate", "outside")):
        samples = both[channel::2]
        heard = [p for i in range(0, len(samples), RATE // 2)
                 if (p := pitch_of(samples[i:i + RATE // 2]))]
        # 500 or 1500 Hz, not a mix. Now and then the browser adds a low thump, which moves one
        # of the readings by up to 190 Hz. The usual one is exact.
        assert len(heard) >= 6 and abs(median(heard) - PITCH[side]) < 75, (side, heard)
        lines = [int(r[0]) for r in query(db.owner, "SELECT text FROM transcript_segments "
                                          "WHERE channel = :s", s=side)]
        assert lines and all(abs(p - PITCH[side]) < 250 for p in [*heard, *lines]), (side, heard, lines)


def test_a_private_call_between_two_browsers_leaves_nothing(cfg_live: Settings, db: Database,
                                                            tmp_path: Path) -> None:
    """T10: no recording, no words, no participant but the two parties."""
    person(db, privileged=True)
    transcriber = Measuring()

    async def call(repo: WorkerLive) -> None:
        async with stage(cfg_live, repo, tmp_path, transcriber) as s:
            call_id = await s.start(private=True)
            for side, tab in s.parties.items():
                await s.read_notice(side, "private", "VIGILVOICE does not record")
                await tab.click("[data-do=join]")
            for tab in s.parties.values():
                await tab.until("#call-state", "Connected. You can talk.")
                assert "Not recorded" in await tab.seen("#call-label")
            await s.hear_each_other()
            rooms = LiveKitRooms(cfg_live)
            assert await rooms.identities(call_id) == {"inmate", "outside"}
            await rooms.close()
            assert "Private call" in await s.desk.seen("#monitoring")
            assert not await s.desk.seen("#captions")
            await s.desk.click("[data-do=end]")
            for tab in s.parties.values():
                await tab.until("#message", "The call has ended.")
            await s.desk.until("#desk-end", "ended by an officer. There is no recording.")
            assert s.problems() == []

    work(cfg_live, call)
    assert transcriber.audio == {}
    assert query(db.owner, "SELECT audio_key, audio_sha256, status FROM calls") == [
        (None, None, "complete")]
    for table in ("transcripts", "transcription_streams", "live_partials", "live_tracks"):
        assert query(db.owner, f"SELECT count(*) FROM {table}") == [(0,)], table
    assert not list(cfg_live.audio_storage_path.glob("originals/*"))


def test_the_officers_page_finds_its_way_back_after_a_restart(
        cfg_live: Settings, db: Database, tmp_path: Path) -> None:
    person(db, privileged=True)

    async def call(_: WorkerLive) -> None:
        async with Browser(installed()[0], tmp_path / "desk",
                           beeps(tmp_path / "one.wav", PITCH["inmate"])) as browser:
            desk = await browser.tab()
            async with serving(cfg_live) as site:
                await Stage(site, desk, {}).start(private=True)
            await desk.until("#monitoring", "Unknown. Connecting again")
            await desk.until("#message", "The service cannot be reached.")
            async with serving(cfg_live, int(site.rpartition(":")[2])):
                await desk.until("#monitoring", "Private call")
                assert not await desk.seen("#message")
                await desk.click("[data-do=end]")
                await desk.until("#desk-end", "ended by an officer.")

    work(cfg_live, call)


def repeating(name: str, path: Path) -> Path:
    """The browser repeats its microphone file. A pause goes in between: Google finishes a
    line only at a pause, and merges a sentence said twice without one."""
    with wave.open(str(SPEECH / f"{name}.wav"), "rb") as r, wave.open(str(path), "wb") as w:
        w.setparams(r.getparams())
        w.writeframes(r.readframes(r.getnframes()) + b"\0\0" * (r.getframerate() * 3 // 2))
    return path


def covered(got: str, expected: str) -> float:
    """The share of the expected words that were written, in order. The voices repeat."""
    words = normal(expected).split()
    match = SequenceMatcher(None, normal(got).split(), words, autojunk=False)
    return sum(block.size for block in match.get_matching_blocks()) / len(words)


def test_real_google_words_from_two_browsers_reach_the_officer(cfg_live: Settings, db: Database,
                                                               tmp_path: Path) -> None:
    """English on the inmate's side, Hindi on the other: SYNTHETIC speech, REAL Google."""
    env = real_settings()  # skips unless asked for
    said = {"inmate": speech("en")[1], "outside": speech("hi")[1]}
    cfg = cfg_live.model_copy(update={
        "gemini_api_key": env.gemini_api_key, "gemini_live_enabled": True,
        "gemini_live_model": env.gemini_live_model, "live_chunk_ms": env.live_chunk_ms})
    person(db)

    async def call(repo: WorkerLive) -> None:
        async with stage(cfg, repo, tmp_path, GeminiLiveTranscriber(cfg, repo),
                         (repeating("en", tmp_path / "en.wav"),
                          repeating("hi", tmp_path / "hi.wav"))) as s:
            await s.start(private=False)
            await s.join_both()
            shares: dict[str, float] = {}
            try:
                async with asyncio.timeout(75):
                    while min(shares.values(), default=0) < 0.8:
                        await asyncio.sleep(1)
                        lines = (await s.desk.seen("#lines")).splitlines()
                        shares = {side: covered(" ".join(
                            text for line in lines
                            if (text := line.partition(f"{name}: ")[2])), said[side])
                            for side, name in (("inmate", "Inmate"), ("outside", "Outside party"))}
            except TimeoutError:
                raise AssertionError(f"words shown to the officer: {shares} {lines}") from None
            await s.desk.click("[data-do=end]")
            await s.desk.until("#desk-end", "The recording is stored.", 40)
            assert s.problems() == []

    work(cfg, call)
    # The words are stored on the side that spoke them.
    for side, own, other in (("inmate", "inmate", "outside"), ("outside", "outside", "inmate")):
        text = " ".join(r[0] for r in query(db.owner, "SELECT text FROM transcript_segments "
                                            "WHERE channel = :s ORDER BY start_time_ms", s=side))
        assert covered(text, said[own]) >= 0.8 and covered(text, said[other]) < 0.3, (side, text)
