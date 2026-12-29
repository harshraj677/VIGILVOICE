"""Module 08: a call is monitored only if that is certainly allowed.

LiveKit and the audio are FAKE here; the gate, database, worker and watchdog are real.
test_m08_crash.py repeats the important parts with a real LiveKit.
"""

import asyncio
import importlib.util
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from conftest import DEV, ROOT, Database, query, send
from fastapi.testclient import TestClient
from sqlalchemy import Connection
from sqlalchemy.ext.asyncio import AsyncEngine

from conftest import run_sql
from test_call_page import Site, production, site  # noqa: F401
from test_live import (FakeRooms, Worker, api, audit_actions, capturing, failures, get,  # noqa: F401
                       live_cfg, make_worker, person, post, ready, rooms, start, state, watch,
                       worker)
from vigilvoice import authorization, live_worker
from vigilvoice.config import Settings
from vigilvoice.models import ApprovedContact

SITE_HEADERS = {"origin": "https://vigilvoice.test"}
CONTENT_TABLES = ("transcripts", "transcript_segments", "live_partials", "detections",
                  "detection_jobs", "alerts", "transcription_streams", "live_tracks")


def change(db: Database, body: dict[str, str], sql: str, **values: Any) -> None:
    query(db.owner, f"UPDATE approved_contacts SET {sql} WHERE id = :id", id=body["contactId"],
          **values)


# ---- The rule ----

@pytest.mark.parametrize(("relation", "phone", "privileged", "reason"), [
    ("brother", "+919800000001", False, "ordinary"),
    ("mother-in-law", "+919800000001", False, "ordinary"),
    ("sister (invented)", "+919800000001", False, "ordinary"),
    ("anything", "+919800000001", True, "privileged"),
    ("brother", "+919800000001", None, "privileged"),  # not known is not permission
    ("  ", "+919800000001", False, "classification_missing"),
    ("Lawyer", "+919800000001", False, "classification_conflict"),
    ("defence ADVOCATE", "+919800000001", False, "classification_conflict"),
    ("legal aid (DLSA)", "+919800000001", False, "classification_conflict"),
    ("वकील", "+919800000001", False, "classification_conflict"),
    ("ವಕೀಲರು", "+919800000001", False, "classification_conflict"),
    ("cousin", "+91 98111-11111", False, "classification_conflict"),
    ("cousin", "098111 11111", False, "classification_conflict")])
def test_the_rule(relation: str, phone: str, privileged: bool | None, reason: str) -> None:
    contact = ApprovedContact(relation=relation, phone_e164=phone, privileged=privileged)
    decision = authorization.classify(contact, {authorization.digits("+919811111111")})
    assert (decision.reason, decision.monitored) == (reason, reason == "ordinary")


# ---- A private call, from its start to its end ----

@pytest.mark.parametrize("why", ["privileged", "legal_word", "number_of_a_lawyer"])
def test_a_private_call_connects_and_leaves_no_content(
        api: TestClient, db: Database, rooms: FakeRooms, worker: Worker,  # noqa: F811
        live_cfg: Settings, why: str) -> None:  # noqa: F811
    body = person(db, privileged=why == "privileged")
    if why == "legal_word":
        change(db, body, "relation = 'advocate'")
    if why == "number_of_a_lawyer":
        lawyer = person(db, privileged=True)
        change(db, body, "phone_e164 = (SELECT phone_e164 FROM approved_contacts WHERE id=:o)",
               o=lawyer["contactId"])
    [listed] = [c for p in api.get("/v1/live/contacts", headers=DEV).json()["contacts"]
                for c in [p] if c["contactId"] == body["contactId"]]
    assert listed["private"] is True
    made = start(api, body)
    assert made.status_code == 201 and made.json()["monitored"] is False  # it is not prevented
    assert made.json()["classification"] == (
        "privileged" if why == "privileged" else "classification_conflict")
    sid = made.json()["sessionId"]
    for side in ("inmate", "outside"):
        assert post(api, sid, "tokens", {"role": side}).status_code == 200
    rooms.rooms[sid] = {"inmate", "outside"}
    worker.tick(4)
    watch(live_cfg, rooms)
    assert UUID(sid) not in worker.sup.running  # the worker never joined
    assert post(api, sid, "tokens", {"role": "listener"}).status_code == 403
    assert post(api, sid, "notice", {"side": "inmate"}).status_code == 409
    for path in (f"/v1/live-sessions/{sid}/transcript", f"/v1/recordings/{sid}/audio",
                 f"/v1/recordings/{sid}/transcript"):
        assert api.get(path, headers=DEV).status_code == 404, path
    assert post(api, sid, "end").status_code == 200
    worker.tick(2)
    for table in CONTENT_TABLES:
        assert query(db.owner, f"SELECT count(*) FROM {table}") == [(0,)], table
    assert query(db.owner, "SELECT monitored, audio_key, status FROM calls") == [
        (False, None, "complete")]
    originals = live_cfg.audio_storage_path / "originals"
    assert not originals.exists() or not any(originals.iterdir())
    types = {r[0] for r in query(db.owner, "SELECT type FROM live_events")}
    assert not {t for t in types if t.startswith("transcript.")}
    [reason] = query(db.owner, "SELECT detail->>'reason' FROM audit_log "
                     "WHERE action='live_session_created'")[0]
    assert reason == made.json()["classification"]


def test_an_unverified_contact_is_not_connected(api: TestClient, db: Database,  # noqa: F811
                                                worker: Worker) -> None:  # noqa: F811
    for privileged in (True, False):
        answer = start(api, person(db, privileged=privileged, verified=False))
        assert answer.json()["code"] == "contact_not_verified" and answer.status_code == 422
    assert query(db.owner, "SELECT count(*) FROM calls") == [(0,)]


# ---- Something changes while the call is open ----

@pytest.mark.parametrize("sql", ["privileged = true", "relation = 'lawyer'",
                                 "verified_at = NULL"])
def test_a_change_before_the_notice_stops_the_call(
        api: TestClient, db: Database, worker: Worker, rooms: FakeRooms,  # noqa: F811
        live_cfg: Settings, sql: str) -> None:  # noqa: F811
    body = person(db)
    sid = start(api, body).json()["sessionId"]
    assert post(api, sid, "notice", {"side": "inmate"}).status_code == 200
    change(db, body, sql)
    assert post(api, sid, "notice", {"side": "outside"}).status_code == 409
    rooms.rooms[sid] = {"inmate", "outside"}
    worker.tick(2)
    assert UUID(sid) not in worker.sup.running and state(api, sid)["monitoring"] == "failed"
    watch(live_cfg, rooms)
    assert sid not in rooms.rooms and failures(db) == ["authorization_withdrawn"]


def test_a_change_during_the_call_ends_it(api: TestClient, db: Database,  # noqa: F811
                                          rooms: FakeRooms, worker: Worker,  # noqa: F811
                                          live_cfg: Settings) -> None:  # noqa: F811
    sid = capturing(api, db, rooms, worker)
    assert UUID(sid) in worker.sup.running
    watch(live_cfg, rooms)
    assert state(api, sid)["status"] == "active"  # nothing changed: it goes on
    query(db.owner, "UPDATE approved_contacts SET privileged = true")
    watch(live_cfg, rooms)
    assert sid not in rooms.rooms and state(api, sid)["failure"] == "authorization_withdrawn"
    worker.tick(3)
    assert UUID(sid) not in worker.sup.running
    assert state(api, sid)["status"] == "ended"


def test_a_check_that_fails_ends_monitoring(api: TestClient, db: Database,  # noqa: F811
                                            rooms: FakeRooms, worker: Worker,  # noqa: F811
                                            live_cfg: Settings,  # noqa: F811
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    sid = capturing(api, db, rooms, worker)

    async def broken(*_: Any) -> None:
        raise OSError("no answer")

    monkeypatch.setattr(authorization, "withdrawn", broken)
    watch(live_cfg, rooms)
    assert sid not in rooms.rooms and failures(db) == ["authorization_unchecked"]


def test_a_failed_check_at_the_start_opens_nothing(api: TestClient, db: Database,  # noqa: F811
                                                   worker: Worker,  # noqa: F811
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    async def broken(*_: Any) -> None:
        raise OSError("no answer")

    monkeypatch.setattr(authorization, "privileged_numbers", broken)
    assert start(api, person(db)).status_code == 503
    assert query(db.owner, "SELECT count(*) FROM calls") == [(0,)]


# ---- One party is gone, and the other goes on talking ----

def test_who_is_still_on_the_line(live_cfg: Settings, monkeypatch: pytest.MonkeyPatch  # noqa: F811
                                  ) -> None:
    """Packets are counted, as LiveKit makes up silence for an app that died."""
    now, sent, muted = [100.0], {"inmate": 0}, [False]
    monkeypatch.setattr(live_worker, "monotonic", lambda: now[0])

    async def fake_packets(track: Any) -> int:
        if track == "broken":
            raise RuntimeError("no statistics")
        return sent["inmate"]

    monkeypatch.setattr(live_worker, "packets", fake_packets)
    monkeypatch.setattr(live_worker, "PACKETS_EVERY_S", 0.001)

    async def go() -> None:
        ingest = live_worker.Ingest.__new__(live_worker.Ingest)
        ingest.cfg, ingest._arrived = live_cfg, {}
        ingest.room = SimpleNamespace(remote_participants={})  # type: ignore[assignment]
        ingest._muted = lambda side: muted[0]  # type: ignore[method-assign]

        counting = asyncio.create_task(ingest._count("track", "inmate"))  # type: ignore[arg-type]

        async def later(seconds: float, talking: bool) -> bool:
            for _ in range(int(seconds * 2)):
                now[0] += 0.5
                sent["inmate"] += talking
                await asyncio.sleep(0.005)
            return ingest._alone("outside")

        assert ingest._alone("outside")  # nobody has come yet
        ingest.room.remote_participants["inmate"] = None  # type: ignore[index]
        assert not ingest._alone("outside")  # there, and not speaking yet
        assert not await later(10, talking=True)
        assert not await later(2, talking=False)  # a short dropout belongs to the call
        assert await later(4, talking=False)
        assert not await later(1, talking=True)  # back again
        muted[0] = True
        assert not await later(10, talking=False)
        muted[0] = False
        assert not ingest._alone("outside")  # nothing is lost when the sound comes back
        counting.cancel()
        counting = asyncio.create_task(ingest._count("broken", "inmate"))  # type: ignore[arg-type]
        assert await later(5, talking=False)  # not known: not kept
        counting.cancel()

    asyncio.run(go())


# ---- Production needs an approved rule for classifying contacts ----

def test_production_monitors_nothing_without_an_approved_rule(
        site: Site, db: Database) -> None:  # noqa: F811
    officer = site.browser("MON-A")
    settings = site.running.app.state.settings  # type: ignore[attr-defined]
    settings.contact_policy_ref = " "
    refused = officer.post("/v1/live-sessions", json=person(db), headers={"origin": str(
        officer.base_url).rstrip("/")})
    assert (refused.status_code, refused.json()["code"]) == (503, "no_contact_policy")
    private = officer.post("/v1/live-sessions", json=person(db, privileged=True), headers={
        "origin": str(officer.base_url).rstrip("/")})
    assert private.status_code == 201 and private.json()["monitored"] is False
    assert "live_session_refused" in audit_actions(db)


# ---- The proposed register of orders (proposals/monitoring_authority.py) ----

def proposal() -> ModuleType:
    path: Path = ROOT / "proposals" / "monitoring_authority.py"
    spec = importlib.util.spec_from_file_location("monitoring_authority", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def step(db: Database, name: str) -> None:
    def work(connection: Connection) -> None:
        with Operations.context(MigrationContext.configure(connection)):
            getattr(proposal(), name)()

    async def go(engine: AsyncEngine) -> None:
        async with engine.begin() as c:
            await c.run_sync(work)

    run_sql(db.owner, go)


@pytest.fixture
def register(db: Database) -> Iterator[Callable[..., None]]:
    step(db, "upgrade")

    def order(reference: str, prison: str = "prison-a", start: str = "-1 day",
              end: str | None = None) -> None:
        query(db.owner, "INSERT INTO monitoring_authorities(prison_id, reference, valid_from, "
              "valid_until, recorded_by) VALUES (:p, :r, now() + CAST(:s AS text)::interval, "
              "now() + CAST(:e AS text)::interval, 'test')", p=prison, r=reference, s=start, e=end)

    try:
        yield order
    finally:
        query(db.owner, "DELETE FROM monitoring_authorities")
        step(db, "downgrade")


def test_an_order_must_be_registered_current_and_of_this_prison(
        api: TestClient, db: Database, worker: Worker,  # noqa: F811
        register: Callable[..., None]) -> None:
    register("ORDER-OLD", start="-9 days", end="-1 day")
    register("ORDER-NEXT", start="1 day")
    register("ORDER-B", prison="prison-b")
    register("ORDER-1")
    for reference, code in (("", "no_authority"), ("ORDER-X", "authority_unknown"),
                            ("ORDER-B", "authority_unknown"), ("ORDER-OLD", "authority_expired"),
                            ("ORDER-NEXT", "authority_expired")):
        answer = start(api, person(db) | {"authorityRef": reference})
        assert (answer.status_code, answer.json()["code"]) == (422, code)
    upload = send(api, data={"authorityRef": "ORDER-X", "notLegalCall": "true"})
    assert (upload.status_code, upload.json()["code"]) == (422, "authority_unknown")
    assert query(db.owner, "SELECT count(*) FROM calls") == [(0,)]
    assert start(api, person(db) | {"authorityRef": " order-1 "}).status_code == 201


def test_revoking_an_order_ends_its_open_call(
        api: TestClient, db: Database, rooms: FakeRooms, worker: Worker,  # noqa: F811
        live_cfg: Settings, register: Callable[..., None]) -> None:  # noqa: F811
    register("ORDER-1")
    sid = capturing(api, db, rooms, worker)
    watch(live_cfg, rooms)
    assert state(api, sid)["status"] == "active"
    query(db.owner, "UPDATE monitoring_authorities SET revoked_at = now()")
    watch(live_cfg, rooms)
    assert sid not in rooms.rooms and failures(db) == ["authorization_withdrawn"]
    again = start(api, person(db)).json()
    assert again["code"] == "authority_revoked", query(
        db.owner, "SELECT worker_id, heartbeat_at, stopped_at, clock_timestamp() FROM live_workers")


def test_the_database_refuses_a_monitored_call_to_a_lawyer(
        db: Database, register: Callable[..., None]) -> None:
    insert = ("INSERT INTO calls(source, prison_id, authority_ref, monitored, started_at, status,"
              " inmate_id, contact_id) VALUES ('live','prison-a','O',:m,now(),'live',:i,:c)")
    for body in (person(db, privileged=True), person(db, verified=False)):
        ids = {"i": body["inmateId"], "c": body["contactId"]}
        with pytest.raises(Exception, match="may not be monitored"):
            query(db.owner, insert, m=True, **ids)
        query(db.owner, insert, m=False, **ids)
        with pytest.raises(Exception, match="may not be monitored"):
            query(db.owner, "UPDATE calls SET monitored = true WHERE contact_id = :c",
                  c=ids["c"])


def test_the_api_cannot_write_an_order_and_recorded_ones_are_kept(
        db: Database, register: Callable[..., None]) -> None:
    register("ORDER-1")
    for sql in ("INSERT INTO monitoring_authorities(prison_id,reference,valid_from,recorded_by) "
                "VALUES ('prison-a','MINE',now(),'x')",
                "UPDATE monitoring_authorities SET revoked_at = NULL"):
        with pytest.raises(Exception, match="permission denied"):
            query(db.api, sql)
    with pytest.raises(RuntimeError, match="recorded"):
        step(db, "downgrade")
