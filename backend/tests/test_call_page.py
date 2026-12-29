"""The browser call page's server side, with real officer sign-in and FAKE LiveKit.

The app runs as in production: no development header, a Secure session cookie. The
page itself, in real browsers with real LiveKit audio, is in test_browser_call.py.
"""

import asyncio
import functools
import hashlib
import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from livekit import api as livekit_api
from pydantic import SecretStr
from starlette.websockets import WebSocketDisconnect

from conftest import DEV, Database, query
from test_live import (SECRET, FakeRooms, Worker, audit_actions, live_cfg, make_worker, person,
                       rooms, until, worker)
from vigilvoice.api import create_app
from vigilvoice.call_page import WEB, headers
from vigilvoice.config import Settings
from vigilvoice.livekit_service import AGENT, room_token
from vigilvoice.passwords import hash_password

__all__ = ["live_cfg", "make_worker", "rooms", "worker"]  # fixtures used by name
PASSWORD = "a long test passphrase"
SITE = "https://vigilvoice.test"
CLIENT_SHA256 = "d82d9d2075fd0b0dfb28d3f00f2e6149932f2f04289f00c29f0bbb18cc246eac"


hashed = functools.cache(hash_password)  # slow on purpose, so once is enough here


def give_passwords(db: Database) -> None:
    query(db.owner, "INSERT INTO officer_credentials(officer_id, password_hash) "
          "SELECT id, :h FROM officers", h=hashed(PASSWORD))


@pytest.fixture
def production(live_cfg: Settings, db: Database) -> Settings:
    give_passwords(db)
    return live_cfg.model_copy(update={"app_env": "production", "dev_auth": False,
                                       "dashboard_origin": "", "party_left_s": 0.5,
                                       "contact_policy_ref": "TEST-POLICY"})


class Site:
    """The running service, and a browser for each person who uses it."""

    def __init__(self, running: TestClient) -> None:
        self.running = running

    def browser(self, staff: str | None = None) -> TestClient:
        c = TestClient(self.running.app, base_url=SITE)
        c.portal = self.running.portal  # the event loop the service runs on
        if staff:
            answer = c.post("/v1/auth/login", json={"staffNo": staff, "password": PASSWORD},
                            headers={"origin": SITE})
            assert answer.status_code == 200 and "Secure" in answer.headers["set-cookie"]
        return c


@pytest.fixture
def site(production: Settings, rooms: FakeRooms, worker: Worker) -> Iterator[Site]:
    with TestClient(create_app(production, rooms=rooms), base_url=SITE) as running:
        yield Site(running)


def opened(officer: TestClient, body: dict[str, str]) -> str:
    answer = officer.post("/v1/live-sessions", json=body, headers={"origin": SITE})
    assert answer.status_code == 201, answer.text
    call_id: str = answer.json()["callId"]
    return call_id


def link(officer: TestClient, call_id: str, side: str) -> dict[str, str]:
    """What the page puts after the # in a party's link, as a request header."""
    answer = officer.post(f"/v1/live-sessions/{call_id}/tokens", json={"role": side},
                          headers={"origin": SITE})
    assert answer.status_code == 200, answer.text
    return {"authorization": f"Bearer {answer.json()['token']}"}


# ---- Who may do what, with real sign-in ----

def requests_for(call_id: str) -> list[tuple[str, str, Any]]:
    """Every live endpoint an officer uses."""
    one = f"/v1/live-sessions/{call_id}"
    return [("GET", one, None), ("GET", f"{one}/events", None), ("GET", f"{one}/transcript", None),
            ("POST", f"{one}/tokens", {"role": "inmate"}),
            ("POST", f"{one}/tokens", {"role": "outside"}),
            ("POST", f"{one}/tokens", {"role": "listener"}),
            ("POST", f"{one}/notice", {"side": "inmate"}), ("POST", f"{one}/end", None),
            ("GET", f"/v1/recordings/{call_id}/audio", None),
            ("GET", f"/v1/recordings/{call_id}/integrity", None)]


GENERAL: list[tuple[str, str, Any]] = [
    ("GET", "/v1/live-sessions", None), ("GET", "/v1/live/contacts", None),
    ("GET", "/v1/live/health", None), ("POST", "/v1/live/ws-tickets", None),
    ("POST", "/v1/live-sessions", {"inmateId": str(uuid4()), "contactId": str(uuid4())})]


def test_nothing_live_opens_without_a_real_session(site: Site, db: Database) -> None:
    call_id = opened(site.browser("MON-A"), person(db))
    for who in ({}, DEV, {"cookie": "vv_session=guess"}, {"authorization": "Bearer guess"}):
        stranger = site.browser()
        for method, path, body in requests_for(call_id) + GENERAL:
            answer = stranger.request(method, path, json=body, headers=who)
            assert answer.status_code == 401, (method, path, who, answer.text)


def test_other_roles_are_refused_everywhere(site: Site, db: Database) -> None:
    call_id = opened(site.browser("MON-A"), person(db))
    for staff in ("AUD-A", "ADM-A"):
        officer = site.browser(staff)
        for method, path, body in requests_for(call_id) + GENERAL:
            answer = officer.request(method, path, json=body, headers={"origin": SITE})
            assert answer.status_code == 403, (staff, method, path, answer.text)


def test_another_prisons_officer_cannot_see_or_touch_a_call(site: Site, db: Database,
                                                            rooms: FakeRooms) -> None:
    ours, theirs = site.browser("MON-A"), site.browser("MON-B")
    body = person(db)
    call_id = opened(ours, body)
    for method, path, sent in requests_for(call_id):
        answer = theirs.request(method, path, json=sent, headers={"origin": SITE})
        assert answer.status_code == 404, (method, path, answer.text)
    assert theirs.get("/v1/live-sessions").json()["sessions"] == []
    assert theirs.get("/v1/live/contacts").json()["contacts"] == []
    # Nor start a call for this prison's inmate.
    assert theirs.post("/v1/live-sessions", json=body,
                       headers={"origin": SITE}).status_code == 404
    # Nothing changed.
    still = ours.get(f"/v1/live-sessions/{call_id}").json()
    assert still["status"] == "waiting" and still["notice"] == {"inmate": None, "outside": None}
    assert call_id in rooms.rooms
    assert "live_token_issued" not in audit_actions(db)


@contextmanager
def feed(officer: TestClient, origin: str) -> Iterator[Any]:
    ticket = officer.post("/v1/live/ws-tickets", headers={"origin": SITE}).json()["ticket"]
    with officer.websocket_connect("wss://vigilvoice.test/v1/live/events?after=0",
                                   headers={"origin": origin}) as socket:
        socket.send_json({"type": "auth", "ticket": ticket})
        yield socket


def test_the_pages_own_feed_opens_and_keeps_to_its_prison(site: Site, db: Database) -> None:
    ours, theirs = site.browser("MON-A"), site.browser("MON-B")
    mine = opened(ours, person(db))
    other = opened(theirs, person(db, "prison-b"))
    with feed(ours, SITE) as socket:  # DASHBOARD_ORIGIN is not set: the page's own origin
        assert until(socket, "session.started")["callId"] == mine
    with feed(theirs, SITE) as socket:
        assert until(socket, "session.started")["callId"] == other  # and not ours, before it
    with pytest.raises(WebSocketDisconnect) as refused:
        with feed(ours, "https://evil.example") as socket:
            socket.receive_json()
    assert refused.value.code == 1008


def test_signing_out_or_being_switched_off_stops_everything(site: Site, db: Database) -> None:
    officer = site.browser("MON-A")
    call_id = opened(officer, person(db))
    copy = dict(officer.cookies)
    officer.post("/v1/auth/logout", headers={"origin": SITE})
    thief = site.browser()
    thief.cookies.update(copy)
    assert thief.get(f"/v1/live-sessions/{call_id}").status_code == 401

    second = site.browser("SUP-A")
    assert second.get(f"/v1/live-sessions/{call_id}").status_code == 200
    query(db.owner, "UPDATE officers SET active = false WHERE staff_no = 'SUP-A'")
    try:
        answer = second.post(f"/v1/live-sessions/{call_id}/tokens", json={"role": "inmate"},
                             headers={"origin": SITE})
        assert answer.status_code == 401
    finally:
        query(db.owner, "UPDATE officers SET active = true WHERE staff_no = 'SUP-A'")


# ---- Links for the two parties ----

def test_a_signed_in_officer_gives_out_short_narrow_links(site: Site, db: Database,
                                                          production: Settings) -> None:
    officer = site.browser("MON-A")
    call_id = opened(officer, person(db))
    for side in ("inmate", "outside"):
        token = link(officer, call_id, side)["authorization"].removeprefix("Bearer ")
        claims = livekit_api.TokenVerifier("testkey", SECRET).verify(token)
        assert claims.identity == side and claims.video and claims.video.room == call_id
        assert claims.video.can_publish_sources == ["microphone"]
        assert claims.video.can_publish_data is False and not claims.video.room_admin
        assert SECRET not in token
    # Another site cannot use the officer's cookie to get one.
    for who in ({"origin": "https://evil.example"},
                {"origin": SITE, "sec-fetch-site": "cross-site"}):
        assert officer.post(f"/v1/live-sessions/{call_id}/tokens", json={"role": "inmate"},
                            headers=who).status_code == 403
    issued = query(db.owner, "SELECT o.staff_no, a.detail->>'role', a.object FROM audit_log a "
                   "JOIN officers o ON o.id::text = a.actor WHERE a.action='live_token_issued' "
                   "ORDER BY a.seq")
    assert [tuple(r) for r in issued] == [("MON-A", "inmate", f"call:{call_id}"),
                                          ("MON-A", "outside", f"call:{call_id}")]


def test_a_device_accepts_the_notice_for_its_own_side_only(site: Site, db: Database) -> None:
    officer, device = site.browser("MON-A"), site.browser()
    call_id = opened(officer, person(db))
    inmate, outside = (link(officer, call_id, side) for side in ("inmate", "outside"))
    seen = device.get("/v1/device/call", headers=inmate)
    assert seen.headers["cache-control"] == "no-store"
    body = seen.json()
    assert 0 < body.pop("secondsLeft") <= 30 * 60
    assert body == {"callId": call_id, "side": "inmate", "monitored": True, "recorder": AGENT,
                    "url": "ws://127.0.0.1:7880"}

    assert device.post("/v1/device/notice-ack", headers=inmate).status_code == 204
    state = officer.get(f"/v1/live-sessions/{call_id}").json()
    assert state["notice"]["inmate"] and state["notice"]["outside"] is None
    assert state["status"] == "waiting"  # one side is not enough
    assert device.post("/v1/device/notice-ack", headers=inmate).status_code == 204  # repeated
    assert device.post("/v1/device/notice-ack", headers=outside).status_code == 204
    assert officer.get(f"/v1/live-sessions/{call_id}").json()["status"] == "ready"
    rows = query(db.owner, "SELECT actor, detail->>'side' FROM audit_log "
                 "WHERE action = 'live_notice_recorded' ORDER BY seq")
    assert [tuple(r) for r in rows] == [("device:inmate", "inmate"), ("device:outside", "outside")]


def test_a_device_needs_its_own_unspoiled_token(site: Site, db: Database, production: Settings,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    officer = site.browser("MON-A")
    call_id = opened(officer, person(db))
    good = link(officer, call_id, "inmate")["authorization"].removeprefix("Bearer ")
    listener = room_token(production, call_id, "officer-1", publish=False, hidden=True)
    ingest = room_token(production, call_id, AGENT, publish=False)
    other_key = production.model_copy(update={"livekit_api_secret": SecretStr("y" * 40)})
    forged = room_token(other_key, call_id, "inmate", publish=True)
    head, payload, signature = good.split(".")
    swapped = room_token(production, str(uuid4()), "inmate", publish=True).split(".")[1]
    monkeypatch.setattr("vigilvoice.livekit_service.TOKEN_TTL", timedelta(seconds=-1))
    expired = room_token(production, call_id, "inmate", publish=True)
    for value in ("", "guess", listener, ingest, forged, expired, f"{head}.{payload}.",
                  f"{head}.{swapped}.{signature}"):
        for method, path in (("GET", "/v1/device/call"), ("POST", "/v1/device/notice-ack")):
            answer = site.browser().request(method, path,
                                            headers={"authorization": f"Bearer {value}"})
            assert answer.status_code == 401, (value[:20], answer.text)
    # The officer's own session opens nothing here, so a device cannot use it by mistake.
    assert officer.get("/v1/device/call").status_code == 401
    assert query(db.owner, "SELECT notice_inmate_at FROM live_sessions") == [(None,)]


def test_a_device_link_ends_with_the_call_and_survives_a_return(
        site: Site, db: Database, rooms: FakeRooms, worker: Worker) -> None:
    officer, device = site.browser("MON-A"), site.browser()
    call_id = opened(officer, person(db))
    links = {side: link(officer, call_id, side) for side in ("inmate", "outside")}
    for each in links.values():
        assert device.post("/v1/device/notice-ack", headers=each).status_code == 204
    rooms.rooms[call_id] = {"inmate", "outside"}
    worker.tick(2)
    assert officer.get(f"/v1/live-sessions/{call_id}").json()["status"] == "active"
    again = link(officer, call_id, "inmate")  # their page crashed: a new link, same call
    assert device.post("/v1/device/notice-ack", headers=again).status_code == 204

    officer.post(f"/v1/live-sessions/{call_id}/end", headers={"origin": SITE})
    for method, path in (("GET", "/v1/device/call"), ("POST", "/v1/device/notice-ack")):
        answer = device.request(method, path, headers=again)
        assert (answer.status_code, answer.json()["detail"]) == (409, "This call has ended.")
    worker.tick()
    assert device.get("/v1/device/call", headers=again).status_code == 409


def test_a_private_call_has_no_notice_to_accept(site: Site, db: Database) -> None:
    officer, device = site.browser("MON-A"), site.browser()
    call_id = opened(officer, person(db, privileged=True))
    held = link(officer, call_id, "outside")
    body = device.get("/v1/device/call", headers=held).json()
    assert body["monitored"] is False and body["recorder"] is None
    assert device.post("/v1/device/notice-ack", headers=held).status_code == 409


def test_no_notice_is_accepted_while_nothing_can_capture_the_call(
        site: Site, db: Database) -> None:
    officer, device = site.browser("MON-A"), site.browser()
    call_id = opened(officer, person(db))
    held = link(officer, call_id, "inmate")
    query(db.owner, "UPDATE live_workers SET heartbeat_at = now() - interval '1 hour'")
    answer = device.post("/v1/device/notice-ack", headers=held)
    assert (answer.status_code, answer.json()["code"]) == (503, "no_worker")


def test_contacts_are_verified_ones_of_this_prison(site: Site, db: Database) -> None:
    mine, lawyer = person(db), person(db, privileged=True)
    person(db, verified=False)
    person(db, "prison-b")
    query(db.owner, "UPDATE approved_contacts SET phone_e164 = '+919812345678' WHERE id = :c",
          c=mine["contactId"])
    answer = site.browser("MON-A").get("/v1/live/contacts")
    assert answer.headers["cache-control"] == "no-store" and "98123" not in answer.text
    found = {c["contactId"]: c for c in answer.json()["contacts"]}
    assert set(found) == {mine["contactId"], lawyer["contactId"]}
    assert found[mine["contactId"]]["phoneEnd"] == "5678"
    assert found[mine["contactId"]]["private"] is False
    assert found[lawyer["contactId"]]["private"] is True
    assert audit_actions(db).count("live_contacts_viewed") == 1


# ---- A party leaves ----

@pytest.mark.parametrize("privileged", [False, True], ids=["monitored", "private"])
def test_a_call_ends_when_a_party_does_not_come_back(
        site: Site, db: Database, rooms: FakeRooms, production: Settings, privileged: bool,
        worker: Worker) -> None:
    worker.sup.cfg = production  # half a second to come back
    officer = site.browser("MON-A")
    call_id = opened(officer, person(db, privileged=privileged))
    if not privileged:
        for side in ("inmate", "outside"):
            officer.post(f"/v1/live-sessions/{call_id}/notice", json={"side": side},
                         headers={"origin": SITE})
    rooms.rooms[call_id] = {"inmate", "outside"}
    worker.tick(2)

    rooms.rooms[call_id] = {"inmate"}
    worker.tick()  # just left
    rooms.rooms[call_id] = {"inmate", "outside"}
    worker.do(asyncio.sleep(0.7))
    worker.tick()  # back again before the next look: the call goes on
    assert officer.get(f"/v1/live-sessions/{call_id}").json()["endReason"] is None

    rooms.rooms[call_id] = {"outside"}
    worker.tick()
    assert call_id in rooms.rooms
    worker.do(asyncio.sleep(0.7))
    worker.tick(2)
    state = officer.get(f"/v1/live-sessions/{call_id}").json()
    assert (state["status"], state["endReason"], state["failure"]) == ("ended", "party_left", None)
    assert call_id not in rooms.rooms and not worker.sup.running
    # The inmate may call again at once.
    [(inmate, contact)] = query(db.owner, "SELECT inmate_id, contact_id FROM calls")
    opened(officer, {"inmateId": str(inmate), "contactId": str(contact), "authorityRef": "O-2"})


def test_a_party_who_hangs_up_before_the_other_joins_ends_the_call(
        site: Site, db: Database, rooms: FakeRooms, production: Settings, worker: Worker) -> None:
    worker.sup.cfg = production
    officer = site.browser("MON-A")
    call_id = opened(officer, person(db))
    worker.do(asyncio.sleep(0.7))
    worker.tick()  # nobody has come yet: waiting is not leaving
    assert officer.get(f"/v1/live-sessions/{call_id}").json()["status"] == "waiting"
    rooms.rooms[call_id] = {"inmate"}
    worker.tick()
    rooms.rooms[call_id] = set()
    worker.tick()
    worker.do(asyncio.sleep(0.7))
    worker.tick()
    state = officer.get(f"/v1/live-sessions/{call_id}").json()
    assert (state["status"], state["endReason"]) == ("ended", "party_left")
    assert state["captureStartedAt"] is None and call_id not in rooms.rooms


# ---- The page's files ----

def test_the_page_loads_only_its_own_files_and_reaches_only_livekit(site: Site) -> None:
    page = site.browser().get("/call")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    policy = page.headers["content-security-policy"]
    assert "default-src 'none'" in policy and "script-src 'self';" in policy
    assert "connect-src 'self' ws://127.0.0.1:7880 http://127.0.0.1:7880;" in policy
    assert "frame-ancestors 'none'" in policy and "unsafe" not in policy and "*" not in policy
    assert page.headers["referrer-policy"] == "no-referrer"
    assert "microphone=(self)" in page.headers["permissions-policy"]
    assert "connect-src 'self' wss://lk.example https://lk.example;" in headers(
        "wss://lk.example")["Content-Security-Policy"]

    # The policy would block these, so none may be there.
    assert not re.search(r"<script(?![^>]*\bsrc=)|<style|\son\w+=|\sstyle=|javascript:",
                         page.text)
    paths = re.findall(r'(?:src|href)="([^"]*)"', page.text)
    assert len(paths) == 4 and all(p.startswith("/call/") for p in paths)
    for path in paths:
        assert site.browser().get(path).status_code == 200
    for bad in ("/call/README.md", "/call/..%2fconfig.py", "/call/call.html", "/call/.env"):
        assert site.browser().get(bad).status_code == 404

    script = site.browser().get("/call/call.js").text
    for never in ("innerHTML", "localStorage", "sessionStorage", "console.", "eval("):
        assert never not in script, never


def test_every_text_of_the_page_is_in_all_languages() -> None:
    source = (WEB / "call-words.js").read_text("utf-8").split("const WORDS = ")[1]
    table = json.loads(re.sub(r",\s*\};\s*$", "}", re.sub(r"^\s*//.*$", "", source, flags=re.M)))
    page, script = ((WEB / name).read_text("utf-8") for name in ("call.html", "call.js"))
    shown = {" ".join(x.split()) for x in re.findall(r"<[^>]*\sdata-t(?:\s[^>]*)?>([^<]+)<", page)}
    code = re.sub(r"/\*.*?\*/|(?<!:)//[^\n]*", "", script, flags=re.S)
    shown |= {x for x in re.findall(r'"([A-Z][^"]* [^"]*|Joined|Left|Ended|Inmate)"', re.sub(r'" \+\s*"', "", code))
              if not x.startswith("Bearer")}
    api = "".join((WEB.parent / f"{name}.py").read_text("utf-8") for name in ("live_api", "device_api", "auth_api"))
    api = re.sub(r'""".*?"""', "", api, flags=re.S)
    shown |= {x for x in re.findall(r'"([A-Z][^"{]* [^"{]*\.)"', re.sub(r'"\s*\n\s*"', "", api))
              if "transcript" not in x and "cursor" not in x}
    assert len(shown) > 75 and sorted(shown - set(table)) == [], (len(shown), sorted(shown - set(table)))
    for english, (kn, hi) in table.items():
        assert re.search("[\u0c80-\u0cff]", kn) and not re.search("[\u0900-\u0963]", kn), english
        assert re.search("[\u0900-\u097f]", hi) and not re.search("[\u0c80-\u0cff]", hi), english
        slots = sorted(re.findall(r"\{\w+\}", english))
        assert slots == sorted(re.findall(r"\{\w+\}", kn)) == sorted(re.findall(r"\{\w+\}", hi)), english
        if re.search(r"\b(not|no|nothing|cannot)\b", english, re.I):
            assert "ಲ್ಲ" in kn or "ಬೇಡಿ" in kn, english
            assert re.search(r"नहीं|(^| )न |कोई", hi), english
    # The officer reads one wording on this page and in the dashboard.
    phrases = (WEB.parents[2] / "dashboard/src/lib/phrases.ts").read_text("utf-8")
    text = r'("(?:[^"\\]|\\.)*")'
    for found in re.findall(rf"^  {text}: \[{text}, {text}\],$", phrases, re.M):
        english, kn, hi = map(json.loads, found)
        assert table.get(english, [kn, hi]) == [kn, hi], english


def test_the_livekit_client_is_the_published_file() -> None:
    assert hashlib.sha256((WEB / "livekit-client.umd.js").read_bytes()).hexdigest() == CLIENT_SHA256
    assert CLIENT_SHA256 in (WEB / "README.md").read_text(encoding="utf-8")
    assert "Apache License" in (WEB / "livekit-client.LICENSE").read_text(encoding="utf-8")
