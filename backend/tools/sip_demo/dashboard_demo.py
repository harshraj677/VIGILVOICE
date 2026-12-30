"""Two SIP calls at once on the officer dashboard, from the phones to the officer's decision.

    python tools/sip_demo/dashboard_demo.py            open the dashboard and type commands
    python tools/sip_demo/dashboard_demo.py --check    a real browser does and checks it all

    4 phones -> Asterisk -> sip_bridge -> LiveKit -> 2 live workers -> lines -> detection
    worker -> alerts -> dashboard -> an officer's decision

REAL: Asterisk, the bridge, LiveKit, the workers with their Gemini adapters, PostgreSQL, the API,
the dashboard and its sign-in. SYNTHETIC: the phones, which send tones. STAND-INS: Google's speech
and text models. They are the local programs of tests/test_sip_ai.py, which know a sentence for
each phone's tone. The dashboard says so on every page, and the stored results are named
stand-in-speech and stand-in-judge. This shows that calls, lines, alerts and decisions stay
together. It says nothing about how well a real AI hears or judges.

As with demo.py, everything is on this computer only and is removed at the end. No key is used.
Needs Docker, Node.js, the built dashboard, and the backend installed with [dev].
"""

import argparse
import asyncio
import base64
import json
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from demo import API_PORT, PROJECT, RTP, STAFF, WEB_PORT, Demo, SoftPhone, say
from browser import Browser, Tab, installed  # noqa: E402  demo.py added tests/ to the path
from conftest import query  # noqa: E402
from test_sip_ai import TONES, WORDS, Fakes, stand_ins  # noqa: E402

LINES = {"a": ("1001", "1002"), "b": ("1003", "1004")}  # inmate, outside party
PEOPLE = {"a": ("DEMO-A", "Asha (invented)", "sister (invented)", "+910000001111"),
          "b": ("DEMO-B", "Bharat (invented)", "brother (invented)", "+910000002222")}


class DashboardDemo(Demo):
    def __init__(self, folder: Path, fakes: Fakes, party_left_s: int) -> None:
        super().__init__(folder, web=True)
        codes = folder / "code-words.json"
        codes.write_text(json.dumps({"blue soap": "a mobile phone"}), "utf-8")
        self.fakes = fakes
        self.env |= fakes.env | {
            "GEMINI_LIVE_MODEL": "stand-in-speech", "DETECTION_MODEL": "stand-in-judge",
            "SARVAM_API_KEY": "", "CODE_WORDS_FILE": str(codes), "LIVE_MAX_CALLS": "1",
            "PARTY_LEFT_S": str(party_left_s), "RTP_END": str(RTP + 19),
            **{f"SIP_PASSWORD_{n}": secrets.token_hex(12) for n in ("1003", "1004")}}
        self.calls: dict[str, str] = {}

    def live_workers(self) -> None:
        for name in ("live-1", "live-2"):  # one for each call
            self.start(name, sys.executable, "-m", "tests.local_ai_worker", "live")
        self.until(30, lambda: self.get("/v1/live/health")["workers"] >= 2,
                   "the live workers did not start", "live-1")

    def up(self) -> None:
        self.serve(*(PEOPLE[c][0] for c in LINES))
        for number, name, relation, phone in PEOPLE.values():  # told apart on the screen
            query(self.env["MIGRATION_DATABASE_URL"], "WITH i AS (UPDATE inmates SET name = :n "
                  "WHERE prisoner_no = :p RETURNING id) UPDATE approved_contacts c SET "
                  "relation = :r, phone_e164 = :t FROM i WHERE c.inmate_id = i.id",
                  n=name, p=number, r=relation, t=phone)
        self.live_workers()
        self.start("detection", sys.executable, "-m", "tests.local_ai_worker", "detection")
        lines = [x for c, people in zip(LINES, self.all_people, strict=True)
                 for x in ("--line", f"{LINES[c][0]}={people['inmateId']}")]
        self.start("bridge", sys.executable, "-m", "vigilvoice.sip_bridge", "--officer", STAFF,
                   *lines, "--api", f"http://127.0.0.1:{API_PORT}",
                   "--state-path", self.env["STATE_PATH"])
        self.until(20, lambda: "connected to the exchange" in self.log("bridge"),
                   "the bridge did not start", "bridge")
        self.dashboard()

    # `c` is a or b: one of the two calls

    def state(self, c: str) -> Any:
        return self.get(f"/v1/live-sessions/{self.calls[c]}")

    def ring(self, number: str) -> None:
        self.phones[number] = SoftPhone(number, self.env[f"SIP_PASSWORD_{number}"])
        say(f"phone {number}: signed in and dialled 700")

    def begin(self, c: str) -> None:
        if c in self.calls and self.state(c)["status"] != "ended":
            raise RuntimeError(f"call {c} is still open")
        people = self.all_people[list(LINES).index(c)]
        self.calls[c] = self.post("/v1/live-sessions", {
            **people, "authorityRef": f"TEST-ORDER-{c.upper()}"})["sessionId"]
        for number in LINES[c]:
            self.ring(number)
        self.until(20, lambda: sum(p["connected"] for p in self.state(c)["participants"]) == 2,
                   "the phones did not join", "bridge")
        say(f"call {c} is {self.calls[c][:8]}, with both phones on the line")

    def notice(self, c: str) -> None:
        for side in ("inmate", "outside"):
            self.post(f"/v1/live-sessions/{self.calls[c]}/notice", {"side": side})

    def ready(self, c: str) -> None:
        self.until(25, lambda: self.state(c)["monitoring"] == "monitored", "not monitored",
                   "live-1")
        time.sleep(3.5)  # the bridge lets sound through up to 3 seconds later

    def talk_on(self, *calls: str, seconds: float = 1.5) -> None:
        """Every phone of these calls at the same time: the worst case for a mix-up."""
        def speak(phone: SoftPhone) -> None:
            tone = TONES[phone.number]
            phone.speak((tone * 10)[:int(8000 * seconds)])

        speaking = [threading.Thread(target=speak, args=(self.phones[n],))
                    for c in calls for n in LINES[c]]
        for thread in speaking:
            thread.start()
        for thread in speaking:
            thread.join()

    def finish_call(self, c: str) -> None:
        self.post(f"/v1/live-sessions/{self.calls[c]}/end")


# The check: what an officer sees and does, in a real browser


class Page:
    """One browser tab, signed in by itself as another screen would be."""

    def __init__(self, tab: Tab, shots: Path | None) -> None:
        self.tab, self.shots = tab, shots

    async def sign_in(self, path: str, password: str) -> None:
        await self.tab.command("Emulation.setDeviceMetricsOverride", width=1440, height=1000,
                               deviceScaleFactor=1, mobile=False)
        await self.tab.open(f"http://localhost:{WEB_PORT}/login")
        await self.tab.until("form", "")
        fields = await self.tab.js("[...document.querySelectorAll('form input')].map(e => "
                                   "'#' + CSS.escape(e.id))")
        await self.tab.type(fields[0], STAFF)
        await self.tab.type(fields[1], password)
        await self.tab.click("form button[type=submit]")
        await self.tab.until("body", "Live updates on")
        await self.tab.open(f"http://localhost:{WEB_PORT}{path}")
        await self.tab.until("body", "Live updates on")

    async def press(self, text: str, inside: str = "body") -> None:
        """Click the button or link with this text, once it is there and can be pressed."""
        end = time.monotonic() + 15
        while not await self.tab.js(f"""(() => {{
                document.querySelectorAll("[data-press]").forEach(e => e.removeAttribute("data-press"));
                const e = [...document.querySelectorAll({json.dumps(inside)} + " :is(button, a)")]
                    .find(e => e.innerText.trim() === {json.dumps(text)} && !e.disabled);
                e?.setAttribute("data-press", ""); return Boolean(e); }})()"""):
            if time.monotonic() > end:
                raise AssertionError(f"no {text!r} to press in {inside}: {await self.text()}")
            await asyncio.sleep(0.2)
        await self.tab.click("[data-press]")

    async def fill(self, selector: str, text: str) -> None:
        await self.tab.until("[role=dialog]", "")
        await self.tab.type(f"[role=dialog] {selector}", text)

    async def text(self) -> str:
        return str(await self.tab.js("document.body.innerText"))

    async def shot(self, name: str) -> None:
        if self.shots:
            got = await self.tab.command("Page.captureScreenshot", format="png",
                                         captureBeyondViewport=True)
            (self.shots / f"{name}.png").write_bytes(base64.b64decode(got["data"]))


async def check(demo: DashboardDemo, shots: Path | None) -> None:
    passed = 0

    def ok(name: str, good: Any = True, seen: Any = "") -> None:
        nonlocal passed
        if not good:
            raise RuntimeError(f"FAILED: {name}: {seen}")
        passed += 1
        say(f"  PASS {name}")

    async def run(work: Any, *args: Any) -> None:
        await asyncio.to_thread(work, *args)

    async def ask(sql: str, **values: Any) -> list[Any]:
        rows: list[Any] = await asyncio.to_thread(
            lambda: query(demo.env["MIGRATION_DATABASE_URL"], sql, **values))
        return rows

    programs = installed()
    if not programs:
        raise RuntimeError("--check needs Chrome or Edge")
    async with Browser(programs[0], demo.folder / "browser", demo.folder / "none.wav") as browser:
        board, page_a, page_b = [Page(await browser.tab(), shots) for _ in range(3)]
        await asyncio.gather(*(run(demo.begin, c) for c in LINES))
        a, b = demo.calls["a"], demo.calls["b"]
        await asyncio.gather(board.sign_in("/live", demo.password),
                             page_a.sign_in(f"/live?id={a}", demo.password),
                             page_b.sign_in(f"/live?id={b}", demo.password))
        cards = {c: f'li[data-call="{demo.calls[c]}"]' for c in LINES}
        for c, (number, name, relation, phone) in PEOPLE.items():
            card = await board.tab.until(cards[c], "Not monitored yet")
            other = PEOPLE["b" if c == "a" else "a"]
            assert f"{number} {name}" in card and relation in card and phone[-4:] in card, card
            assert other[0] not in card and other[3][-4:] not in card, card
            assert "Prisoner on the line, outside party on the line" in card, card
        ok("two SIP calls at once, each with its own prisoner, contact, times and state")
        ok("the dashboard says that stand-ins answer", "TEST STAND-INS" in await board.text())

        for page in (page_a, page_b):  # the officer records that each side heard the notice
            for _ in range(2):
                await page.press("Record notice")
                await asyncio.sleep(0.7)
        await asyncio.gather(*(run(demo.ready, c) for c in LINES))
        for c in LINES:
            await board.tab.until(cards[c], "Monitored")
        ok("both are shown as monitored after the notices, not before")

        await run(demo.talk_on, "a", "b")
        says = {c: [WORDS[n] for n in LINES[c]] for c in LINES}
        both = ((page_a, "a", "b"), (page_b, "b", "a"))
        for page, own, other_c in both:
            for side, words in zip(("Prisoner", "Outside party"), says[own], strict=True):
                shown = await page.tab.until("[role=log]", words)
                line = next(x for x in shown.split("≈") if words in x)
                assert side in line, line
            for words in says[own]:
                await board.tab.until(cards[own], words)
        for page, own, other_c in both:
            seen = await page.text() + await board.tab.seen(cards[own])
            assert not any(w in seen for w in says[other_c]), seen
            assert "Google Gemini: Working" in seen and "TEST STAND-IN" in seen, seen
        ok("each call has its own lines, on the right side, and none of the other's")

        for side in ("inmate", "outside"):
            await page_a.tab.until(f'[data-side="{side}"]', "Transcribing")
        await page_a.tab.until("main", "2 of 2 phones on this call")
        ok("the call's page shows the bridge, the room and words from each side")
        await page_a.press("Listen to the call")
        await page_a.tab.until("main", "Hearing both sides")
        played = "[...document.querySelectorAll('audio')].map(a => a.currentTime)"
        before = await page_a.tab.js(played)
        await asyncio.sleep(1)
        after = await page_a.tab.js(played)
        ok("the officer's browser plays both sides", len(after) == 2 and all(
            y > x for x, y in zip(before, after, strict=True)), (before, after))
        await page_a.press("Stop listening")

        found = {"a": {"planned_violence": ("stab him", "Prisoner")},
                 "b": {"distress": ("cannot breathe", "Prisoner"),
                       "prohibited_activity": ("blue soap", "Outside party")}}
        for page, own, other_c in both:
            for category, (quote, side) in found[own].items():
                alert = await page.tab.until(f'[data-alert="{category}"]', quote, 40)
                assert f"{side}, " in alert and "Pending review" in alert, alert
                assert "TEST STAND-IN" in alert and "AI finding" not in alert, alert
            shown_alerts = await page.tab.js(
                "[...document.querySelectorAll('[data-alert]')].map(e => e.dataset.alert).sort()")
            assert shown_alerts == sorted(found[own]), shown_alerts
        await board.tab.until(cards["a"], "1 alert to review")
        await board.tab.until(cards["b"], "2 alerts to review")
        ok("each alert is on its own call, with severity, the words it rests on, and its label")
        await board.shot("1-two-calls")
        await page_a.shot("2-call-a")
        await page_b.shot("3-call-b")

        # The officer takes the alert of call A, reads the evidence and decides.
        await page_a.press("Acknowledge", '[data-alert="planned_violence"]')
        await page_a.tab.until('[data-alert="planned_violence"]', "Acknowledged")
        states = dict(await ask("SELECT category, status FROM alerts"))
        ok("acknowledging one alert changes no other", states == {
            "planned_violence": "acknowledged", "distress": "open",
            "prohibited_activity": "open"}, states)
        await page_a.press("Review evidence", '[data-alert="planned_violence"]')
        await page_a.press("Start review")
        await page_a.tab.until("main", "Open the evidence before deciding")
        await page_a.press("Open evidence")
        await page_a.tab.until("main", says["a"][0])
        await page_a.press("Resolve")
        await page_a.tab.js("""(() => { const s = document.querySelector("[role=dialog] select");
            Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value").set
                .call(s, "confirmed");
            s.dispatchEvent(new Event("change", {bubbles: true})); })()""")
        await page_a.fill("textarea", "Synthetic test: the passage needs attention.")
        await page_a.press("Resolve alert", "[role=dialog]")
        await page_a.tab.until("main", "Officer confirmed the concern")
        await page_a.tab.until("main", "Evidence opened")
        await page_a.shot("4-decision")
        [(alert_id,)] = await ask("SELECT id::text FROM alerts WHERE category = "
                              "'planned_violence' AND status = 'resolved'")
        steps = [r[0] for r in await ask("SELECT action FROM alert_history WHERE alert_id = "
                                     ":a ORDER BY id", a=alert_id)]
        assert steps == ["created", "acknowledged", "review_started", "evidence_viewed",
                         "resolved"], steps
        logged = {r[0] for r in await ask("SELECT action FROM audit_log WHERE object = :o",
                                      o=f"alert:{alert_id}")}
        ok("the review is in the alert's history and in the audit log", len(logged) >= 4, logged)
        await board.tab.until(cards["a"], "1 alert reviewed")
        ok("nothing followed from the decision by itself",
           demo.state("a")["status"] == "active" and demo.state("b")["status"] == "active")

        # The dashboard loses its connection while both calls go on.
        demo.stop("dashboard")
        await page_b.tab.until("body", "Reconnecting")
        await board.tab.until(cards["b"], "Not confirmed")
        await run(demo.talk_on, "b")
        await run(demo.until, 15, lambda: len(demo.get(
            f"/v1/live-sessions/{b}/transcript")["segments"]) == 4, "lines missing")
        demo.dashboard()
        await page_b.tab.until("body", "Live updates on", 45)
        end = time.monotonic() + 10
        while (count := (await page_b.tab.seen("[role=log]")).count(says["b"][0])) != 2:
            assert time.monotonic() < end, count
            await asyncio.sleep(0.2)
        await board.tab.until(cards["b"], "Monitored")
        ok("after a lost connection the screen returns, with the missed lines once each")

        demo.phones["1001"].hang_up()
        await board.tab.until(cards["a"], "Disconnected")
        assert "Prisoner disconnected, outside party on the line" in await board.tab.seen(cards["a"])
        assert "Monitored" in await board.tab.seen(cards["b"])
        ok("a phone that hangs up is shown on its own call only")
        await board.shot("5-disconnected")
        await board.tab.until(f'tr[data-call="{a}"]', "Completed", 40)
        assert "One side hung up" in await board.tab.seen(f'tr[data-call="{a}"]')
        assert "Monitored" in await board.tab.seen(cards["b"])
        assert not demo.phones["1003"].over.is_set() and not demo.phones["1004"].over.is_set()
        ok("that call ends with its reason, and the other goes on")

        await board.press("End call", cards["b"])
        await board.tab.until("[role=dialog]", "DEMO-B Bharat")
        await board.press("End call", "[role=dialog]")
        await board.tab.until(f'tr[data-call="{b}"]', "Ended by an officer", 40)
        await run(demo.until, 10, lambda: all(demo.phones[n].over.is_set() for n in LINES["b"]),
                  "a phone was left in the call")
        ok("the officer ends the other call from the dashboard, and its phones are hung up")

        await run(demo.begin, "a")
        c = demo.calls["a"]
        await run(demo.notice, "a")
        await run(demo.ready, "a")
        await page_b.tab.open(f"http://localhost:{WEB_PORT}/live?id={c}")
        await page_b.tab.until("[data-log]", "Capture confirmed")
        shown = await page_b.text()
        assert not any(w in shown for w in [*says["a"], *says["b"]]), shown
        for name in ("live-1", "live-2"):
            demo.stop(name)
        await page_b.tab.until("main", "The live worker stopped", 40)
        shown = await page_b.tab.until("[data-log]", "Error: the live worker stopped")
        await page_b.shot("6-failed")
        ok("a call whose worker dies is shown as failed, with the error", "Failed" in
           await page_b.text(), shown)

        await ask("UPDATE officers SET role = 'supervisor' RETURNING 1")
        await board.tab.open(f"http://localhost:{WEB_PORT}/admin")
        await board.press("Add a code word")
        for i, words_ in enumerate(("Mango box", "aam ki peti", "a phone brought in")):
            await board.tab.js(f"""(() => {{ const e = document.querySelectorAll(
                "[role=dialog] input, [role=dialog] textarea")[{i}]; e.id = "ask-{i}"; }})()""")
            await board.fill(f"#ask-{i}", words_)
        await board.tab.js("""(() => { const s = document.querySelector("[role=dialog] select");
            Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value").set
                .call(s, "mixed");
            s.dispatchEvent(new Event("change", {bubbles: true})); })()""")
        await board.press("Add", "[role=dialog]")
        await board.tab.until('[data-code-word="Mango box"]', "a phone brought in")
        await board.press("Switch off", '[data-code-word="Mango box"]')
        await board.tab.until('[data-code-word="Mango box"]', "switched off")
        await board.press("History", '[data-code-word="Mango box"]')
        await board.tab.until("[role=dialog]", "Deactivated by")
        await board.shot("7-code-words")
        ok("a supervisor keeps the code words on the dashboard, with a history")

        broken = [p for t in browser.tabs for p in t.problems if "exceptionId" in p]
        ok("no page had a script error", not broken, broken)
    say(f"ALL {passed} CHECKS PASSED. Google was a local STAND-IN: no real AI was tested")


HELP = """
  call a | call b      two software phones join a new call      (call   both at once)
  notice a | notice b  record both notices from here; or press Record notice on the call's page
  speak a | speak b    both phones of the call say their sentence (speak  both calls at once)
  hangup a             the prisoner's phone hangs up             redial a   it comes back
  end a                the officer ends it; or press End call on the dashboard
  crash                both live workers are killed; new ones start for later calls
  quit                 stop, and remove everything the demo stored
"""


def talk(demo: DashboardDemo) -> None:
    say(f"dashboard: http://localhost:{WEB_PORT}/live   staff number {STAFF}   "
        f"password {demo.password}")
    print(HELP)

    def crash(_: str) -> None:
        for name in ("live-1", "live-2"):
            demo.stop(name)
        time.sleep(12)  # the old heartbeats run out, and the calls are ended
        demo.live_workers()

    actions: dict[str, Any] = {
        "call": demo.begin, "notice": demo.notice, "speak": demo.talk_on, "crash": crash,
        "hangup": lambda c: demo.phones[LINES[c][0]].hang_up(),
        "redial": lambda c: demo.ring(LINES[c][0]), "end": demo.finish_call}
    while (typed := input("demo> ").strip().lower()) != "quit":
        name, _, which = typed.partition(" ")
        chosen = [which] if which in LINES else list(LINES) if not which else []
        if name not in actions or not chosen:
            print(HELP)
            continue
        try:
            if name == "speak":
                demo.talk_on(*chosen)
            elif name == "crash":
                crash("")
            else:
                for c in chosen:
                    actions[name](c)
        except Exception as e:  # a wrong step must not end the demo
            say(f"not done: {e or type(e).__name__}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="dashboard_demo.py")
    parser.add_argument("--check", action="store_true", help="a browser checks every step")
    parser.add_argument("--shots", type=Path, help="with --check: save screenshots here")
    args = parser.parse_args()
    if args.shots:
        args.shots.mkdir(parents=True, exist_ok=True)
    failed = ""
    with stand_ins() as fakes, tempfile.TemporaryDirectory(
            prefix="vigilvoice-dashboard-demo-", ignore_cleanup_errors=True) as folder:
        demo = DashboardDemo(Path(folder), fakes, party_left_s=8 if args.check else 20)
        try:
            demo.up()
            if args.check:
                asyncio.run(check(demo, args.shots))
            else:
                talk(demo)
        except (KeyboardInterrupt, EOFError):
            pass
        except Exception as e:
            failed = str(e) or type(e).__name__
            for name in ("bridge", "live-1", "live-2", "detection", "api", "dashboard"):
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
