"""What an officer sees, from the finding to the screen: real PostgreSQL, the real API, the
built dashboard and a real Chrome. The model is FAKE and every conversation is invented.

Needs Node, Chrome and a built dashboard. VIGILVOICE_DASHBOARD names another folder than
../dashboard, so that a dashboard in use is not built over. E2E_SHOTS keeps pictures.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path

import httpx
import pytest
from browser import Browser, Tab, installed
from conftest import ROOT, Database, query
from test_browser_call import beeps
from test_call_page import PASSWORD, give_passwords
from test_detection_flow import Scripted, add_line, call_with, run
from test_m08_https import free_port

from vigilvoice.config import Settings
from vigilvoice.detection import Window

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
         "target": target or "", "explanation": why, "innocent_reading": "Could be anger only.",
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
