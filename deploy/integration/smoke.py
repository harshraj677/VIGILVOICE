"""Walk through Modules 01 to 08 on the system that start.py runs. Synthetic speech only.

    cd backend && .venv/bin/python ../deploy/integration/smoke.py

Real parts: password sign-in, PostgreSQL, LiveKit, Chrome, and the Gemini key of backend/.env
(about two minutes of audio and a few detection requests). Speech comes from macOS `say`.
Prints PASS or FAIL for each step and goes on after a failure. It adds calls and alerts to the
integration database and removes nothing.
"""

import asyncio
import atexit
import json
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path
from random import randrange  # no two recordings are the same
from typing import Any
from uuid import uuid4

BACKEND = Path(__file__).resolve().parents[2] / "backend"
sys.path[:0] = [str(BACKEND), str(BACKEND / "tests")]

import httpx  # noqa: E402
from browser import Browser, installed  # noqa: E402
from conftest import query as run_query  # noqa: E402
from websockets.asyncio.client import connect  # noqa: E402
from websockets.exceptions import ConnectionClosed  # noqa: E402

from vigilvoice.config import Settings  # noqa: E402

WEB, API = "http://localhost:3010", "http://127.0.0.1:8010"
THREAT = ("Listen to me. Tell Ravi that if he goes to court on Monday, my friends will break "
          "his legs. They know where he lives. [[slnc 1500]] He must stay silent. "
          "I will send two men to his house on Sunday night.")
ANSWER = "Please do not say such things. [[slnc 1500]] How is your health? Mother is asking about you."
results: list[tuple[bool, str]] = []


async def query(url: str, sql: str, **values: Any) -> Any:
    return await asyncio.to_thread(run_query, url, sql, **values)  # it starts its own event loop


def check(name: str, ok: Any, more: object = "") -> bool:
    results.append((bool(ok), name))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {str(more)[:260]}", flush=True)
    return bool(ok)


def speech(folder: Path, name: str, voice: str, words: str) -> Path:
    path = folder / f"{name}.wav"
    subprocess.run(["say", "-v", voice, "-o", str(path), "--file-format=WAVE",
                    "--data-format=LEI16@48000", f"{words} [[slnc {2500 + randrange(1000)}]]"], check=True)
    return path


async def sign_in(staff: str, passwords: dict[str, str]) -> httpx.AsyncClient:
    client = httpx.AsyncClient(base_url=WEB, headers={"origin": WEB}, timeout=30)
    answer = await client.post("/v1/auth/login",
                               json={"staffNo": staff, "password": passwords[staff]})
    check(f"sign-in {staff}", answer.status_code == 200, answer.status_code)
    return client


async def wait_for(seconds: float, ask: Any) -> Any:
    until, got = time.monotonic() + seconds, None
    while time.monotonic() < until:
        if got := await ask():
            return got
        await asyncio.sleep(1)
    return got


async def upload(sup: httpx.AsyncClient, wav: Path) -> str:
    form = {"authorityRef": "INT-ORDER-1", "notLegalCall": "true"}
    got = await sup.post("/v1/recordings", data=form, headers={"Idempotency-Key": str(uuid4())},
                         files={"file": ("acted.wav", wav.read_bytes(), "audio/wav")})
    if not check("M1 upload accepted", got.status_code == 202, got.text):
        return ""
    call = str(got.json()["callId"])

    async def written() -> Any:
        status = (await sup.get(f"/v1/recordings/{call}/transcript/status")).json()
        return status if (status.get("transcription") or {}).get("status") in (
            "complete", "completed", "partial", "failed") else None

    status = await wait_for(90, written)
    text = (await sup.get(f"/v1/recordings/{call}/transcript")).json().get("text") or ""
    check("M1 transcribed by Gemini", "court" in text.lower(), text or status)
    whole = await sup.get(f"/v1/recordings/{call}/audio")
    part = await sup.get(f"/v1/recordings/{call}/audio", headers={"Range": "bytes=0-99"})
    check("M1 authorised playback, whole and range",
          (whole.status_code, part.status_code, len(part.content)) == (200, 206, 100)
          and whole.content == wav.read_bytes())
    async with httpx.AsyncClient(base_url=WEB) as nobody:
        refused = await nobody.get(f"/v1/recordings/{call}/audio")
    check("M1 playback refused without sign-in", refused.status_code == 401, refused.status_code)
    intact = (await sup.get(f"/v1/recordings/{call}/integrity")).json()
    check("M1 integrity", intact.get("intact") is True)
    return call


async def live(mon: httpx.AsyncClient, inmate: Any, outside: Any, private: bool) -> str:
    kind = "private" if private else "monitored"
    contacts = (await mon.get("/v1/live/contacts")).json()["contacts"]
    who = next(c for c in contacts if c["private"] is private)
    body = {"inmateId": who["inmateId"], "contactId": who["contactId"]}
    if not private:
        body["authorityRef"] = "INT-ORDER-1"
    got = await mon.post("/v1/live-sessions", json=body)
    if not check(f"M2 {kind} call opened", got.status_code == 201 and got.json()["monitored"] is not private,
                 got.text if got.status_code != 201 else ""):
        return ""
    call = str(got.json()["callId"])
    if private:
        refused = await mon.post(f"/v1/live-sessions/{call}/tokens", json={"role": "listener"})
        check("M8 no listener for a private call", refused.status_code >= 400, refused.text)
    for side, tab in (("inmate", inmate), ("outside", outside)):
        token = (await mon.post(f"/v1/live-sessions/{call}/tokens", json={"role": side})).json()["token"]
        await tab.open("about:blank")
        await tab.open(f"{API}/call#{token}")
        await tab.until(f"#notice [data-notice={kind}]", "")
        await tab.click("[data-do=join]")
    began = time.monotonic()
    for tab in (inmate, outside):
        await tab.until("#call-state", "Connected. You can talk.", 30)
    check(f"M2 {kind} call connected in two Chrome pages", True, f"{time.monotonic() - began:.1f}s")
    return call


async def main() -> None:
    cfg = Settings(_env_file=BACKEND / ".env")  # type: ignore[call-arg]
    assert cfg.migration_database_url.endswith("/vigilvoice_integration")
    owner = cfg.migration_database_url
    passwords = dict(line.split() for line in
                     (BACKEND / "var/integration/sign-in.txt").read_text().splitlines())
    folder = Path(tempfile.mkdtemp(prefix="vv-smoke-"))
    atexit.register(shutil.rmtree, folder, ignore_errors=True)  # two browser profiles, over 100 MB
    file_speech, one, two = await asyncio.gather(
        asyncio.to_thread(speech, folder, "file", "Samantha", THREAT),
        asyncio.to_thread(speech, folder, "one", "Samantha", THREAT),
        asyncio.to_thread(speech, folder, "two", "Daniel", ANSWER))
    check("M6 API and database ready", (await httpx.AsyncClient().get(f"{API}/v1/ready")).json() == {"ready": True})
    mon, sup, aud, adm = [await sign_in(s, passwords) for s in ("INT-MON", "INT-SUP", "INT-AUD", "INT-ADM")]
    check("M8 auditor and admin cannot read alerts",
          [(await c.get("/v1/alerts")).status_code for c in (aud, adm)] == [403, 403])
    forged = await mon.post("/v1/live/ws-tickets", headers={"origin": "https://evil.example"})
    check("M8 foreign origin refused", forged.status_code == 403, forged.status_code)
    header = await httpx.AsyncClient().get(f"{API}/v1/alerts", headers={"x-dev-officer": "INT-SUP"})
    check("M8 development header refused", header.status_code == 401, header.status_code)

    ticket = (await mon.post("/v1/live/ws-tickets")).json()["ticket"]
    heard: list[dict[str, Any]] = []
    cookie = "; ".join(f"{k}={v}" for k, v in mon.cookies.items())  # a browser sends it: the feed ends with this session
    feed = await connect("ws://localhost:3010/v1/live/events", origin=WEB,  # type: ignore[arg-type]
                         additional_headers={"Cookie": cookie})
    await feed.send(json.dumps({"type": "auth", "ticket": ticket}))

    async def listen() -> None:
        async for raw in feed:
            heard.append(json.loads(raw))

    listening = asyncio.create_task(listen())
    program = installed()[0]
    async with Browser(program, folder / "a", one) as a, Browser(program, folder / "b", two) as b:
        desk, inmate, outside = await a.tab(), await a.tab(), await b.tab()
        await desk.open(f"{WEB}/login")
        await desk.until("h2", "Officer sign-in")
        await desk.type("#staff", "INT-SUP")
        await desk.type("#password", passwords["INT-SUP"])
        await desk.click("form button[type=submit]")
        await desk.until("body", "Command centre")  # the menu is folded in a narrow window
        check("M5 dashboard sign-in in Chrome", True)
        uploading = asyncio.create_task(upload(sup, file_speech))
        call = await live(mon, inmate, outside, private=False)

        async def lines() -> Any:
            found = (await mon.get(f"/v1/live-sessions/{call}/transcript")).json().get("segments", [])
            return found if {s["channel"] for s in found} == {"inmate", "outside"} else None

        spoken = await wait_for(45, lines)
        check("M2 live lines from both sides (Gemini)", spoken,
              [(s["channel"], s["text"]) for s in spoken or []][:4])

        async def alert_of(which: str) -> Any:
            return (await mon.get("/v1/alerts", params={"callId": which})).json()["alerts"]

        found = await wait_for(45, lambda: alert_of(call))
        check("M3 and M4 a live finding became an alert", found,
              [(x["category"], x["severity"], x["status"]) for x in found or []])
        await desk.open(f"{WEB}/alerts")
        if found:
            await desk.until("main", "hreat", 15)
        check("M5 the dashboard shows the alert", found)
        check("M5 live events reached the feed", any("alert" in str(e.get("type")) for e in heard),
              sorted({str(e.get("type")) for e in heard}))
        ended = await mon.post(f"/v1/live-sessions/{call}/end")
        check("M2 officer ends the call", ended.status_code == 200, ended.status_code)

        async def recorded() -> Any:
            return (await mon.get(f"/v1/live-sessions/{call}")).json().get("recorded")

        check("M2 recording stored", await wait_for(30, recorded))
        audio = await mon.get(f"/v1/recordings/{call}/audio")
        check("M2 the recording plays", audio.status_code == 200 and audio.content[:4] == b"RIFF", len(audio.content))
        uploaded = await uploading
        first = await wait_for(200, lambda: alert_of(uploaded)) if uploaded else None
        check("M3 and M4 a finding in the upload became an alert", first,
              [(x["category"], x["severity"]) for x in first or []])

        lawyer = await live(mon, inmate, outside, private=True)
        await asyncio.sleep(6)  # both voices are speaking
        await mon.post(f"/v1/live-sessions/{lawyer}/end")
        await asyncio.sleep(3)
        left = {t: (await query(owner, f"SELECT count(*) FROM {t} WHERE call_id = :c", c=lawyer))[0][0]
                for t in ("transcripts", "detections", "alerts", "live_tracks", "transcription_streams")}
        left["audio"] = (await query(owner, "SELECT count(audio_key) FROM calls WHERE id = :c", c=lawyer))[0][0]
        check("M8 the private call left no content", lawyer and not any(left.values()), left)
        problems = [p for tab in (desk, inmate, outside) for p in tab.problems
                    if "401" not in p and "favicon.ico" not in p]  # as tests/test_browser_call.py
        check("no errors in any page", not problems, problems)

    alert = (found or first or [None])[0]
    if alert:
        path = f"/v1/alerts/{alert['alertId']}"
        early = await mon.post(f"{path}/dismiss", json={"reason": "Smoke test"})
        check("M4 no decision before review", early.status_code >= 400, early.json().get("code"))
        steps = [await mon.post(f"{path}/acknowledge"), await mon.post(f"{path}/start-review"),
                 await mon.get(f"{path}/evidence")]
        check("M4 acknowledge, review, evidence", [s.status_code for s in steps] == [200] * 3,
              [s.status_code for s in steps])
        made = await mon.post("/v1/incidents", json={"title": "Smoke test", "description": "Synthetic speech.",
                                                     "alertIds": [alert["alertId"]]})
        incident = made.json().get("incidentId")
        done = await mon.post(f"{path}/resolve", json={"assessment": "confirmed", "reason": "Synthetic test."})
        closing = [await sup.post(f"/v1/incidents/{incident}/status", json={"status": s, "reason": "Smoke test"})
                   for s in ("in_progress", "resolved", "closed")]
        check("M4 incident opened, alert resolved, incident closed",
              (made.status_code, done.status_code, *[c.status_code for c in closing]) == (201, 200, 200, 200, 200))
        history = (await mon.get(f"{path}/history")).json()["history"]
        check("M4 alert history", len(history) >= 4, [h["action"] for h in history])
    today = date.today().isoformat()
    report = await sup.get("/v1/dashboard/reports", params={"from": today, "to": today})
    summary = await sup.get("/v1/dashboard/summary")
    csv = await sup.post("/v1/dashboard/reports/export", json={"from": today, "to": today, "kind": "alerts"})
    check("M5 summary, report and CSV", [r.status_code for r in (summary, report, csv)] == [200] * 3,
          [r.status_code for r in (summary, report, csv)])
    health = (await sup.get("/v1/dashboard/health")).json()
    print("      health", json.dumps(health)[:600])
    log = await aud.get("/v1/dashboard/audit")
    check("M8 audit viewer says that migration 0012 is missing (expected)", log.status_code >= 400, log.text)
    rows = await query(owner, "SELECT action, count(*) FROM audit_log GROUP BY 1 ORDER BY 1")
    check("M8 audit entries written", len(rows) > 10, f"{len(rows)} kinds, {sum(r[1] for r in rows)} entries")
    began = time.monotonic()
    await mon.post("/v1/auth/logout")
    try:
        await asyncio.wait_for(listening, 20)
    except (TimeoutError, ConnectionClosed):
        pass
    check("M8 sign-out ends the live feed", feed.close_code == 1008, f"code {feed.close_code} after {time.monotonic() - began:.1f}s")
    check("M8 sign-out ends the session", (await mon.get("/v1/auth/me")).status_code == 401)
    failed = [name for ok, name in results if not ok]
    print(f"\n{len(results) - len(failed)} passed, {len(failed)} failed", failed or "")
    raise SystemExit(bool(failed))


asyncio.run(main())
