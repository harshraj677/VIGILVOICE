"""Every page of the dashboard in Kannada and in Hindi: real PostgreSQL, the real API, the built
dashboard and a real Chrome (see test_e2e_dashboard.py). The model is FAKE, the calls are invented.

It finds English that was left behind, text that does not fit and letters without a font. It
cannot tell whether a translation is good: only a person who speaks the language can.
"""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import pytest
from browser import Browser, Tab, installed
from conftest import Database, query
from test_browser_call import beeps
from test_call_page import PASSWORD
from test_detection_flow import Scripted, call_with, run
from test_e2e_dashboard import MAIN, picture, press, site  # noqa: F401 (site: a fixture)
from test_e2e_kannada import SPOKEN, conversation, everywhere, fits, size

from vigilvoice.config import Settings

LETTERS = {"kn": "\u0c80-\u0cff", "hi": "\u0900-\u097f"}
SAID = {"kn": {"sign in": "ಅಧಿಕಾರಿಗಳ ಸೈನ್-ಇನ್", "home": "ನಿಯಂತ್ರಣ ಕೇಂದ್ರ", "wrong": "ಪಾಸ್‌ವರ್ಡ್ ತಪ್ಪಾಗಿದೆ"},
        "hi": {"sign in": "अधिकारी साइन-इन", "home": "नियंत्रण केंद्र", "wrong": "पासवर्ड गलत है"}}
# Everything a person can see or a screen reader says, but not what is marked as English, the
# words of a call, codes, or the names of the languages.
LEFT = """(() => {
    const skip = e => e.closest('[lang=en]:not(html), code, .font-mono, [data-language], [data-data]')
        || (e.closest('[lang]') && e.closest('[lang]') !== document.documentElement
            && e.closest('[lang]').lang !== document.documentElement.lang);
    const found = new Set(), english = /[A-Za-z]{2,}/;
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; n = walk.nextNode();) {
        const e = n.parentElement;
        if (['SCRIPT', 'STYLE', 'NOSCRIPT'].includes(e.tagName) || skip(e) || !english.test(n.data)) continue;
        found.add(n.data.trim());
    }
    for (const e of document.querySelectorAll('body *'))
        for (const a of ['aria-label', 'title', 'placeholder', 'alt', 'aria-valuetext', 'aria-description'])
            if (e.getAttribute(a) && english.test(e.getAttribute(a)) && !skip(e)) found.add(e.getAttribute(a));
    if (english.test(document.title)) found.add(document.title);
    return [...found] })()"""
# Names, codes and formats. They are the same in every language.
SAME = re.compile(r"""VIGILVOICE|\bAI\b|\bIST\b|\bCSV\b|\bPDF\b|\bAPI\b|\bSIP\b|\bHTTPS?\b|LiveKit|WebSocket|\bWAV\b
    |\bMP3\b|\bM4A\b|\bOGG\b|\bMB\b|\bms\b|\bRavi\b|\bEnter\b|Google|GEMINI_\w+|LIVE_RECORDING_ENABLED|DASHBOARD_ORIGIN|ffmpeg
    |\b(?:MON|SUP|AUD|ADM)-\w+|Officer\ [A-Z]\w*|prison-[ab]|Synthetic\ \w+|ORDER-\d+|gemini-[\w.-]+|\bGemini\b|\bSarvam\b|\b[0-9a-f]{8}\b
    |sample\.wav|\(fake\)|fake-\w+|\bUTC\b""", re.VERBOSE)


QUOTED = re.compile("|".join(re.escape(x) for q, (_, e) in SPOKEN.items() for x in (q, e) if x))


async def left(tab: Tab) -> list[str]:
    """What the caller said, and its translation into English, is evidence and stays."""
    return [x for x in await tab.js(LEFT)
            if re.search("[A-Za-z]{2,}", SAME.sub(" ", QUOTED.sub(" ", x)))]


async def settled(tab: Tab) -> None:
    """Nothing is loading any more."""
    for _ in range(100):
        if not await tab.js("!!document.querySelector('[data-slot=skeleton], main [role=status] .animate-pulse,"
                            " .animate-pulse.rounded-md')"):
            break
        await asyncio.sleep(0.1)
    await asyncio.sleep(0.4)


def seed(cfg: Settings, db: Database) -> dict[str, str]:
    """A recording with findings, a live call, an incident, a prisoner and a contact."""
    call = conversation(cfg, db)
    live, _ = call_with(db, [("inmate", "नमस्ते।", "hi")], source="live", status="processing")
    query(db.owner, "INSERT INTO inmates(id,prison_id,prisoner_no,name) VALUES "
          "(:c,'prison-a','P-1','Synthetic One')", c=live)
    query(db.owner, "INSERT INTO approved_contacts(inmate_id,phone_e164,relation,privileged,"
          "verified_by,verified_at) SELECT :c,'+919800000001','brother',false,id,now() "
          "FROM officers WHERE staff_no='SUP-A'", c=live)
    query(db.owner, "INSERT INTO live_sessions(call_id,prison_id,inmate_id,created_by,"
          "expires_at,status,capture_started_at,transcription) SELECT :c,'prison-a',:c,id,"
          "now() + interval '9 minutes','active',now(),'ok' FROM officers WHERE staff_no='MON-A'",
          c=live)
    [(alert,)] = query(db.owner, "SELECT id::text FROM alerts WHERE category='threat'")
    return {"call": call, "live": live, "alert": alert}


async def sign_in(tab: Tab, site: str, language: str, staff: str) -> None:  # noqa: F811
    await tab.open(f"{site}/login")
    await everywhere(tab, language)
    await tab.until("form h2", SAID[language]["sign in"])
    await tab.type("#staff", staff)
    await tab.type("input[type=password]", PASSWORD)
    await tab.click("button[type=submit]")
    await tab.until(f"{MAIN} h1", SAID[language]["home"])


@pytest.mark.parametrize("language", ["kn", "hi"])
def test_every_page_is_in_the_chosen_language(
        cfg: Settings, db: Database, site: str, tmp_path: Path, language: str) -> None:  # noqa: F811
    ids = seed(cfg, db)
    english: dict[str, list[str]] = {}

    async def check(tab: Tab, name: str) -> None:
        await settled(tab)
        if found := await left(tab):
            english[name] = found
        assert PHRASES(language)["The service answered in English:"] not in await tab.seen("body"), name
        assert await tab.js("document.documentElement.lang") == language
        title = await tab.js("document.title")
        assert title == "VIGILVOICE" or re.search(f"[{LETTERS[language]}]", title), name
        await picture(tab, f"{language}-{name}")
        for width in (1440, 820, 390):
            await size(tab, width)
            await asyncio.sleep(0.1)
            await fits(tab)
            if width == 390:
                await picture(tab, f"{language}-{name}-phone")
        await size(tab, 1440)

    async def go() -> None:
        async with Browser(installed()[0], tmp_path / "profile", beeps(tmp_path / "one.wav", 500)) as browser:
            tab = await browser.tab()
            await size(tab, 1440)
            await tab.open(f"{site}/login")
            await everywhere(tab, language)
            await tab.until("form h2", SAID[language]["sign in"])
            await check(tab, "login")
            await tab.type("#staff", "MON-A")
            await tab.type("input[type=password]", "wrong password here")
            await tab.click("button[type=submit]")
            await tab.until("form", SAID[language]["wrong"])  # what the backend answers

            for staff, pages in (("SUP-A", {
                    "home": "/", "live": "/live", "live-call": f"/live?id={ids['live']}",
                    "recordings": "/recordings", "recording": f"/recordings?id={ids['call']}",
                    "alerts": "/alerts", "alert": f"/alerts?id={ids['alert']}", "incidents": "/incidents",
                    "transcripts": "/transcripts", "transcript": f"/transcripts?id={ids['call']}",
                    "player": f"/player?id={ids['call']}", "reports": "/reports", "audit": "/audit",
                    "admin": "/admin", "not-found": "/alerts?id=00000000-0000-4000-8000-000000000000"}),
                    ("AUD-A", {"auditor-home": "/", "auditor-reports": "/reports", "auditor-audit": "/audit",
                               "auditor-refused": "/alerts"})):
                await sign_in(tab, site, language, staff)
                for name, path in pages.items():
                    await tab.open(f"{site}{path}")
                    await tab.until("main", "")
                    await check(tab, name)
                if staff == "SUP-A":
                    await dialogs(tab, check)
                await tab.js("localStorage.removeItem('vigilvoice.language')")
                await tab.open(site)
                await tab.until(f"{MAIN} h1", SAID[language]["home"])  # kept for the officer
                await tab.js("fetch('/v1/auth/logout', {method: 'POST', headers: {'X-VIGILVOICE': '1'}})")
                await asyncio.sleep(0.5)
            assert not [p for p in tab.problems if "Content Security Policy" in p
                        or "exception" in p.lower()], tab.problems

    async def dialogs(tab: Tab, check: Any) -> None:
        """An officer works through an alert, reading only this language."""
        words = PHRASES(language)
        await tab.open(f"{site}/alerts?id={ids['alert']}")
        for button in ("Acknowledge and take it", "Start review"):
            await press(tab, words[button])
        await press(tab, words["Open evidence"])
        await asyncio.sleep(1)
        await check(tab, "alert-evidence")
        for button in ("Escalate", "Add remark", "Assign", "Resolve", "Mark as false alarm", "Open an incident"):
            await press(tab, words[button])
            await tab.until("[role=dialog]", words["Cancel"])
            await check(tab, f"dialog-{button.lower().replace(' ', '-')}")
            await tab.command("Input.dispatchKeyEvent", type="keyDown", key="Escape", windowsVirtualKeyCode=27)
            await tab.command("Input.dispatchKeyEvent", type="keyUp", key="Escape", windowsVirtualKeyCode=27)
            await asyncio.sleep(0.4)
        await tab.open(f"{site}/live")
        await press(tab, words["Start a call"])
        await check(tab, "dialog-call")

    asyncio.run(go())
    (tmp_path / "left.json").write_text(json.dumps(english, ensure_ascii=False, indent=1), "utf-8")
    assert english == {}, json.dumps(english, ensure_ascii=False, indent=1)
    run(cfg, Scripted(lambda _: '{"findings": []}'))


def PHRASES(language: str) -> dict[str, str]:  # noqa: N802
    """The table of the dashboard: English to this language."""
    source = (Path(__file__).parents[2] / "dashboard/src/lib/phrases.ts").read_text("utf-8")
    found = re.findall(r'^  ("(?:[^"\\]|\\.)*"): \[("(?:[^"\\]|\\.)*"), ("(?:[^"\\]|\\.)*")\],$', source, re.M)
    assert len(found) > 900
    return {json.loads(e): json.loads(k if language == "kn" else h) for e, k, h in found}
