"""Module 08: which role may use which route, and that no prison reaches another's data.

Every route of the service is asked with real signed-in sessions, development sign-in off.
A new route fails the first test until someone writes down who may use it.
"""

from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from conftest import LOCAL, Database, query, run_sql
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from test_alerts import alert, second_monitor  # noqa: F401
from test_call_page import PASSWORD, give_passwords
from test_live import FakeRooms, live_cfg, person, rooms  # noqa: F401
from vigilvoice.api import create_app
from vigilvoice.config import Settings

STAFF = {"m": "MON-A", "s": "SUP-A", "a": "AUD-A", "x": "ADM-A"}
CONTENT = "ms"  # recordings, transcripts, findings, alerts, incidents and live calls
# Everything that is not content. m monitor, s supervisor, a auditor, x administrator.
SPECIAL = {
    "/v1/ready": "msax", "/v1/version": "msax", "/v1/auth/login": "msax", "/v1/auth/logout": "msax",
    "/v1/auth/me": "msax", "/v1/dashboard/me": "msax", "/v1/dashboard/summary": "msax",
    "/v1/dashboard/health": "msax", "/v1/dashboard/people": "msx",
    "/v1/dashboard/officers": "x", "/v1/dashboard/officers/{officer_id}/active": "x",
    "/v1/dashboard/settings": "sx", "/v1/dashboard/activity": "sa", "/v1/dashboard/audit": "a",
    "/v1/dashboard/reports": "sa", "/v1/dashboard/reports/export": "sa",
    "/v1/recordings/{call_id}/reprocess": "s",
    "POST /v1/code-words": "s", "/v1/code-words/{word_id}/update": "s",
    "/v1/device/call": "", "/v1/device/notice-ack": ""}  # a call's own token, no officer
AREAS = ("/v1/alerts", "/v1/calls/", "/v1/code-words", "/v1/dashboard/calls",
         "/v1/dashboard/search",
         "/v1/detections", "/v1/incidents", "/v1/live-sessions", "/v1/live/", "/v1/recordings")


def listed(app: FastAPI) -> list[tuple[str, str]]:
    return sorted((method.upper(), path) for path, methods in app.openapi()["paths"].items()
                  for method in methods)


@pytest.fixture
def running(live_cfg: Settings, rooms: FakeRooms,  # noqa: F811
            db: Database) -> Iterator[TestClient]:
    query(db.owner, "DELETE FROM officer_credentials")
    give_passwords(db)
    with TestClient(create_app(live_cfg.model_copy(update={"dev_auth": False}), rooms=rooms),
                    base_url=LOCAL, client=("127.0.0.1", 5000)) as c:
        yield c


def signed_in(running: TestClient, staff: str) -> TestClient:
    c = TestClient(running.app, base_url=LOCAL, client=("127.0.0.1", 5000))
    c.portal = running.portal
    assert c.post("/v1/auth/login", json={"staffNo": staff, "password": PASSWORD}
                  ).status_code == 200
    return c


def fill(path: str, **ids: str) -> str:
    for name in ("call_id", "alert_id", "incident_id", "detection_id", "officer_id",
                 "word_id"):
        path = path.replace("{" + name + "}", ids.get(name) or str(uuid4()))
    assert "{" not in path, path
    return path


def test_every_route_answers_only_the_roles_written_here(running: TestClient) -> None:
    routes = [r for r in listed(running.app) if r[1] != "/v1/auth/logout"]  # type: ignore[arg-type]
    assert len(routes) > 55
    for _, path in routes:
        assert path in SPECIAL or path.startswith(AREAS), f"who may use {path}?"
    for letter, staff in STAFF.items():
        officer = signed_in(running, staff)
        for method, path in routes:
            allowed = SPECIAL.get(f"{method} {path}", SPECIAL.get(path, CONTENT))
            status = officer.request(method, fill(path)).status_code
            if path.startswith("/v1/device/"):
                assert status == 401, (path, staff)
            elif letter in allowed:
                assert status not in (401, 403) and status != 500, (method, path, staff, status)
            else:
                assert status == 403, (method, path, staff, status)


def test_without_a_session_nothing_answers(running: TestClient) -> None:
    for headers in ({}, {"x-dev-officer": "ADM-A"}, {"cookie": "vv_session=guess"},
                    {"authorization": "Bearer guess"}):
        stranger = TestClient(running.app, base_url=LOCAL, client=("127.0.0.1", 5000))
        stranger.portal = running.portal
        for method, path in listed(running.app):  # type: ignore[arg-type]
            if path in ("/v1/ready", "/v1/version", "/v1/auth/login", "/v1/auth/logout"):
                continue
            status = stranger.request(method, fill(path), headers=headers).status_code
            assert status == 401, (method, path, headers, status)


# ---- Prisons ----

BODIES: dict[str, Any] = {
    "acknowledge": None, "start-review": None, "escalate": {"reason": "Checked it."},
    "dismiss": {"reason": "Checked it."}, "resolve": {"assessment": "confirmed",
                                                      "reason": "Checked it."},
    "notes": {"note": "Checked it."}, "review": {"outcome": "concern", "note": "Checked it."},
    "notice": {"side": "inmate"}, "tokens": {"role": "inmate"}, "end": None,
    "status": {"status": "investigating"}, "update": {"title": "Another title"},
    "reprocess": None, "/v1/code-words/{word_id}/update": {"active": False}}


@pytest.fixture
def theirs(cfg: Settings, db: Database, alert: str) -> dict[str, str]:  # noqa: F811
    """One of everything in prison A, made by the real worker and routes."""
    [(call, finding)] = query(db.owner, "SELECT call_id, detection_id FROM alerts")
    with TestClient(create_app(cfg), base_url=LOCAL, client=("127.0.0.1", 1)) as c:
        supervisor = {"x-dev-officer": "SUP-A"}
        assert c.post(f"/v1/alerts/{alert}/acknowledge", headers=supervisor).status_code == 200
        made = c.post("/v1/incidents", headers=supervisor, json={
            "title": "A threat", "description": "Invented for a test.", "alertIds": [alert]})
        assert made.status_code == 201, made.text
        word = c.post("/v1/code-words", headers=supervisor, json={
            "phrase": "mango box", "language": "en-IN", "meaning": "invented for a test"})
        assert word.status_code == 201, word.text
    who = person(db)
    query(db.owner, "ALTER TABLE calls DISABLE TRIGGER USER")  # as an upload would have left it
    query(db.owner, "UPDATE calls SET audio_key = 'originals/' || id, "
          "audio_sha256 = repeat('a', 64)")
    query(db.owner, "ALTER TABLE calls ENABLE TRIGGER USER")
    query(db.owner, "UPDATE calls SET inmate_id = :i, contact_id = :c", i=who["inmateId"],
          c=who["contactId"])
    return {"call_id": str(call), "alert_id": alert, "detection_id": str(finding),
            "incident_id": made.json()["incidentId"], "word_id": word.json()["codeWordId"]}


def test_a_foreign_record_answers_like_one_that_does_not_exist(
        running: TestClient, db: Database, theirs: dict[str, str]) -> None:
    """Same status and same words, so an answer does not even show that the record is there."""
    query(db.owner, "UPDATE officers SET role = 'supervisor' WHERE staff_no = 'MON-B'")
    try:
        other, checked = signed_in(running, "MON-B"), 0
        for method, path in listed(running.app):  # type: ignore[arg-type]
            if "{" not in path or "{officer_id}" in path:
                continue
            body = BODIES.get(path, BODIES.get(path.rsplit("/", 1)[-1]))
            real, invented = (other.request(method, fill(path, **ids), json=body)
                              for ids in (theirs, {}))
            assert real.status_code == invented.status_code, (method, path, real.text)
            assert real.json() == invented.json(), (method, path)
            assert real.status_code in (404, 422), (method, path, real.status_code)
            checked += real.status_code == 404
        assert checked >= 20
        for path in ("/v1/alerts", "/v1/incidents", "/v1/detections", "/v1/live-sessions",
                     "/v1/live/contacts", "/v1/dashboard/calls", "/v1/dashboard/people",
                     "/v1/dashboard/activity", "/v1/dashboard/summary",
                     "/v1/dashboard/search?q=legs",
                     "/v1/dashboard/reports?from=2026-06-01&to=2027-05-01"):
            answer = other.get(path)
            if answer.status_code == 422:
                raise AssertionError((path, answer.text))
            assert answer.status_code == 200, (path, answer.text)
            assert not any(i in answer.text for i in theirs.values()), path
            assert "break his legs" not in answer.text
    finally:
        query(db.owner, "UPDATE officers SET role = 'monitor' WHERE staff_no = 'MON-B'")


# No prison in them, or a reason that they are not divided (each one is explained in 08 docs).
SHARED_TABLES = {"alembic_version", "officers", "audit_log", "live_workers", "ws_tickets",
                 "officer_sessions", "officer_credentials", "worker_heartbeats"}


def test_the_database_itself_divides_the_prisons(db: Database, theirs: dict[str, str]) -> None:
    tables = {r[0]: r[1] for r in query(
        db.owner, "SELECT relname, relrowsecurity FROM pg_class "
        "WHERE relnamespace='public'::regnamespace AND relkind='r'")}
    undivided = {t for t, on in tables.items() if not on}
    assert undivided <= SHARED_TABLES, undivided - SHARED_TABLES

    async def seen(engine: AsyncEngine) -> dict[str, dict[str, int]]:
        counts: dict[str, dict[str, int]] = {}
        for prison in ("prison-a", "prison-b", ""):
            async with engine.begin() as c:
                await c.execute(text("SELECT set_config('app.prison_id', :p, true)"),
                                {"p": prison})
                counts[prison] = {t: (await c.execute(text(f"SELECT count(*) FROM {t}"))
                                      ).scalar_one()
                                  for t in ("calls", "transcripts", "transcript_segments",
                                            "detections", "alerts", "incidents", "inmates",
                                            "approved_contacts", "alert_history",
                                            "code_words", "code_word_history")}
        return counts

    counts = run_sql(db.api, seen)
    assert all(n > 0 for n in counts["prison-a"].values()), counts["prison-a"]
    assert not any(counts["prison-b"].values()) and not any(counts[""].values())
