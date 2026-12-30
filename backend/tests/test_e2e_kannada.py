"""An officer reads a report in Kannada: real PostgreSQL, the real API, the built dashboard and
a real Chrome (see test_e2e_dashboard.py). The models are FAKE and the conversation is invented.
The Kannada here was written for the test and NOT checked by a person who speaks Kannada.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import re
from pathlib import Path
from typing import Any

from browser import Tab
from conftest import Database, query
from test_detection_flow import Scripted, call_with, run
from test_e2e_dashboard import MAIN, picture, press, site, visit  # noqa: F401 (site: a fixture)
from test_translation import Speaks, due_now, speak
from vigilvoice.config import Settings
from vigilvoice.detection import ProviderFailure, Window

KN = "ಸಾಕ್ಷಿ ಹೇಳಿದರೆ ನಿನ್ನ ಕೈ ಮುರಿಯುತ್ತೇನೆ"
EN = "do not let him reach the court on Monday"
HI = "कल रात उसको मार देंगे"
SUMMARY = ("Two speakers talk about a court date. One of them warns the other about giving evidence. "
           "The other does not agree to anything, and the call ends early.")
DOUBT = "It may be anger only. Nobody says how or where."
WHY = {"coercion": "A witness may be put under pressure: harm is named as the result of giving evidence.",
       "planned_violence": "The words suggest a plan to harm a person tomorrow night.",
       "threat": "The speaker asks that someone does not reach the court. It is unclear how."}
MEANS = {
    SUMMARY: "ಇಬ್ಬರು ನ್ಯಾಯಾಲಯದ ದಿನಾಂಕದ ಬಗ್ಗೆ ಮಾತನಾಡುತ್ತಾರೆ. ಸಾಕ್ಷ್ಯ ನೀಡುವ ವಿಷಯದಲ್ಲಿ ಒಬ್ಬರು ಇನ್ನೊಬ್ಬರಿಗೆ ಎಚ್ಚರಿಕೆ "
             "ನೀಡುತ್ತಾರೆ. ಇನ್ನೊಬ್ಬರು ಯಾವುದಕ್ಕೂ ಒಪ್ಪುವುದಿಲ್ಲ, ಮತ್ತು ಕರೆ ಬೇಗನೆ ಮುಗಿಯುತ್ತದೆ.",
    DOUBT: "ಇದು ಕೇವಲ ಕೋಪ ಆಗಿರಬಹುದು. ಹೇಗೆ ಅಥವಾ ಎಲ್ಲಿ ಎಂದು ಯಾರೂ ಹೇಳುವುದಿಲ್ಲ.",
    WHY["coercion"]: "ಸಾಕ್ಷಿಯ ಮೇಲೆ ಒತ್ತಡ ಹೇರುತ್ತಿರಬಹುದು: ಸಾಕ್ಷ್ಯ ನೀಡಿದರೆ ಹಾನಿಯಾಗುತ್ತದೆ ಎಂದು ಹೇಳಲಾಗಿದೆ.",
    WHY["planned_violence"]: "ನಾಳೆ ರಾತ್ರಿ ಒಬ್ಬ ವ್ಯಕ್ತಿಗೆ ಹಾನಿ ಮಾಡುವ ಯೋಜನೆಯನ್ನು ಈ ಪದಗಳು ಸೂಚಿಸುತ್ತವೆ.",
    WHY["threat"]: "ಯಾರೋ ಒಬ್ಬರು ನ್ಯಾಯಾಲಯ ತಲುಪದಂತೆ ಮಾಡಲು ಮಾತನಾಡಿದವರು ಕೇಳುತ್ತಾರೆ. ಹೇಗೆ ಎಂಬುದು ಅಸ್ಪಷ್ಟವಾಗಿದೆ.",
    EN: "ಸೋಮವಾರ ಅವನು ನ್ಯಾಯಾಲಯ ತಲುಪಲು ಬಿಡಬೇಡ", HI: "ನಾಳೆ ರಾತ್ರಿ ಅವನನ್ನು ಕೊಂದುಬಿಡುತ್ತೇವೆ"}
SPOKEN = {KN: ("coercion", "If you testify I will break your arm"), EN: ("threat", ""),
          HI: ("planned_violence", "We will kill him tomorrow night")}


def judge(window: Window) -> str:
    return json.dumps({"summary": SUMMARY, "findings": [
        {"category": kind, "specificity": "high", "immediacy": "days", "certainty": "medium",
         "explicitness": "explicit", "explanation": WHY[kind],
         "alternatives": [{"segment_id": f"s{x.segment_id}", "quote": quote,
                           "reading": DOUBT}],
         "evidence": [{"segment_id": f"s{x.segment_id}", "quote": quote, "translation": english}]}
        for x in window.lines for quote, (kind, english) in SPOKEN.items() if quote in x.text]},
        ensure_ascii=False)


def conversation(cfg: Settings, db: Database) -> str:
    """Said in Kannada, English and Hindi. The first line has a time for each word."""
    call, _ = call_with(db, [("inmate", f"ಕೇಳು, {KN}.", "kn"), ("outside", "ನಾನು ಒಪ್ಪುವುದಿಲ್ಲ.", "kn"),
                             ("inmate", f"Listen, {EN}.", "en"), ("outside", "No.", "en"),
                             ("inmate", f"सुनो, {HI}।", "hi")])
    said = f"ಕೇಳು, {KN}.".split()
    query(db.owner, "ALTER TABLE transcript_segments DISABLE TRIGGER USER")
    query(db.owner, "UPDATE transcript_segments SET words=CAST(:w AS jsonb) WHERE segment_index=0",
          w=json.dumps([{"text": w, "startMs": i * 400, "endMs": i * 400 + 400}
                        for i, w in enumerate(said)]))
    query(db.owner, "ALTER TABLE transcript_segments ENABLE TRIGGER USER")
    run(cfg, Scripted(judge))
    return call


async def choose(tab: Tab, language: str) -> None:
    await tab.until("fieldset", "ಕನ್ನಡ")
    await tab.click(f"fieldset label[lang={language}]")


async def everywhere(tab: Tab, language: str) -> None:
    """Choose the language of the whole dashboard, in the top bar or on the sign-in page."""
    await tab.until("[data-language]", "ಕನ್ನಡ")
    await tab.js(f"""(() => {{ const s = document.querySelector('[data-language]');
        Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set.call(s, '{language}');
        s.dispatchEvent(new Event('change', {{ bubbles: true }})) }})()""")


EVIDENCE = """JSON.stringify({
    lines: [...document.querySelectorAll('[data-line]')].map(l => [l.dataset.line,
        l.querySelector('p[lang]').childNodes.length,
        [...l.querySelectorAll('[role=button], mark')].map(m => m.firstChild.textContent)]),
    quotes: [...document.querySelectorAll('article [role=button]:not(button), article p > mark')].map(
        m => [m.firstChild.textContent, m.closest('[lang]').lang]),
    times: [...document.querySelectorAll('article')].map(a => a.innerText.match(/\\d+:\\d\\d/g)),
    colours: [...document.querySelectorAll('article')].map(a => [getComputedStyle(a).borderLeftColor,
        getComputedStyle(a.querySelector('header span')).backgroundColor])})"""


async def report(tab: Tab) -> str:
    """The whole page, once every part of it has loaded."""
    await tab.until("[data-line]", "")
    await tab.until("article:last-of-type", "")
    return await tab.seen(MAIN)


async def fits(tab: Tab) -> None:
    """Nothing is wider than the screen, once the charts have taken their new size."""
    for _ in range(30):
        wide = await tab.js("""[...document.querySelectorAll('main *')].filter(e => e.checkVisibility()
            && !e.closest('.sr-only') && e.getBoundingClientRect().right > innerWidth + 1
            && !e.closest('.overflow-x-auto, [data-slot=table-container]'))
            .slice(0, 5).map(e => e.outerHTML.slice(0, 160))""")
        if wide == [] and await tab.js("document.documentElement.scrollWidth <= innerWidth"):
            return
        # A chart follows its box when a frame is drawn. A busy headless Chrome may draw none by itself.
        await tab.command("Page.captureScreenshot", format="jpeg", quality=1)
        await asyncio.sleep(0.1)
    raise AssertionError(f"wider than the screen: {wide}")


async def asked_for(db: Database) -> None:
    """Wait until the page's request for a translation is kept."""
    async with asyncio.timeout(10):
        while await asyncio.to_thread(
                query, db.owner, "SELECT count(*) FROM report_translations") == [(0,)]:
            await asyncio.sleep(0.1)


async def size(tab: Tab, width: int, height: int = 1000) -> None:
    await tab.command("Emulation.setDeviceMetricsOverride", width=width, height=height,
                      deviceScaleFactor=1, mobile=False)


def test_a_report_is_read_in_kannada_and_in_english_again(
        cfg: Settings, db: Database, site: str, tmp_path: Path) -> None:  # noqa: F811
    call = conversation(cfg, db)
    jobs = "SELECT count(*), sum(attempts), max(id) FROM detection_jobs"
    kept = "SELECT to_jsonb(d)::text FROM detections d ORDER BY id"
    asked, found = query(db.owner, jobs), query(db.owner, kept)
    speaks = Speaks(MEANS)

    async def look(tab: Tab) -> None:
        await tab.open(f"{site}/transcripts?id={call}")
        english = await report(tab)
        evidence = json.loads(await tab.js(EVIDENCE))
        assert [q for q, _ in evidence["quotes"]] == [KN, EN, HI]
        assert "0:00 to 0:02" in english and SUMMARY in english
        assert await tab.js("document.querySelector('fieldset input:checked').value") == "en"

        # The control is beside the summary's heading, once on the page, with a choice for each language.
        assert await tab.js("""[...document.querySelectorAll('fieldset')].map(f => [
            f.parentElement.querySelector('h3').innerText,
            [...f.querySelectorAll('label')].map(l => l.innerText)])""") == [
                ["What happened in the conversation", ["English", "ಕನ್ನಡ", "हिन्दी"]]]

        # Asked for: the original stays, and says that it is not Kannada.
        await choose(tab, "kn")
        page = await tab.until(MAIN, "ಅನುವಾದ ಸಿದ್ಧವಾಗುತ್ತಿದೆ")
        assert SUMMARY in page and "ಅನುವಾದವಾಗುತ್ತಿದೆ" in page
        assert "ಸಂಭವನೀಯ ಬಲವಂತ" in page and "ಒಟ್ಟಾರೆ ಅಪಾಯ" in page  # what needs no model
        await asyncio.to_thread(speak, cfg, speaks)

        page = await tab.until(MAIN, MEANS[SUMMARY])
        for text in MEANS.values():
            assert text in page, text
        for text in (SUMMARY, DOUBT, *WHY.values(), "Names who, where", "Listen to the passage",
                     "Possible ", "Translation unavailable", "being translated"):
            assert text not in page, text  # no English where Kannada is promised
        for quote, (_, meaning) in SPOKEN.items():
            assert quote in page and meaning in page
        for said in ("ಮೂಲ ಪದಗಳು, ಇಂಗ್ಲಿಷ್", "ಮೂಲ ಪದಗಳು, ಹಿಂದಿ", "ಕನ್ನಡದಲ್ಲಿ, ಯಂತ್ರ ಅನುವಾದ",
                     "ಇಂಗ್ಲಿಷ್‌ನಲ್ಲಿ, ಯಂತ್ರ ಅನುವಾದ", "ಈ ಪದಗಳ ಸಮಯ", "ಇಡೀ ಸಾಲಿನ ಸಮಯ"):
            assert said in page, said
        # The words of the call, where they are marked, their times and the colours are the same.
        assert json.loads(await tab.js(EVIDENCE)) == evidence
        await picture(tab, "kannada-report")
        await drawn_in_noto(tab)
        for width in (1440, 820, 390):
            await size(tab, width)
            await fits(tab)
        await tab.js("scrollTo(0, 0)")
        await picture(tab, "kannada-phone")
        await size(tab, 1440)

        # The English original beside it, when asked for.
        assert SUMMARY not in await tab.seen(MAIN)
        await tab.click("section label:has(input[type=checkbox])")
        assert MEANS[SUMMARY] in await tab.until(MAIN, SUMMARY)
        await tab.click("section label:has(input[type=checkbox])")

        # Remembered on the next visit, without another request to anyone.
        await tab.open(f"{site}/transcripts?id={call}")
        await tab.until(MAIN, MEANS[SUMMARY])
        assert await tab.js("document.querySelector('fieldset input:checked').value") == "kn"
        await choose(tab, "en")
        await tab.until(MAIN, SUMMARY)
        await report(tab)
        assert tidy(await tab.seen(MAIN)) == tidy(english)
        assert json.loads(await tab.js(EVIDENCE)) == evidence
        for language in ("kn", "en", "kn"):
            await choose(tab, language)
            await tab.until(MAIN, MEANS[SUMMARY] if language == "kn" else SUMMARY)
        # At once: the words are there before any answer could be.
        for language, words in (("en", SUMMARY), ("kn", MEANS[SUMMARY])):
            assert words in await tab.js(f"""(async () => {{
                document.querySelector('fieldset input[value={language}]').click();
                await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
                return document.querySelector('main').innerText }})()""")
        await asyncio.to_thread(due_now, db)
        await asyncio.to_thread(speak, cfg, speaks)

    visit(site, tmp_path, look)
    assert len(speaks.asked) == 1
    assert query(db.owner, jobs) == asked and query(db.owner, kept) == found
    assert query(db.owner, "SELECT count(*) FROM alerts") == [(3,)]


COURT = "Ravi tells his sister that the court date is 14 January. He may need 5000 rupees."
CRICKET = "Two friends talk about a cricket match on Sunday. Nobody is threatened."
LATER = "Ravi says that the court date is 14 January. His sister thinks it may be 15 January."
SAYS = {COURT: "ನ್ಯಾಯಾಲಯದ ದಿನಾಂಕ ಜನವರಿ 14 ಎಂದು ರವಿ ತನ್ನ ಸಹೋದರಿಗೆ ಹೇಳುತ್ತಾನೆ. ಅವನಿಗೆ 5000 ರೂಪಾಯಿ ಬೇಕಾಗಬಹುದು.",
        CRICKET: "ಇಬ್ಬರು ಸ್ನೇಹಿತರು ಭಾನುವಾರದ ಕ್ರಿಕೆಟ್ ಪಂದ್ಯದ ಬಗ್ಗೆ ಮಾತನಾಡುತ್ತಾರೆ. ಯಾರಿಗೂ ಬೆದರಿಕೆ ಹಾಕಿಲ್ಲ.",
        LATER: "ನ್ಯಾಯಾಲಯದ ದಿನಾಂಕ ಜನವರಿ 14 ಎಂದು ರವಿ ಹೇಳುತ್ತಾನೆ. ಅದು ಜನವರಿ 15 ಇರಬಹುದು ಎಂದು ಅವನ ಸಹೋದರಿ ಭಾವಿಸುತ್ತಾಳೆ."}


def test_each_recording_has_its_own_summary_and_a_new_one_after_analysing_again(
        cfg: Settings, db: Database, site: str, tmp_path: Path) -> None:  # noqa: F811
    def tells(about_court: str) -> Scripted:
        return Scripted(lambda w: json.dumps({"findings": [], "summary": about_court if any(
            "court" in x.text for x in w.lines) else CRICKET}))

    court, _ = call_with(db, [("inmate", "The court date is 14 January.", "en")])
    cricket, _ = call_with(db, [("inmate", "Will you watch the match on Sunday?", "en")])
    first, second = tells(COURT), tells(LATER)
    run(cfg, first)
    assert len(first.windows) == 2  # one for each recording
    speaks = Speaks(SAYS)

    async def look(tab: Tab) -> None:
        await tab.open(f"{site}/recordings?id={court}")
        await tab.until(MAIN, COURT)
        await choose(tab, "kn")
        await tab.until(MAIN, "ಅನುವಾದ ಸಿದ್ಧವಾಗುತ್ತಿದೆ")
        await asyncio.to_thread(speak, cfg, speaks)
        assert COURT not in await tab.until(MAIN, SAYS[COURT])

        await tab.open(f"{site}/recordings?id={cricket}")  # Kannada is still chosen
        page = await tab.until(MAIN, "ಅನುವಾದ ಸಿದ್ಧವಾಗುತ್ತಿದೆ")
        assert CRICKET in page and SAYS[COURT] not in page
        await asyncio.to_thread(speak, cfg, speaks)
        assert SAYS[COURT] not in await tab.until(MAIN, SAYS[CRICKET])

        await tab.open(f"{site}/recordings?id={court}")  # kept: nobody is asked
        await tab.until(MAIN, SAYS[COURT])
        await asyncio.to_thread(speak, cfg, speaks)
        assert [[n.text for n in part] for part in speaks.asked] == [[COURT], [CRICKET]]

        # Another summary: the page finds it without being opened again, and asks for its Kannada.
        await press(tab, "ಮತ್ತೆ ವಿಶ್ಲೇಷಿಸಿ")
        await asyncio.to_thread(run, cfg, second)
        page = await tab.until(MAIN, LATER)
        assert SAYS[COURT] not in page and COURT not in page
        await tab.until(MAIN, "ಅನುವಾದ ಸಿದ್ಧವಾಗುತ್ತಿದೆ")
        await asyncio.to_thread(due_now, db)
        await asyncio.to_thread(speak, cfg, speaks)
        assert LATER not in await tab.until(MAIN, SAYS[LATER])
        await choose(tab, "en")
        assert SAYS[LATER] not in await tab.until(MAIN, LATER)

    visit(site, tmp_path, look)
    assert [[n.text for n in part] for part in speaks.asked] == [[COURT], [CRICKET], [LATER]]
    # The detector read each recording once, and one of them again because the officer asked.
    assert len(first.windows) == 2 and len(second.windows) == 1
    assert query(db.owner, "SELECT count(*), sum(attempts) FROM detection_jobs") == [(3, 3)]
    [(texts,)] = query(db.owner, "SELECT texts FROM report_translations WHERE call_id=:c", c=court)
    assert [t["text"] for t in texts.values()] == [SAYS[LATER]]  # the old one is dropped


def tidy(page: str) -> str:
    return re.sub(r"\s+", " ", page)


async def drawn_in_noto(tab: Tab) -> None:
    """Kannada is drawn with the font that the dashboard brings, not with boxes."""
    await tab.command("DOM.enable")
    await tab.command("CSS.enable")
    root = await tab.command("DOM.getDocument")
    for where in ("article [lang=kn]", "article h3", "[data-line] p[lang=kn]", "#findings"):
        node = await tab.command("DOM.querySelector", nodeId=root["root"]["nodeId"], selector=where)
        used = await tab.command("CSS.getPlatformFontsForNode", nodeId=node["nodeId"])
        names = {f["familyName"]: f["isCustomFont"] for f in used["fonts"]}
        assert any("Kannada" in n and own for n, own in names.items()), (where, names)
        assert not any("LastResort" in n for n in names), (where, names)


def test_paper_has_the_summary_in_the_chosen_language(
        cfg: Settings, db: Database, site: str, tmp_path: Path) -> None:  # noqa: F811
    call = conversation(cfg, db)

    async def look(tab: Tab) -> None:
        await tab.open(f"{site}/transcripts?id={call}")
        await report(tab)
        await tab.command("Emulation.setEmulatedMedia", media="print")
        english = await tab.seen(MAIN)
        assert SUMMARY in english and not re.search("[\u0c80-\u0cff]", english.replace(KN, "").replace(
            "ಕೇಳು, ", "").replace("ನಾನು ಒಪ್ಪುವುದಿಲ್ಲ.", ""))  # an English report prints as before
        await tab.command("Emulation.setEmulatedMedia", media="")
        await choose(tab, "kn")
        await tab.until(MAIN, "ಅನುವಾದ ಸಿದ್ಧವಾಗುತ್ತಿದೆ")
        await asyncio.to_thread(speak, cfg, Speaks(MEANS))
        await tab.until(MAIN, MEANS[SUMMARY])
        await tab.command("Emulation.setEmulatedMedia", media="print")
        paper = tidy(await tab.seen(MAIN))
        assert SUMMARY not in paper  # only the language that was chosen, and that AI translated it
        assert ("ಸಂಭಾಷಣೆಯಲ್ಲಿ ಏನಾಯಿತು / What happened in the conversation ಇಂಗ್ಲಿಷ್ ವರದಿಯಿಂದ AI ಮಾಡಿದ "
                "ಅನುವಾದ.") in paper
        for text in (*[x for x in MEANS if x != SUMMARY], *MEANS.values(), KN, "If you testify I will break your arm",
                     "ಸಂಭಾಷಣೆಯ ಗುಪ್ತಚರ ವರದಿ / Conversation intelligence report",
                     "ಕರೆಯ ಮೂಲ ಪದಗಳೇ ಅಂತಿಮ. / AI-generated translation of the English report.", "0:00 ರಿಂದ 0:02"):
            assert text in paper, text
        for button in ("ಮುದ್ರಿಸಿ", "ಪುರಾವೆ ಆಲಿಸಿ", "English original too"):
            assert button not in paper
        await tab.command("Emulation.setEmulatedMedia", media="")
        for language, name in (("kn", "kannada"), ("en", "english")):
            await choose(tab, language)
            await tab.until(MAIN, MEANS[SUMMARY] if language == "kn" else SUMMARY)
            made = await tab.command("Page.printToPDF", printBackground=True, preferCSSPageSize=True)
            pdf = base64.b64decode(made["data"])
            assert pdf.startswith(b"%PDF") and b"NotoSansKannada" in pdf  # its letters are inside
            if folder := os.environ.get("E2E_SHOTS"):
                (Path(folder) / f"{name}.pdf").write_bytes(pdf)

    visit(site, tmp_path, look)


def test_an_alert_is_read_in_kannada_too(
        cfg: Settings, db: Database, site: str, tmp_path: Path) -> None:  # noqa: F811
    conversation(cfg, db)
    [(alert,)] = query(db.owner, "SELECT id::text FROM alerts WHERE category='threat'")

    async def look(tab: Tab) -> None:
        await tab.open(f"{site}/alerts?id={alert}")
        assert WHY["threat"] in await tab.until(MAIN, "What the AI noticed")
        await everywhere(tab, "kn")
        page = await tab.until(MAIN, "ಅನುವಾದ ಸಿದ್ಧವಾಗುತ್ತಿದೆ")
        assert "[ಅನುವಾದವಾಗುತ್ತಿದೆ]" in await tab.until(MAIN, "[ಅನುವಾದವಾಗುತ್ತಿದೆ]")  # the queue says so too
        await asyncio.to_thread(speak, cfg, Speaks(MEANS))
        page = await tab.until(MAIN, MEANS[DOUBT])  # the queue may have its words first
        assert MEANS[WHY["threat"]] in page
        assert "ಸಂಭವನೀಯ ಬೆದರಿಕೆ" in page and MEANS[DOUBT] in page and "ಹೆಚ್ಚು" in page
        await press(tab, "ಪುರಾವೆ ತೆರೆಯಿರಿ")
        await tab.until(MAIN, MEANS[EN])  # the queue may have it before the evidence is open
        page = await tab.until(MAIN, "ಮೂಲ ಪದಗಳು, ಇಂಗ್ಲಿಷ್")
        assert EN in page and MEANS[EN] in page
        assert await tab.js("document.querySelector('li mark, li [role=button]').firstChild"
                            ".textContent") == EN
        await picture(tab, "kannada-alert")
        for width in (1440, 390):
            await size(tab, width)
            await fits(tab)
        await size(tab, 1440)
        # The queue beside it has them now.
        assert MEANS[WHY["coercion"]] in await tab.until(MAIN, MEANS[WHY["planned_violence"]])
        assert "[ಅನುವಾದವಾಗುತ್ತಿದೆ]" not in await tab.seen(MAIN)
        # An officer decides as before.
        await press(tab, "ಸ್ವೀಕರಿಸಿ ತೆಗೆದುಕೊಳ್ಳಿ")
        await press(tab, "ಪರಿಶೀಲನೆ ಆರಂಭಿಸಿ")

    visit(site, tmp_path, look)
    assert query(db.owner, "SELECT category, status FROM alerts ORDER BY 1") == [
        ("coercion", "open"), ("planned_violence", "open"), ("threat", "under_review")]


def test_the_lists_get_their_reasons_without_opening_a_report(
        cfg: Settings, db: Database, site: str, tmp_path: Path) -> None:  # noqa: F811
    conversation(cfg, db)

    async def look(tab: Tab) -> None:
        await tab.open(f"{site}/")
        assert WHY["threat"] in await tab.until(MAIN, WHY["threat"])
        assert await asyncio.to_thread(  # English asks for none
            query, db.owner, "SELECT count(*) FROM report_translations") == [(0,)]
        await everywhere(tab, "kn")
        page = await tab.until(MAIN, "[ಅನುವಾದವಾಗುತ್ತಿದೆ]")
        assert WHY["threat"] in page and SPOKEN[HI][1] in page
        await asked_for(db)
        await asyncio.to_thread(speak, cfg, Speaks(MEANS))
        page = await tab.until(MAIN, MEANS[WHY["threat"]])
        for why in WHY.values():
            assert MEANS[why] in page and why not in page
        assert MEANS[EN] in page and MEANS[HI] in page and "[ಅನುವಾದ" not in page
        assert all(q in page for q in (KN, EN, HI))  # what was said stays as it was said
        assert not any(english and english in page for _, english in SPOKEN.values())
        for width in (1440, 1024, 390):  # no column is cut off
            await size(tab, width)
            await asyncio.sleep(1)  # the charts follow
            await fits(tab)
            assert await tab.js("[...document.querySelectorAll('[data-slot=table-container]')]"
                                ".every(e => e.scrollWidth <= e.clientWidth + 1)") is True, width
        await size(tab, 1440)
        await picture(tab, "kannada-list")

    visit(site, tmp_path, look)
    assert query(db.owner, "SELECT count(*) FROM report_translations") == [(1,)]  # one for the call


def test_a_list_says_when_there_is_no_translation(
        cfg: Settings, db: Database, site: str, tmp_path: Path) -> None:  # noqa: F811
    conversation(cfg, db)
    none: Any = Speaks(MEANS)
    none.queue = [ProviderFailure("rate", "rate_limited:429:day")]

    async def look(tab: Tab) -> None:
        await tab.open(f"{site}/")
        await everywhere(tab, "kn")
        await tab.until(MAIN, "[ಅನುವಾದವಾಗುತ್ತಿದೆ]")
        await asked_for(db)
        await asyncio.to_thread(speak, cfg, none)
        page = await tab.until(MAIN, "[ಅನುವಾದ ಲಭ್ಯವಿಲ್ಲ]")
        assert WHY["threat"] in page and "[ಅನುವಾದವಾಗುತ್ತಿದೆ]" not in page

    visit(site, tmp_path, look)


def test_without_a_translation_the_page_says_so(
        cfg: Settings, db: Database, site: str, tmp_path: Path) -> None:  # noqa: F811
    call = conversation(cfg, db)
    none: Any = Speaks(MEANS)
    none.queue = [ProviderFailure("rate", "rate_limited:429:day")]
    # This one says that it is certain, where the English says "may".
    bold = Speaks({**MEANS, DOUBT: "ಇದು ಕೇವಲ ಕೋಪ. ಹೇಗೆ ಎಂದು ಯಾರೂ ಹೇಳುವುದಿಲ್ಲ."})

    async def look(tab: Tab) -> None:
        await tab.open(f"{site}/transcripts?id={call}")
        await report(tab)
        await choose(tab, "kn")
        await tab.until(MAIN, "ಅನುವಾದ ಸಿದ್ಧವಾಗುತ್ತಿದೆ")
        await asyncio.to_thread(speak, cfg, none)
        page = await tab.until(MAIN, "ಅನುವಾದ ಲಭ್ಯವಿಲ್ಲ. ಮೂಲ ವರದಿಯನ್ನು ತೋರಿಸಲಾಗಿದೆ.")
        assert "ಅನುವಾದ ಲಭ್ಯವಿಲ್ಲ" in page and "ಇಂದಿನ ಮಿತಿ ಮುಗಿದಿದೆ" in page
        assert await tab.js("""[...document.querySelectorAll('main [lang=en]')].filter(e =>
            e.textContent === %s).every(e => e.nextElementSibling.textContent.includes(
            'ಅನುವಾದ ಲಭ್ಯವಿಲ್ಲ'))""" % json.dumps(SUMMARY)) is True
        assert SUMMARY in page and KN in page
        # English is there as before, without any notice.
        await choose(tab, "en")
        await tab.until(MAIN, "What happened in the conversation")
        page = await tab.seen(MAIN)
        assert SUMMARY in page and "Translation unavailable" not in page
        await choose(tab, "kn")
        await tab.until(MAIN, "ಇಂದಿನ ಮಿತಿ ಮುಗಿದಿದೆ")
        await picture(tab, "kannada-unavailable")
        await asyncio.to_thread(due_now, db)
        await press(tab, "ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ")
        await tab.until(MAIN, "ಅನುವಾದ ಸಿದ್ಧವಾಗುತ್ತಿದೆ")
        await asyncio.to_thread(speak, cfg, bold)
        page = await tab.until(MAIN, "ಕೆಲವು ಪಠ್ಯಗಳಿಗೆ ಅನುವಾದ ಇಲ್ಲ")
        assert MEANS[SUMMARY] in page and DOUBT in page and "ಇದು ಕೇವಲ ಕೋಪ." not in page

    visit(site, tmp_path, look)
