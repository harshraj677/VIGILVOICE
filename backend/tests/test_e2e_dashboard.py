"""What an officer sees, from the finding to the screen: real PostgreSQL, the real API, the
built dashboard and a real Chrome. The model is FAKE and every conversation is invented.

Needs Node, Chrome and a built dashboard. VIGILVOICE_DASHBOARD names another folder than
../dashboard, so that a dashboard in use is not built over. E2E_SHOTS keeps pictures.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from browser import Browser, Tab, installed
from conftest import ROOT, Database, query
from test_browser_call import beeps
from test_call_page import PASSWORD, give_passwords
from test_detection_flow import Scripted, add_line, call_with, run
from test_m08_https import free_port

from vigilvoice import file_names
from vigilvoice.config import Settings
from vigilvoice.detection import CATEGORIES, Window
from vigilvoice.storage import LocalAudioStore

DASHBOARD = Path(os.environ.get("VIGILVOICE_DASHBOARD", ROOT.parent / "dashboard"))
MAIN = "main#content"

KN = "ಸಾಕ್ಷಿ ಹೇಳಿದರೆ ನಿನ್ನ ಕೈ ಮುರಿಯುತ್ತೇನೆ"
HI = "सुरेश को कल रात मार देंगे"
EN = "I will break Ravi's legs"
SPOKEN = {EN: ("threat", "Ravi", "en", None, "Names Ravi and a way to hurt him."),
          HI: ("planned_violence", "सुरेश", "hi", "We will kill Suresh tomorrow night",
               "Names Suresh and a time."),
          KN: ("coercion", None, "kn", "If you testify I will break your arm",
               "Warns a witness not to speak.")}


def judge(window: Window) -> str:
    """The FAKE model: knows the three sentences above."""
    return json.dumps({"findings": [
        {"category": category, "specificity": "high", "immediacy": "days", "certainty": "high",
         "target": target or "", "explanation": why,
         "alternatives": [{"segment_id": f"s{x.segment_id}", "quote": words,
                           "reading": "Could be anger only."}],
         "explicitness": "explicit", "uncertainty": "",
         "evidence": [{"segment_id": f"s{x.segment_id}", "quote": words,
                       **({"translation": english, "translation_unsure": False}
                          if english else {})}]}
        for x in window.lines for words, (category, target, _, english, why) in SPOKEN.items()
        if words in x.text]}, ensure_ascii=False)


@pytest.fixture
def site(cfg: Settings, db: Database) -> Iterator[str]:
    if not (DASHBOARD / "out" / "index.html").exists() or not installed() \
            or not shutil.which("node"):
        pytest.skip("needs Chrome, Node and a built dashboard")
    give_passwords(db)
    api, port = free_port(), free_port()
    url = f"http://localhost:{port}"
    env = {**os.environ, "DATABASE_URL": db.api, "WORKER_DATABASE_URL": db.worker,
           "APP_ENV": "development", "DEV_AUTH": "false", "DASHBOARD_ORIGIN": url,
           "AUDIO_STORAGE_PATH": str(cfg.audio_storage_path), "STATE_PATH": str(cfg.state_path)}
    quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    running = [subprocess.Popen([sys.executable, "-m", "vigilvoice.serve", "--port", str(api)],
                                cwd=ROOT, env=env, **quiet),  # type: ignore[call-overload]
               subprocess.Popen(["node", "scripts/serve.mjs"], cwd=DASHBOARD, **quiet,  # type: ignore[call-overload]
                                env={**os.environ, "PORT": str(port),
                                     "VIGILVOICE_API": f"http://127.0.0.1:{api}"})]
    try:
        end = time.monotonic() + 30
        while True:
            try:
                if httpx.get(f"{url}/v1/ready").status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            assert time.monotonic() < end, "the service did not start"
            time.sleep(0.1)
        yield url
    finally:
        for process in running:
            process.terminate()
            process.wait(15)


async def picture(tab: Tab, name: str) -> None:
    if folder := os.environ.get("E2E_SHOTS"):
        shot = await tab.command("Page.captureScreenshot", format="png")
        (Path(folder) / f"{name}.png").write_bytes(base64.b64decode(shot["data"]))


def visit(site: str, folder: Path, work: Callable[[Tab], Awaitable[None]],
          staff: str = "MON-A") -> None:
    async def go() -> None:
        async with Browser(installed()[0], folder / "profile",
                           beeps(folder / "one.wav", 500)) as browser:
            tab = await browser.tab()
            await tab.command("Emulation.setDeviceMetricsOverride", width=1440, height=1000,
                              deviceScaleFactor=1, mobile=False)
            await tab.open(f"{site}/login")
            await tab.until("form h2", "Officer sign-in")
            await tab.type("#staff", staff)
            await tab.type("input[type=password]", PASSWORD)
            await tab.click("button[type=submit]")
            await tab.until(f"{MAIN} h1", "")
            await work(tab)
            assert not [p for p in tab.problems if "Content Security Policy" in p
                        or "exception" in p.lower()], tab.problems

    asyncio.run(go())


def test_home_and_live_pages_show_the_words_the_time_and_the_reason(
        cfg: Settings, db: Database, site: str, tmp_path: Path) -> None:
    call, _ = call_with(db, [("inmate", f"{EN}. {HI}.", "en"), ("outside", "Stop.", "en"),
                             ("inmate", f"{KN}.", "kn")], source="live", status="processing")
    query(db.owner, "INSERT INTO inmates(id,prison_id,prisoner_no,name) VALUES "
          "(:c,'prison-a','1','t')", c=call)
    query(db.owner, "INSERT INTO live_sessions(call_id,prison_id,inmate_id,created_by,"
          "expires_at,status,capture_started_at,transcription) SELECT :c,'prison-a',:c,id,"
          "now() + interval '9 minutes','active',now(),'ok' FROM officers WHERE staff_no='MON-A'",
          c=call)
    run(cfg, Scripted(judge))

    async def look(tab: Tab) -> None:
        home = await tab.until(MAIN, EN)
        await picture(tab, "home")
        for words, (_, _, _, english, why) in SPOKEN.items():
            assert words in home and why in home and (english or "") in home
        assert "0:00 to 0:03" in home and "0:08 to 0:11" in home
        await tab.open(f"{site}/live?id={call}")
        await tab.until("[role=log]", EN)
        await tab.until("[role=log] mark", "")
        marked = await tab.js(
            "[...document.querySelectorAll('[role=log] mark')].map(m => m.firstChild.textContent)")
        await picture(tab, "live")
        assert sorted(marked) == sorted(SPOKEN)  # exactly these words, in each script
        page = await tab.seen(MAIN)
        assert all(why in page for *_, why in SPOKEN.values())

    visit(site, tmp_path, look)


def test_a_new_threat_reaches_the_open_screen_with_its_words(
        cfg: Settings, db: Database, site: str, tmp_path: Path) -> None:
    _, run_id = call_with(db, [("outside", "Hello.", "en")], source="live", status="processing")

    async def look(tab: Tab) -> None:
        await tab.until("[role=status]", "Live updates on")
        await asyncio.to_thread(add_line, db, run_id, "prison-a", 1, "inmate", f"{HI}.", "hi")
        await asyncio.to_thread(run, cfg, Scripted(judge), detection_debounce_s=0)
        began = time.monotonic()
        banner = "div:has(> main#content)"
        shown = await tab.until(banner, "Why: Names Suresh and a time.")
        assert time.monotonic() - began < 5
        assert HI in shown and "We will kill Suresh tomorrow night" in shown
        await picture(tab, "banner")

    visit(site, tmp_path, look)


# The seven kinds of concern, in three languages and mixed

SEVEN: dict[str, tuple[str, str, str, str | None]] = {
    "threat": ("I will find Ravi and break both his legs", "en", "Tell him. {}.", None),
    "abuse": ("तू निकम्मा और नालायक है", "hi", "सुन, {}।", "You are useless and worthless"),
    "coercion": ("statement ಕೊಟ್ರೆ ಸರಿ ಇರಲ್ಲ", "kn", "ಅವನಿಗೆ ಹೇಳು, {}.",
                 "It will not go well if he gives a statement"),
    "planned_violence": ("कल रात उसको मार देंगे", "hi", "सुनो, {}।", "We will kill him tomorrow night"),
    "escape": ("ಗೋಡೆ ಹಾರಿ ಓಡಿ ಹೋಗ್ತೀನಿ", "kn", "ನಾಳೆ {}.", "I will jump the wall and run away"),
    "prohibited_activity": ("rice ke andar phone bhej dena", "hi", "Suno, {} parcel mein.",
                            "Send the phone inside the rice"),
    "distress": ("I do not want to live any more", "en", "Listen, {}.", None)}


def judge_seven(window: Window) -> str:
    """The FAKE model: one finding of each category."""
    return json.dumps({"findings": [
        {"category": category, "specificity": "some", "immediacy": "none", "certainty": "high",
         "explanation": f"Reason for {category}.",
         "alternatives": [{"segment_id": f"s{x.segment_id}", "quote": quote,
                           "reading": "It may be a figure of speech."}],
         "explicitness": "explicit",
         "evidence": [{"segment_id": f"s{x.segment_id}", "quote": quote,
                       "translation": english or ""}]}
        for x in window.lines for category, (quote, _, _, english) in SEVEN.items()
        if quote in x.text], "summary": "An invented call with seven concerns."},
        ensure_ascii=False)


def test_all_seven_categories_are_shown_with_their_exact_words(
        cfg: Settings, db: Database, site: str, tmp_path: Path) -> None:
    assert set(SEVEN) == set(CATEGORIES)
    call, _ = call_with(db, [("inmate", line.format(quote), lang)
                             for quote, lang, line, _ in SEVEN.values()])
    run(cfg, Scripted(judge_seven))
    assert query(db.owner, "SELECT count(DISTINCT category), count(*) FROM alerts") == [(7, 7)]

    async def look(tab: Tab) -> None:
        await tab.open(f"{site}/transcripts?id={call}")
        await tab.until("#findings", "7 findings")
        await tab.until("[data-line]", "")
        marked = await tab.js("""[...document.querySelectorAll('[data-line]')].map(l =>
            [...l.querySelectorAll('[role=button], mark')].map(m => m.firstChild.textContent))""")
        assert marked == [[quote] for quote, *_ in SEVEN.values()]  # nothing more, nothing less
        page = await tab.seen(MAIN)
        for category, (quote, _, _, english) in SEVEN.items():
            assert f"Reason for {category}." in page and quote in page and (english or "") in page
        await picture(tab, "seven")

    visit(site, tmp_path, look)


# Hearing the words, finding a call, deciding, and a refused key

def with_audio(cfg: Settings, db: Database, call: str, wav: Path) -> None:
    data = wav.read_bytes()
    path = cfg.audio_storage_path / "originals" / call
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    query(db.owner, "ALTER TABLE calls DISABLE TRIGGER USER")
    query(db.owner, "UPDATE calls SET audio_key='originals/' || id, audio_sha256=:h WHERE id=:c",
          h=hashlib.sha256(data).hexdigest(), c=call)
    query(db.owner, "ALTER TABLE calls ENABLE TRIGGER USER")


def test_play_evidence_plays_the_quoted_words_and_stops(
        cfg: Settings, db: Database, site: str, tmp_path: Path) -> None:
    call, _ = call_with(db, [("inmate", f"सुनो भाई {HI} समझे क्या.", "hi")])
    # Nine words of 300 ms: the quote is the 3rd to the 8th, from 0.6 to 2.4 s.
    spoken = f"सुनो भाई {HI} समझे क्या.".split()
    first, last = 2, 2 + len(HI.split()) - 1
    query(db.owner, "ALTER TABLE transcript_segments DISABLE TRIGGER USER")
    query(db.owner, "UPDATE transcript_segments SET words=CAST(:w AS jsonb)", w=json.dumps([
        {"text": w, "startMs": i * 300, "endMs": i * 300 + 300} for i, w in enumerate(spoken)]))
    query(db.owner, "ALTER TABLE transcript_segments ENABLE TRIGGER USER")
    with_audio(cfg, db, call, beeps(tmp_path / "call.wav", 440))  # six seconds
    run(cfg, Scripted(judge))
    stop = (last + 1) * 0.3 + 0.6

    async def look(tab: Tab) -> None:
        await tab.open(f"{site}/transcripts?id={call}")
        await tab.until("article", "Play evidence")
        assert HI in await tab.seen("article") and first * 300 == 600
        await tab.js("""(() => { const a = document.querySelector('audio'); window.heard = [];
            a.addEventListener('timeupdate', () => heard.push(a.currentTime));
            a.addEventListener('pause', () => window.ended = a.currentTime); })()""")
        await press(tab, "Play evidence")
        for _ in range(100):
            if (end := await tab.js("window.ended ?? null")) is not None:
                break
            await asyncio.sleep(0.1)
        assert end is not None and stop - 0.05 <= end <= stop + 0.6, (end, stop)
        assert await tab.js("Math.min(...heard)") < first * 0.3 + 0.1  # from before the words
        await wave_follows(tab, first, last)
        # Choosing the words in the transcript plays them too.
        await tab.js("window.ended = undefined")
        await tab.click("[data-line] [role=button]")
        await asyncio.sleep(0.5)
        assert await tab.js("!document.querySelector('audio').paused") is True

    visit(site, tmp_path, look)


async def wave_follows(tab: Tab, first: int, last: int) -> None:
    """The waveform is the recording's own sound. It moves while it plays, and has the colour of
    the severity where the quote is: words `first` to `last`, of 300 ms each, in six seconds."""
    for _ in range(100):
        if await tab.js("document.querySelector('[data-waveform]').dataset.waveform") == "ready":
            break
        await asyncio.sleep(0.1)
    else:
        raise AssertionError("no waveform")
    # Every bar crosses the middle row. Where, in seconds, has it exactly the colour of a severity?
    marked = await tab.js("""(() => { const c = document.querySelector('[data-wave]');
        const css = getComputedStyle(c), row = c.getContext('2d')
            .getImageData(0, Math.floor(c.height / 2), c.width, 1).data;
        const edge = 8 * devicePixelRatio, found = {};
        for (const s of ['critical', 'high', 'medium', 'low']) {
            const [r, g, b] = css.getPropertyValue(`--risk-${s}`).trim().match(/\\w\\w/g)
                .map(x => parseInt(x, 16));
            for (let x = 0; x < c.width; x++)
                if (row[4 * x] === r && row[4 * x + 1] === g && row[4 * x + 2] === b)
                    (found[s] ??= []).push((x - edge) * 6 / (c.width - 2 * edge));
        }
        return Object.entries(found); })()""")
    assert len(marked) == 1  # one finding
    severity, coloured = marked[0]
    assert abs(coloured[0] - first * 0.3) < 0.1 and abs(coloured[-1] - (last + 1) * 0.3) < 0.1
    seen = await tab.js("""(async () => {
        const a = document.querySelector('audio'), c = document.querySelector('[data-wave]');
        const seen = [], pictures = new Set(); a.pause(); a.currentTime = 0; await a.play();
        while (a.currentTime < 3.2 && !a.ended) {
            await new Promise(done => setTimeout(done, 60));
            seen.push([a.currentTime, c.dataset.wave, document.querySelector('[data-now]').innerText]);
            pictures.add(c.toDataURL());
        }
        a.pause(); return {seen, pictures: pictures.size} })()""")
    for at, colour, words in seen["seen"]:
        if first * 0.3 + 0.3 < at < (last + 1) * 0.3:  # it may follow a moment later
            assert colour == severity and HI in words, (at, colour, words)
        elif at < first * 0.3 or at > (last + 1) * 0.3 + 0.3:
            assert colour == "calm" and words == "", (at, colour, words)
    assert {c for _, c, _ in seen["seen"]} == {"calm", severity}
    assert seen["pictures"] > len(seen["seen"]) * 0.8  # nearly every look found another picture
    box = await tab.js("(r => [r.x + 8 + (r.width - 16) * 0.75, r.y + r.height / 2])"
                       "(document.querySelector('[data-wave]').getBoundingClientRect())")
    for kind in ("mousePressed", "mouseReleased"):
        await tab.command("Input.dispatchMouseEvent", type=kind, x=box[0], y=box[1], button="left",
                          clickCount=1)
    after = await tab.js("document.querySelector('audio').currentTime")
    assert 4.3 < after < 4.7, after  # three quarters of six seconds


async def press(tab: Tab, label: str) -> None:
    """A mouse press on the button with this label, once it can be used."""
    found = f"""[...document.querySelectorAll('button')].find(b =>
        b.innerText.trim() === {json.dumps(label)} && !b.disabled && b.checkVisibility())"""
    for _ in range(100):
        if await tab.js(f"Boolean({found})"):
            break
        await asyncio.sleep(0.1)
    else:
        raise AssertionError(f"no button {label!r}: {await tab.js('document.body.innerText')}")
    await tab.js(f"""(() => {{ document.querySelectorAll('[data-press]').forEach(b =>
        b.removeAttribute('data-press')); {found}.setAttribute('data-press', ''); }})()""")
    await tab.click("[data-press]")


def test_an_officer_decides_and_a_second_analysis_keeps_the_decision(
        cfg: Settings, db: Database, site: str, tmp_path: Path) -> None:
    call, _ = call_with(db, [("inmate", f"{EN}. {HI}.", "en")])
    only_en = Scripted(lambda w: json.dumps({"findings": [
        f for f in json.loads(judge(w))["findings"] if f["category"] == "threat"]}))
    run(cfg, only_en)
    [(alert,)] = query(db.owner, "SELECT id::text FROM alerts")

    async def look(tab: Tab) -> None:
        await tab.open(f"{site}/alerts?id={alert}")
        await press(tab, "Acknowledge and take it")
        await press(tab, "Start review")
        await press(tab, "Open evidence")
        await press(tab, "Mark as false alarm")
        await tab.until("[role=dialog]", "Mark as a false alarm")
        await tab.type("[role=dialog] textarea", "A line from a film they talk about.")
        await press(tab, "Mark false alarm")
        await tab.until(MAIN, "Officer decision")
        await tab.open(f"{site}/transcripts?id={call}")
        await press(tab, "Analyse again")
        await tab.until(MAIN, "The analysis is running")
        await asyncio.to_thread(run, cfg, Scripted(judge))
        await tab.open(f"{site}/transcripts?id={call}")
        await tab.until(MAIN, "2 findings")  # the count comes before the findings themselves
        page = await tab.until(MAIN, "An officer called this a false alarm: A line from a film")
        assert HI in page  # the new threat of the same line is there

    visit(site, tmp_path, look)
    assert query(db.owner, "SELECT category, status, closure_reason FROM alerts ORDER BY 1") == [
        ("planned_violence", "open", None),
        ("threat", "dismissed", "A line from a film they talk about.")]


def test_a_name_and_a_file_are_found_and_a_refused_key_is_named(
        cfg: Settings, db: Database, site: str, tmp_path: Path) -> None:
    call, _ = call_with(db, [("inmate", "रवि को बोलो।", "hi"), ("outside", "Yes.", "en")])
    file_names.save(LocalAudioStore(cfg.audio_storage_path), UUID(call), "ರವಿ ಕರೆ 7.wav")
    beats = cfg.state_path / "workers"
    beats.mkdir(parents=True)

    def beat() -> None:
        (beats / "detection-1.json").write_text(json.dumps(
            {"at": datetime.now(UTC).isoformat(), "stopped": False, "fault": "auth:401"}))

    async def look(tab: Tab) -> None:
        beat()
        await tab.open(f"{site}/transcripts")
        await tab.until("div:has(> main#content)", "AI analysis is not working. Google refused the "
                                                   "API key (401)")
        await tab.type("form input[type=search]", "Ravi")
        await press(tab, "Search")
        assert "Sounds like your words" in await tab.until(MAIN, "रवि को बोलो")
        assert await tab.js("document.querySelector('main form ~ ul mark').textContent") == "रवि"
        await tab.open(f"{site}/recordings")
        await tab.until(MAIN, "ರವಿ ಕರೆ 7.wav")
        await tab.type("input[placeholder^='e.g. 3f2a9c']", "nobody")
        await tab.until(MAIN, "No call matches")
        await tab.js("document.querySelector(\"input[placeholder^='e.g. 3f2a9c']\").select()")
        await tab.type("input[placeholder^='e.g. 3f2a9c']", "Ravi")
        await tab.until(MAIN, "ರವಿ ಕರೆ 7.wav")

    visit(site, tmp_path, look)


def test_the_menu_opens_and_closes(site: str, tmp_path: Path) -> None:
    async def look(tab: Tab) -> None:
        async def menu(shown: bool) -> None:
            """The links are there to click or are not, and the page takes the room."""
            async with asyncio.timeout(5):
                while await tab.js("(e => [e.checkVisibility({visibilityProperty: true}), Math.round("
                                   "document.querySelector('main').parentElement"
                                   ".getBoundingClientRect().left)])"
                                   "(document.querySelector('#menu nav a'))"
                                   ) != [shown, 232 if shown else 0]:
                    await asyncio.sleep(0.1)

        button = "header button[aria-controls=menu]"
        await tab.open(f"{site}/")
        await tab.until(MAIN, "Command centre")
        await menu(False)
        await tab.js(f"document.querySelector('{button}').click()")
        await menu(True)
        await tab.js("document.querySelector('#menu a[href^=\"/incidents\"]').click()")
        await tab.until(f"{MAIN} h1", "Incidents")
        await menu(True)  # it stays until the officer closes it
        await tab.open(f"{site}/alerts")
        await tab.until(f"{MAIN} h1", "AI alerts")
        await menu(True)
        await tab.js(f"document.querySelector('{button}').click()")
        await menu(False)
        await tab.open(f"{site}/")
        await tab.until(MAIN, "Command centre")
        await menu(False)

    visit(site, tmp_path, look)
