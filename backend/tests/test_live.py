"""Live sessions against a real PostgreSQL, with FAKE LiveKit and FAKE audio.

FakeRooms stands in for the LiveKit server API and FakeIngest for the
server-side participant. Worker is the real supervisor and database code, ticked
by hand. Real LiveKit is in test_livekit_integration.py.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from typing import Any
from uuid import UUID, uuid4

import jwt
import pytest
from alembic import command
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.websockets import WebSocketDisconnect

from conftest import DEV, LOCAL, Database, make_database, query, run_sql
from vigilvoice.api import create_app
from vigilvoice.config import Settings
from vigilvoice.db import WORKER_ROLE, make_app_engine, make_sessions
from vigilvoice.db import API_ROLE
from vigilvoice.live import ApiLive, WorkerLive
from vigilvoice.live_pipeline import LiveResult, LiveStream
from vigilvoice.live_watch import check
from vigilvoice.live_worker import DatabaseSink, Supervisor
from vigilvoice.livekit_service import check_origin, check_url

SECRET = "test-secret-" + "x" * 32
B = {"x-dev-officer": "MON-B"}
ONE = "00000000-0000-0000-0000-000000000001"
CATALOG = """
SELECT 'column', table_name || '.' || column_name || ' ' || data_type
  FROM information_schema.columns WHERE table_schema='public'
UNION ALL SELECT 'grant', table_name || ' ' || grantee || ' ' || privilege_type
  FROM information_schema.role_table_grants WHERE table_schema='public'
UNION ALL SELECT 'colgrant', table_name || '.' || column_name || ' ' || grantee || ' '
  || privilege_type FROM information_schema.column_privileges WHERE table_schema='public'
UNION ALL SELECT 'policy', tablename || ' ' || policyname FROM pg_policies
UNION ALL SELECT 'rls', relname || ' ' || relrowsecurity FROM pg_class
  WHERE relnamespace='public'::regnamespace AND relkind='r'
ORDER BY 1, 2"""
WS = "ws://127.0.0.1/v1/live/events"
DASH = "http://localhost:3000"


class FakeRooms:
    def __init__(self) -> None:
        self.rooms: dict[str, set[str]] = {}
        self.broken = False

    def _check(self) -> None:
        if self.broken:
            raise OSError("no LiveKit")

    async def create(self, room: str) -> None:
        self._check()
        self.rooms[room] = set()

    async def delete(self, room: str) -> None:
        self._check()
        self.rooms.pop(room, None)

    async def identities(self, room: str) -> set[str] | None:
        self._check()
        return set(self.rooms[room]) if room in self.rooms else None

    async def close(self) -> None:
        pass


class FakeIngest:
    """Joins at once. `quiet` says how long a side has sent no audio."""

    def __init__(self, live: Any) -> None:
        self.live, self.stop = live, asyncio.Event()
        self.joined = self.recording_failed = False
        self.quiet: dict[str, float] = {}

    def silent(self, present: set[str]) -> dict[str, float]:
        return {side: self.quiet.get(side, 0) for side in present if side != "intruder"}

    async def run(self) -> None:
        self.joined = True
        await self.stop.wait()


class Broken(FakeIngest):
    async def run(self) -> None:
        self.joined = True
        raise OSError("lost")


class NeverJoins(FakeIngest):
    async def run(self) -> None:
        await self.stop.wait()


class FakeTranscriber:
    provider, model_name, ready = "fake", "fake-test", True

    async def open(self, call_id: str, side: str, start_ms: int) -> LiveStream:
        raise AssertionError("not used")


@pytest.fixture
def live_cfg(cfg: Settings) -> Settings:
    return cfg.model_copy(update={
        "livekit_url": "ws://127.0.0.1:7880", "livekit_api_key": "testkey",
        "livekit_api_secret": SecretStr(SECRET), "dashboard_origin": DASH,
        "worker_stale_s": 60, "watchdog_s": 3600})  # tests call the watchdog themselves


@pytest.fixture
def rooms() -> FakeRooms:
    return FakeRooms()


@pytest.fixture
def api(live_cfg: Settings, rooms: FakeRooms) -> Iterator[TestClient]:
    with TestClient(create_app(live_cfg, rooms=rooms), base_url=LOCAL,
                    client=("127.0.0.1", 5000)) as c:
        yield c


def person(db: Database, prison: str = "prison-a", privileged: bool = False,
           verified: bool = True) -> dict[str, str]:
    inmate, contact = str(uuid4()), str(uuid4())
    query(db.owner, "INSERT INTO inmates(id,prison_id,prisoner_no,name) VALUES (:i,:p,:n,'Test')",
          i=inmate, p=prison, n=inmate[:8])
    query(db.owner, "INSERT INTO approved_contacts(id,inmate_id,phone_e164,relation,privileged,"
          "verified_at) VALUES (:c,:i,:n,'test',:priv,"
          "CASE WHEN :v THEN now() END)", c=contact, i=inmate, priv=privileged, v=verified,
          n=f"+91{uuid4().int % 10**10:010}")  # a shared number counts as conflicting data
    return {"inmateId": inmate, "contactId": contact, "authorityRef": "ORDER-1"}


def start(api: TestClient, body: dict[str, str], headers: dict[str, str] = DEV) -> Any:
    return api.post("/v1/live-sessions", json=body, headers=headers)


def post(api: TestClient, sid: str, what: str, body: Any = None,
         headers: dict[str, str] = DEV) -> Any:
    return api.post(f"/v1/live-sessions/{sid}/{what}", json=body, headers=headers)


def get(api: TestClient, path: str, headers: dict[str, str] = DEV) -> Any:
    return api.get(f"/v1/live-sessions{path}", headers=headers)


def ready(api: TestClient, sid: str) -> None:
    for side in ("inmate", "outside"):
        assert post(api, sid, "notice", {"side": side}).status_code == 200


def audit_actions(db: Database) -> list[str]:
    return [r[0] for r in query(db.owner, "SELECT action FROM audit_log ORDER BY seq")]


def work(cfg: Settings, step: Callable[[WorkerLive], Awaitable[Any]]) -> Any:
    async def go() -> Any:
        engine = make_app_engine(cfg.worker_database_url, WORKER_ROLE)
        try:
            return await step(WorkerLive(make_sessions(engine)))
        finally:
            await engine.dispose()

    return asyncio.run(go())


def say(cfg: Settings, call_id: str, lines: list[tuple[str, int, str]]) -> None:
    """Store invented lines the way the worker would."""
    async def step(repo: WorkerLive) -> None:
        [live] = [s for s, _ in await repo.open_sessions() if str(s.call_id) == call_id]
        sink = DatabaseSink(repo, live.call_id, live.prison_id, FakeTranscriber())
        for side, at, words in lines:
            await sink.final(side, LiveResult(words, True, at, at + 500, "en"))

    work(cfg, step)


class Worker:
    """One worker process, on its own event loop."""

    def __init__(self, cfg: Settings, rooms: FakeRooms, ingest: Any = FakeIngest) -> None:
        self.loop = asyncio.new_event_loop()
        self.engine = make_app_engine(cfg.worker_database_url, WORKER_ROLE)
        self.repo = WorkerLive(make_sessions(self.engine))
        self.sup = Supervisor(cfg, self.repo, rooms, FakeTranscriber(), ingest=ingest)

    def do(self, work: Awaitable[Any]) -> Any:
        return self.loop.run_until_complete(work)

    def tick(self, times: int = 1) -> None:
        for _ in range(times):
            self.do(self.sup.tick())
            self.do(asyncio.sleep(0.01))  # let the ingest tasks run

    def ingest(self, sid: str) -> FakeIngest:
        found: FakeIngest = self.sup.running[UUID(sid)][0]
        return found

    def crash(self) -> None:
        """Gone without a word: nothing more is written."""
        for _, task in self.sup.running.values():
            task.cancel()
        self.do(asyncio.sleep(0.01))
        self.sup.running.clear()

    def close(self) -> None:
        self.crash()
        self.do(self.engine.dispose())
        self.loop.close()


@pytest.fixture
def make_worker(live_cfg: Settings, rooms: FakeRooms, db: Database
                ) -> Iterator[Callable[..., Worker]]:
    query(db.owner, "DELETE FROM live_workers")
    query(db.owner, "DELETE FROM ws_tickets")
    made: list[Worker] = []

    def make(ingest: Any = FakeIngest) -> Worker:
        made.append(Worker(live_cfg, rooms, ingest))
        return made[-1]

    yield make
    for worker in made:
        worker.close()


@pytest.fixture
def worker(make_worker: Callable[..., Worker]) -> Worker:
    """A live worker: its heartbeat lets monitored calls be opened."""
    w = make_worker()
    w.tick()
    return w


def watch(cfg: Settings, rooms: FakeRooms) -> None:
    async def go() -> None:
        engine = make_app_engine(cfg.database_url, API_ROLE)
        try:
            await check(cfg, ApiLive(make_sessions(engine)), rooms)
        finally:
            await engine.dispose()

    asyncio.run(go())


def stale(db: Database) -> None:
    query(db.owner, "UPDATE live_workers SET heartbeat_at = now() - interval '1 hour'")


def capturing(api: TestClient, db: Database, rooms: FakeRooms, worker: Worker) -> str:
    """A monitored call with both parties connected and audio being received."""
    sid: str = start(api, person(db)).json()["sessionId"]
    ready(api, sid)
    rooms.rooms[sid] = {"inmate", "outside"}
    worker.tick(2)
    return sid


def state(api: TestClient, sid: str) -> dict[str, Any]:
    body: dict[str, Any] = get(api, f"/{sid}").json()
    return body


def failures(db: Database) -> list[str]:
    return [r[0] for r in query(db.owner, "SELECT detail->>'code' FROM audit_log "
                                "WHERE action='live_capture_failed' ORDER BY seq")]


# Creating

def test_a_monitored_call_waits_for_the_notice(api: TestClient, db: Database,
                                               rooms: FakeRooms,
        worker: Worker) -> None:
    response = start(api, person(db))
    assert response.status_code == 201 and response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["status"] == "waiting" and body["monitored"] and body["sessionId"] in rooms.rooms
    assert body["monitoring"] == "pending" and body["failure"] is None
    assert query(db.owner, "SELECT source, status, monitored, authority_ref FROM calls") == [
        ("live", "live", True, "ORDER-1")]
    assert "live_session_created" in audit_actions(db)


def test_a_privileged_call_is_private_and_needs_no_worker(api: TestClient, db: Database,
                                                          make_worker: Any) -> None:
    body = person(db, privileged=True)
    del body["authorityRef"]
    created = start(api, body).json()
    sid = created["sessionId"]
    assert not created["monitored"] and created["status"] == "ready"
    assert created["monitoring"] == "private"
    assert post(api, sid, "tokens", {"role": "inmate"}).status_code == 200
    assert post(api, sid, "tokens", {"role": "listener"}).status_code == 403
    assert post(api, sid, "notice", {"side": "inmate"}).status_code == 409
    assert get(api, f"/{sid}/transcript").status_code == 404
    assert post(api, sid, "end").json()["status"] == "ended"
    assert query(db.owner, "SELECT status, authority_ref FROM calls") == [("complete", None)]


@pytest.mark.parametrize("change,status,code", [
    ({"inmateId": str(uuid4())}, 404, "unknown_inmate"),
    ({"contactId": str(uuid4())}, 422, "not_a_contact"),
    ({"authorityRef": "  "}, 422, "no_authority")])
def test_the_gate_refuses_and_audits(api: TestClient, db: Database, rooms: FakeRooms,
                                     change: dict[str, str], status: int, code: str,
                                     worker: Worker) -> None:
    response = start(api, person(db) | change)
    assert (response.status_code, response.json()["code"]) == (status, code)
    assert not rooms.rooms and query(db.owner, "SELECT 1 FROM calls") == []
    assert audit_actions(db) == ["live_session_refused"]


def test_unverified_contact_and_other_prison(api: TestClient, db: Database,
        worker: Worker) -> None:
    assert start(api, person(db, verified=False)).json()["code"] == "contact_not_verified"
    assert start(api, person(db, prison="prison-b")).status_code == 404


def test_one_open_call_per_inmate(api: TestClient, db: Database, rooms: FakeRooms,
        worker: Worker) -> None:
    body = person(db)
    first = start(api, body).json()["sessionId"]
    again = start(api, body)
    assert (again.status_code, again.json()["code"]) == (409, "already_in_call")
    assert list(rooms.rooms) == [first]  # the second room was removed
    post(api, first, "end")
    assert start(api, body).status_code == 201


def test_no_session_without_livekit(api: TestClient, db: Database, rooms: FakeRooms,
        worker: Worker) -> None:
    rooms.broken = True
    assert start(api, person(db)).status_code == 503
    assert query(db.owner, "SELECT 1 FROM calls") == []


@pytest.mark.parametrize("staff,status", [("AUD-A", 403), ("ADM-A", 403), ("OFF-A", 401),
                                          ("NOBODY", 401)])
def test_only_monitors_and_supervisors(api: TestClient, db: Database, staff: str,
                                       status: int) -> None:
    who = {"x-dev-officer": staff}
    assert start(api, person(db), who).status_code == status
    assert get(api, "", who).status_code == status


def test_another_prison_sees_nothing(api: TestClient, db: Database,
        worker: Worker) -> None:
    sid = start(api, person(db)).json()["sessionId"]
    assert get(api, f"/{sid}", B).status_code == 404
    assert get(api, f"/{sid}/events", B).status_code == 404
    assert get(api, f"/{sid}/transcript", B).status_code == 404
    assert post(api, sid, "tokens", {"role": "inmate"}, B).status_code == 404
    assert post(api, sid, "notice", {"side": "inmate"}, B).status_code == 404
    assert post(api, sid, "end", headers=B).status_code == 404
    assert get(api, "", B).json()["sessions"] == []


# Tokens and configuration

def claims(token: str) -> dict[str, Any]:
    decoded: dict[str, Any] = jwt.decode(token, SECRET, algorithms=["HS256"])
    return decoded


def test_tokens_are_short_and_narrow(api: TestClient, db: Database,
        worker: Worker) -> None:
    sid = start(api, person(db)).json()["sessionId"]
    answer = post(api, sid, "tokens", {"role": "outside"}).json()
    got = claims(answer["token"])
    assert got["sub"] == "outside" and got["exp"] - got["nbf"] <= 120
    assert got["video"]["room"] == sid and got["video"]["canPublishSources"] == ["microphone"]
    assert got["video"]["canPublishData"] is False and SECRET not in str(answer)

    assert post(api, sid, "tokens", {"role": "listener"}).status_code == 409  # no notice yet
    ready(api, sid)
    got = claims(post(api, sid, "tokens", {"role": "listener"}).json()["token"])
    assert got["video"]["canPublish"] is False and got["video"]["hidden"] is True
    assert got["sub"].startswith("officer-")
    post(api, sid, "end")
    assert post(api, sid, "tokens", {"role": "inmate"}).status_code == 409
    assert audit_actions(db).count("live_token_issued") == 2


def test_livekit_settings_are_required_and_safe(client: TestClient, db: Database,
                                                live_cfg: Settings) -> None:
    assert start(client, person(db)).status_code == 503  # nothing configured
    for url in ("ws://livekit.example.org", "http://127.0.0.1:7880"):
        with pytest.raises(RuntimeError):
            check_url(live_cfg.model_copy(update={"livekit_url": url}))
    check_url(live_cfg.model_copy(update={"livekit_url": "wss://livekit.example.org"}))


# Lifecycle

def test_notice_then_capture_then_transcript(api: TestClient, db: Database, rooms: FakeRooms,
                                             live_cfg: Settings, worker: Worker) -> None:
    sid = start(api, person(db)).json()["sessionId"]
    rooms.rooms[sid] = {"inmate", "outside"}
    worker.tick()
    assert not worker.sup.running  # no capture before the notice
    assert post(api, sid, "notice", {"side": "inmate"}).json()["status"] == "waiting"
    assert post(api, sid, "notice", {"side": "outside"}).json()["monitoring"] == "unmonitored"
    assert query(db.owner, "SELECT notice_played_at IS NOT NULL FROM calls") == [(True,)]

    worker.tick()
    assert len(worker.sup.running) == 1
    worker.tick()
    rooms.rooms[sid] = {"inmate"}
    worker.tick()
    rooms.rooms[sid] = {"inmate", "outside"}
    worker.tick()
    body = state(api, sid)
    assert (body["status"], body["monitoring"]) == ("active", "monitored")
    assert body["captureStartedAt"]
    assert {p["side"]: p["joins"] for p in body["participants"]} == {"inmate": 1, "outside": 2}

    say(live_cfg, sid, [("outside", 2000, "second"), ("inmate", 1000, "first")])
    live = get(api, f"/{sid}/transcript").json()
    assert live["status"] == "processing"
    assert [(g["channel"], g["text"]) for g in live["segments"]] == [
        ("outside", "second"), ("inmate", "first")]
    assert get(api, f"/{sid}/transcript?afterIndex=0").json()["segments"][0]["text"] == "first"

    assert post(api, sid, "end").json()["status"] == "ending"  # the worker flushes first
    assert sid not in rooms.rooms
    worker.tick()
    ended = state(api, sid)
    assert (ended["status"], ended["endReason"], ended["monitoring"]) == (
        "ended", "ended_by_officer", "ended")
    assert post(api, sid, "end").json()["status"] == "ended"  # repeating is safe
    done = api.get(f"/v1/recordings/{sid}/transcript", headers=DEV).json()
    assert done["status"] == "completed" and done["text"] == "first\nsecond"
    assert query(db.owner, "SELECT status, ended_at IS NOT NULL FROM calls") == [
        ("analysing", True)]
    for action in ("live_capture_started", "transcription_started", "live_session_ending",
                   "live_session_ended", "transcript_open"):
        assert action in audit_actions(db)
    assert failures(db) == []


def test_gaps_make_the_transcript_partial(api: TestClient, db: Database, rooms: FakeRooms,
                                          live_cfg: Settings, worker: Worker) -> None:
    sid = capturing(api, db, rooms, worker)
    say(live_cfg, sid, [("inmate", 0, "hello")])
    work(live_cfg, lambda repo: repo.add_gap(UUID(sid), "outside", 0, 900, "buffer_full"))
    post(api, sid, "end")
    worker.tick()
    assert query(db.owner, "SELECT status, gaps FROM transcripts") == [
        ("partial", [{"startMs": 0, "endMs": 900, "channel": "outside"}])]
    assert query(db.owner, "SELECT status FROM calls") == [("partial",)]


def test_ending_before_capture_fails_the_call(api: TestClient, db: Database,
                                              worker: Worker) -> None:
    sid = start(api, person(db)).json()["sessionId"]
    assert post(api, sid, "end").json()["status"] == "ended"
    assert query(db.owner, "SELECT status, failure_reason FROM calls") == [
        ("failed", "not_captured")]


def test_a_vanished_room_and_an_expired_call_are_closed(api: TestClient, db: Database,
                                                        rooms: FakeRooms,
                                                        worker: Worker) -> None:
    gone = start(api, person(db)).json()["sessionId"]
    old = start(api, person(db)).json()["sessionId"]
    query(db.owner, "UPDATE live_sessions SET created_at = now() - interval '1 minute'")
    query(db.owner, "UPDATE live_sessions SET expires_at = now() WHERE call_id = :c", c=old)
    del rooms.rooms[gone]
    worker.tick()
    assert state(api, gone)["endReason"] == "room_closed"
    assert state(api, old)["endReason"] == "expired" and old not in rooms.rooms


def test_expiry_needs_no_worker(api: TestClient, db: Database, rooms: FakeRooms,
                                live_cfg: Settings) -> None:
    sid = start(api, person(db, privileged=True)).json()["sessionId"]
    query(db.owner, "UPDATE live_sessions SET expires_at = now()")
    watch(live_cfg, rooms)
    assert (state(api, sid)["endReason"], sid in rooms.rooms) == ("expired", False)
    assert query(db.owner, "SELECT status FROM calls") == [("complete",)]


# Worker health and capture failure

def test_no_monitored_call_without_a_worker(api: TestClient, db: Database, rooms: FakeRooms,
                                            worker: Worker) -> None:
    assert get_health(api)["captureAvailable"]
    stale(db)
    assert not get_health(api)["captureAvailable"]
    response = start(api, person(db))
    assert (response.status_code, response.json()["code"]) == (503, "no_worker")
    assert not rooms.rooms and query(db.owner, "SELECT 1 FROM calls") == []
    assert "live_session_refused" in audit_actions(db)


def get_health(api: TestClient) -> dict[str, Any]:
    body: dict[str, Any] = api.get("/v1/live/health", headers=DEV).json()
    return body


def test_a_waiting_call_is_ended_when_the_worker_disappears(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,
        worker: Worker) -> None:
    sid = start(api, person(db)).json()["sessionId"]
    stale(db)
    assert state(api, sid)["monitoring"] == "unmonitored"  # before anything acts
    assert post(api, sid, "tokens", {"role": "inmate"}).status_code == 503
    watch(live_cfg, rooms)
    body = state(api, sid)
    assert (body["status"], body["monitoring"], body["failure"]) == (
        "ended", "failed", "no_worker")
    assert sid not in rooms.rooms and failures(db) == ["no_worker"]
    assert query(db.owner, "SELECT status, failure_reason FROM calls") == [("failed", "no_worker")]


def test_capture_that_never_starts(api: TestClient, db: Database, rooms: FakeRooms,
                                   live_cfg: Settings, worker: Worker) -> None:
    sid = start(api, person(db)).json()["sessionId"]
    ready(api, sid)
    watch(live_cfg, rooms)
    assert state(api, sid)["status"] == "ready"  # still within the time allowed
    query(db.owner, "UPDATE live_sessions SET notice_inmate_at = now() - interval '1 minute', "
          "notice_outside_at = now() - interval '1 minute'")
    watch(live_cfg, rooms)
    assert state(api, sid)["failure"] == "capture_not_started" and sid not in rooms.rooms


def test_a_crashed_worker_ends_its_call_once(api: TestClient, db: Database, rooms: FakeRooms,
                                             live_cfg: Settings, worker: Worker,
                                             make_worker: Any) -> None:
    sid = capturing(api, db, rooms, worker)
    query(db.owner, "UPDATE live_sessions SET capture_started_at = now() - interval '10 s'")
    say(live_cfg, sid, [("inmate", 0, "hello")])
    worker.crash()
    stale(db)
    watch(live_cfg, rooms)
    body = state(api, sid)
    assert (body["status"], body["failure"], body["monitoring"]) == (
        "ending", "worker_lost", "failed")
    assert sid not in rooms.rooms
    watch(live_cfg, rooms)  # reporting it again changes nothing
    assert work(live_cfg, lambda r: r.fail(UUID(sid), "no_audio")) is False
    assert failures(db) == ["worker_lost"]

    replacement = make_worker()
    replacement.tick()
    assert state(api, sid)["status"] == "ending"  # until the dead worker's lease runs out
    query(db.owner, "UPDATE live_sessions SET lease_until = now() - interval '1 second'")
    replacement.tick()
    body = state(api, sid)
    assert (body["status"], body["failure"]) == ("ended", "worker_lost")
    assert not replacement.sup.running
    events = get(api, f"/{sid}/events").json()["events"]
    assert [e["code"] for e in events if e["type"] == "session.error"] == ["worker_lost"]
    assert sum(e["type"] == "session.ended" for e in events) == 1
    assert {e["channel"] for e in events if e.get("reason") == "capture_failed"} == {
        "inmate", "outside"}
    assert query(db.owner, "SELECT status FROM transcripts") == [("partial",)]
    assert query(db.owner, "SELECT status FROM calls") == [("partial",)]


def test_another_worker_does_not_resume_a_dead_workers_call(
        api: TestClient, db: Database, rooms: FakeRooms, worker: Worker,
        make_worker: Any) -> None:
    sid = capturing(api, db, rooms, worker)
    other = make_worker()
    other.tick()
    assert state(api, sid)["status"] == "active" and not other.sup.running  # leased
    worker.crash()
    query(db.owner, "UPDATE live_sessions SET lease_until = now() - interval '1 second'")
    other.tick()
    body = state(api, sid)
    assert (body["status"], body["failure"]) == ("ended", "worker_lost")
    assert not other.sup.running and sid not in rooms.rooms


def test_a_closed_room_is_not_mistaken_for_a_lost_worker(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,
        worker: Worker) -> None:
    sid = capturing(api, db, rooms, worker)
    query(db.owner, "UPDATE live_sessions SET created_at = now() - interval '1 minute'")
    del rooms.rooms[sid]
    worker.tick()
    watch(live_cfg, rooms)
    worker.tick()
    body = state(api, sid)
    assert (body["status"], body["endReason"], body["failure"]) == ("ended", "room_closed", None)


def test_missing_audio_warns_then_ends_the_call(api: TestClient, db: Database,
                                                rooms: FakeRooms, worker: Worker) -> None:
    sid = capturing(api, db, rooms, worker)
    worker.ingest(sid).quiet = {"inmate": 5}
    worker.tick()
    body = state(api, sid)
    assert (body["monitoring"], body["missingAudio"]) == ("unmonitored", ["inmate"])
    worker.ingest(sid).quiet = {}
    worker.tick()
    assert state(api, sid)["monitoring"] == "monitored"
    worker.ingest(sid).quiet = {"outside": 16}
    worker.tick()
    body = state(api, sid)
    assert (body["status"], body["failure"]) == ("ended", "no_audio")
    assert sid not in rooms.rooms and failures(db) == ["no_audio"]


@pytest.mark.parametrize("ingest,code", [(Broken, "capture_lost"),
                                         (NeverJoins, "capture_start_failed")])
def test_capture_failure_ends_the_call(api: TestClient, db: Database, rooms: FakeRooms,
                                       live_cfg: Settings, make_worker: Any, ingest: Any,
                                       code: str) -> None:
    live_cfg.capture_start_s = 0.05
    w = make_worker(ingest)
    w.tick()
    sid = capturing(api, db, rooms, w)
    w.do(asyncio.sleep(0.1))
    w.tick(3)
    body = state(api, sid)
    assert (body["status"], body["failure"]) == ("ended", code)
    assert sid not in rooms.rooms and failures(db) == [code]


def test_stopping_a_worker_ends_its_calls(api: TestClient, db: Database, rooms: FakeRooms,
                                          worker: Worker) -> None:
    sid = capturing(api, db, rooms, worker)
    worker.do(worker.sup.shutdown())
    body = state(api, sid)
    assert (body["status"], body["failure"]) == ("ended", "worker_stopped")
    assert not get_health(api)["captureAvailable"]


def test_a_worker_cut_off_from_the_database_closes_its_rooms(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,
        worker: Worker, monkeypatch: pytest.MonkeyPatch) -> None:
    sid = capturing(api, db, rooms, worker)
    live_cfg.worker_stale_s, live_cfg.worker_heartbeat_s = 0.01, 0.01

    async def down(*_: Any) -> None:
        raise OSError("database gone")

    with monkeypatch.context() as m:
        m.setattr(worker.repo, "beat", down)

        async def a_while() -> None:
            task = asyncio.create_task(worker.sup._heartbeats())
            await asyncio.sleep(0.2)
            task.cancel()

        worker.do(a_while())
    assert sid not in rooms.rooms
    live_cfg.worker_stale_s = 60
    worker.tick()  # the database is back
    assert state(api, sid)["failure"] == "database_lost"


def test_a_room_that_cannot_be_closed_is_tried_again(
        api: TestClient, db: Database, rooms: FakeRooms, live_cfg: Settings,
        worker: Worker) -> None:
    sid = start(api, person(db)).json()["sessionId"]
    stale(db)
    rooms.broken = True
    watch(live_cfg, rooms)
    assert state(api, sid)["status"] == "ending" and sid in rooms.rooms
    rooms.broken = False
    watch(live_cfg, rooms)
    assert state(api, sid)["status"] == "ended" and sid not in rooms.rooms
    assert failures(db) == ["no_worker"]


def test_the_running_api_watches_by_itself(live_cfg: Settings, rooms: FakeRooms,
                                           db: Database, worker: Worker) -> None:
    cfg = live_cfg.model_copy(update={"watchdog_s": 0.1})
    with TestClient(create_app(cfg, rooms=rooms), base_url=LOCAL,
                    client=("127.0.0.1", 5000)) as c:
        sid = start(c, person(db)).json()["sessionId"]
        stale(db)
        for _ in range(100):
            if state(c, sid)["status"] == "ended":
                break
            time.sleep(0.1)
        assert state(c, sid)["failure"] == "no_worker"


def test_each_call_carries_only_its_own_people_and_state(
        api: TestClient, db: Database, rooms: FakeRooms, worker: Worker, live_cfg: Settings
        ) -> None:
    """What the dashboard shows of several calls at once."""
    a, b = (capturing(api, db, rooms, worker) for _ in range(2))
    c = start(api, person(db)).json()["sessionId"]  # nobody has joined
    rooms.rooms[a] = {"outside"}  # the inmate's phone hung up
    worker.tick(2)

    async def streams(repo: WorkerLive) -> None:
        await repo.open_stream(UUID(a), "inmate", "sarvam", "old", 0, 10**9)
        await repo.open_stream(UUID(a), "inmate", "google", "new", 0, 10**9)
        await repo.open_stream(UUID(b), "outside", "sarvam", "only", 0, 10**9)

    work(live_cfg, streams)
    helped = post(api, b, "help", {"eventId": str(uuid4())})
    assert helped.status_code == 201, helped.text

    rows = {s["sessionId"]: s for s in get(api, "").json()["sessions"]}
    assert set(rows) == {a, b, c}
    owners = {str(r[0]): (r[1], r[2][-4:]) for r in query(
        db.owner, "SELECT c.id, i.prisoner_no, p.phone_e164 FROM calls c "
        "JOIN inmates i ON i.id = c.inmate_id JOIN approved_contacts p ON p.id = c.contact_id")}
    for sid, row in rows.items():
        assert (row["inmate"]["prisonerNo"], row["contact"]["phoneEnding"]) == owners[sid]
        one = state(api, sid)
        assert all(one[k] == row[k] for k in ("inmate", "contact", "participants",
                                              "transcribedBy", "alerts"))
    connected = {sid: {p["side"]: p["connected"] for p in r["participants"]}
                 for sid, r in rows.items()}
    assert connected == {a: {"inmate": False, "outside": True},
                         b: {"inmate": True, "outside": True}, c: {}}
    assert [(t["side"], t["provider"], t["model"]) for t in rows[a]["transcribedBy"]] == [
        ("inmate", "google", "new")]  # the newest session of a side
    assert [t["model"] for t in rows[b]["transcribedBy"]] == ["only"]
    assert rows[c]["transcribedBy"] == []
    assert [rows[x]["alerts"]["pending"] for x in (a, b, c)] == [0, 1, 0]
    assert get(api, "", headers=B).json()["sessions"] == []  # another prison


def test_stand_ins_are_declared(live_cfg: Settings, rooms: FakeRooms, db: Database) -> None:
    for model, expected in (("gemini-3.5-flash-lite", False), ("stand-in-judge", True)):
        app = create_app(live_cfg.model_copy(update={"detection_model": model}), rooms=rooms)
        with TestClient(app, base_url=LOCAL, client=("127.0.0.1", 5000)) as one:
            assert one.get("/v1/live/health", headers=DEV).json()["standIns"] is expected


def test_history_is_paged(api: TestClient, db: Database,
        worker: Worker) -> None:
    ids = [start(api, person(db)).json()["sessionId"] for _ in range(3)]
    first = get(api, "?limit=2").json()
    assert [s["sessionId"] for s in first["sessions"]] == ids[::-1][:2]
    rest = api.get("/v1/live-sessions", headers=DEV,
                   params={"limit": 2, "cursor": first["nextCursor"]}).json()
    assert [s["sessionId"] for s in rest["sessions"]] == ids[:1] and rest["nextCursor"] is None
    assert get(api, "?cursor=nonsense").status_code == 422


# The database itself

LIVE_TABLES = ("live_sessions", "live_participants", "live_tracks", "live_events",
               "live_partials")


def test_row_level_security_and_grants(api: TestClient, db: Database,
                                       worker: Worker) -> None:
    sid = start(api, person(db)).json()["sessionId"]

    async def as_api(engine: AsyncEngine, prison: str, sql: str) -> int:
        async with engine.begin() as c:
            await c.execute(text("SELECT set_config('app.prison_id', :p, true)"), {"p": prison})
            return int((await c.execute(text(sql))).scalar_one())

    def count(table: str, prison: str) -> int:
        return run_sql(db.api, lambda e: as_api(e, prison, f"SELECT count(*) FROM {table}"))

    assert count("live_sessions", "prison-a") == 1 and count("live_events", "prison-a") == 1
    for table in (*LIVE_TABLES, "inmates", "approved_contacts"):
        assert count(table, "prison-b") == 0 and count(table, "") == 0
    for url, sql in [
        (db.api, "DELETE FROM live_sessions"), (db.api, "DELETE FROM live_events"),
        (db.api, "UPDATE live_events SET type='session.error'"),
        (db.api, "UPDATE live_sessions SET prison_id='prison-b'"),
        (db.api, "UPDATE live_sessions SET lease_owner='x'"),
        (db.worker, "DELETE FROM live_sessions"),
        (db.worker, "UPDATE live_sessions SET notice_inmate_at=now()"),
        (db.worker, "SELECT * FROM inmates"),
        (db.api, "INSERT INTO live_partials(call_id,channel,prison_id,start_ms,text) "
                 f"VALUES ('{sid}','inmate','prison-a',0,'forged')"),
        (db.api, "UPDATE live_partials SET text='forged'"),
        (db.api, "UPDATE live_workers SET heartbeat_at=now()"),
        (db.api, "INSERT INTO live_workers(worker_id) VALUES ('forged')"),
        (db.worker, "SELECT * FROM ws_tickets"),
        (db.worker, "SELECT live_open_prisons()")]:
        with pytest.raises(ProgrammingError, match="permission denied"):
            query(url, sql)
    def announce(prison: str, kind: str) -> None:
        run_sql(db.api, lambda e: as_api(
            e, prison, "INSERT INTO live_events(prison_id, call_id, type, payload) VALUES "
            f"('prison-a', '{sid}', '{kind}', '{{}}') RETURNING 1"))

    # Another prison cannot write here, and the API can never announce words.
    for prison, kind in [("prison-b", "session.error"), ("prison-a", "transcript.final"),
                         ("prison-a", "transcript.gap")]:
        with pytest.raises(ProgrammingError, match="row-level security"):
            announce(prison, kind)
    announce("prison-a", "session.error")
    assert query(db.api, "SELECT live_open_prisons()") == [("prison-a",)]


def test_interim_text_stays_in_its_prison(api: TestClient, db: Database, rooms: FakeRooms,
                                          live_cfg: Settings, worker: Worker) -> None:
    sid = capturing(api, db, rooms, worker)
    work(live_cfg, lambda r: r.partial(UUID(sid), "inmate", 0, "draft"))

    async def read(engine: AsyncEngine, prison: str) -> list[Any]:
        async with engine.begin() as c:
            await c.execute(text("SELECT set_config('app.prison_id', :p, true)"), {"p": prison})
            return list((await c.execute(text("SELECT text FROM live_partials"))).all())

    assert run_sql(db.api, lambda e: read(e, "prison-a")) == [("draft",)]
    assert run_sql(db.api, lambda e: read(e, "prison-b")) == []
    assert run_sql(db.api, lambda e: read(e, "")) == []
    # A final line replaces the interim one, and the end removes what is left.
    say(live_cfg, sid, [("inmate", 0, "final")])
    assert query(db.owner, "SELECT 1 FROM live_partials") == []
    work(live_cfg, lambda r: r.partial(UUID(sid), "outside", 0, "draft"))
    post(api, sid, "end")
    worker.tick()
    assert query(db.owner, "SELECT 1 FROM live_partials") == []
    assert query(db.owner, "SELECT relpersistence::text FROM pg_class "
                 "WHERE relname='live_partials'") == [("u",)]  # not in the write-ahead log


def test_migration_0005_reverses_but_not_over_a_failure() -> None:
    for scratch in make_database():
        command.upgrade(scratch.alembic(), "0004")
        before = query(scratch.owner, CATALOG)
        command.upgrade(scratch.alembic(), "0005")
        command.downgrade(scratch.alembic(), "0004")
        assert query(scratch.owner, CATALOG) == before
        command.upgrade(scratch.alembic(), "0005")
        one_session(scratch)
        query(scratch.owner, "UPDATE live_sessions SET failure_code='no_audio', failed_at=now()")
        with pytest.raises(Exception, match="failed or ending"):
            command.downgrade(scratch.alembic(), "0004")
        assert query(scratch.owner, "SELECT version_num FROM alembic_version") == [("0005",)]


def one_session(scratch: Database) -> None:
    query(scratch.owner, "INSERT INTO officers(id,staff_no,name,role,prison_id) "
          "VALUES (:o,'X','t','monitor','p')", o=ONE)
    query(scratch.owner, "INSERT INTO inmates(id,prison_id,prisoner_no,name) "
          "VALUES (:i,'p','1','t')", i=ONE)
    query(scratch.owner, "INSERT INTO calls(id,source,prison_id,inmate_id,monitored,"
          "authority_ref,started_at,status) VALUES (:c,'live','p',:c,true,'o',now(),'live')",
          c=ONE)
    query(scratch.owner, "INSERT INTO live_sessions(call_id,prison_id,inmate_id,created_by,"
          "expires_at) VALUES (:c,'p',:c,:c,now())", c=ONE)


def test_migration_0004_reverses_but_not_over_data() -> None:
    for scratch in make_database():
        command.upgrade(scratch.alembic(), "0003")
        before = query(scratch.owner, CATALOG)
        command.upgrade(scratch.alembic(), "0004")
        command.downgrade(scratch.alembic(), "0003")
        assert query(scratch.owner, CATALOG) == before
        command.upgrade(scratch.alembic(), "0004")
        one_session(scratch)
        with pytest.raises(Exception, match="there are live sessions"):
            command.downgrade(scratch.alembic(), "0003")
        assert query(scratch.owner, "SELECT count(*) FROM live_sessions") == [(1,)]


# WebSocket sign-in and feed

def until(socket: Any, kind: str) -> dict[str, Any]:
    for _ in range(80):
        message: dict[str, Any] = socket.receive_json()
        if message["type"] == kind:
            return message
    raise AssertionError(f"no {kind}")


def ticket(api: TestClient, headers: dict[str, str] = DEV) -> str:
    response = api.post("/v1/live/ws-tickets", headers=headers)
    assert response.status_code == 201 and response.headers["cache-control"] == "no-store"
    value: str = response.json()["ticket"]
    return value


@contextmanager
def feed(api: TestClient, headers: dict[str, str] = DEV, after: int | None = None,
         origin: str | None = DASH) -> Iterator[Any]:
    """As a browser: only an Origin header; the ticket is the first message."""
    url = WS if after is None else f"{WS}?after={after}"
    value = ticket(api, headers)
    with api.websocket_connect(url, headers={"origin": origin} if origin else {}) as socket:
        socket.send_json({"type": "auth", "ticket": value})
        yield socket


def refused_with(api: TestClient, first: Any, headers: dict[str, str] | None = None,
                 url: str = WS) -> int:
    with pytest.raises(WebSocketDisconnect) as refused:
        with api.websocket_connect(url, headers=headers or {"origin": DASH}) as socket:
            socket.send_text(first) if isinstance(first, str) else socket.send_json(first)
            socket.receive_json()
    return int(refused.value.code)


def test_the_feed_needs_a_good_ticket(api: TestClient, db: Database) -> None:
    good = ticket(api)
    assert refused_with(api, "not json") == 1008
    assert refused_with(api, {"type": "auth", "ticket": "guess"}) == 1008
    assert refused_with(api, {"type": "hello", "ticket": good}) == 1008
    assert refused_with(api, [good]) == 1008
    # A ticket in the URL and the development header sign nobody in.
    assert refused_with(api, {"type": "auth"}, {"origin": DASH, **DEV},
                        f"{WS}?ticket={good}") == 1008
    with api.websocket_connect(WS) as socket:  # not a browser: no Origin
        socket.send_json({"type": "auth", "ticket": good})
        until(socket, "hello")
    assert refused_with(api, {"type": "auth", "ticket": good}) == 1008  # used once
    assert query(db.owner, "SELECT 1 FROM ws_tickets") == []


def test_expired_tickets_and_changed_officers_are_refused(api: TestClient,
                                                          db: Database) -> None:
    old = ticket(api)
    assert query(db.owner, "SELECT expires_at - now() <= interval '30 seconds' "
                 "FROM ws_tickets") == [(True,)]
    query(db.owner, "UPDATE ws_tickets SET expires_at = now() - interval '1 second'")
    assert refused_with(api, {"type": "auth", "ticket": old}) == 1008
    held = ticket(api, {"x-dev-officer": "SUP-A"})
    query(db.owner, "UPDATE officers SET role='auditor' WHERE staff_no='SUP-A'")
    try:
        assert refused_with(api, {"type": "auth", "ticket": held}) == 1008
    finally:
        query(db.owner, "UPDATE officers SET role='supervisor' WHERE staff_no='SUP-A'")


def test_silence_and_a_foreign_origin_are_refused(api: TestClient,
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("vigilvoice.live_ws.AUTH_TIMEOUT_S", 0.2)
    with pytest.raises(WebSocketDisconnect) as silent:
        with api.websocket_connect(WS) as socket:
            socket.receive_json()
    assert silent.value.code == 1008
    good = ticket(api)
    for headers in ({"origin": "http://evil.example"}, {"x-forwarded-for": "10.0.0.1"}):
        assert refused_with(api, {"type": "auth", "ticket": good}, headers) == 1008


def test_tickets_need_a_permitted_officer_and_a_sign_in(api: TestClient, db: Database,
                                                        live_cfg: Settings,
                                                        rooms: FakeRooms) -> None:
    for staff, status in (("AUD-A", 403), ("ADM-A", 403), ("OFF-A", 401), ("", 401)):
        answer = api.post("/v1/live/ws-tickets", headers={"x-dev-officer": staff})
        assert answer.status_code == status
    production = live_cfg.model_copy(update={"app_env": "production", "dev_auth": False})
    with TestClient(create_app(production, rooms=rooms), base_url=LOCAL,
                    client=("127.0.0.1", 5000)) as c:
        assert c.post("/v1/live/ws-tickets", headers=DEV).status_code == 401


def test_a_connection_must_sign_in_again(live_cfg: Settings, rooms: FakeRooms,
                                         db: Database) -> None:
    cfg = live_cfg.model_copy(update={"ws_max_minutes": 0.005})
    with TestClient(create_app(cfg, rooms=rooms), base_url=LOCAL,
                    client=("127.0.0.1", 5000)) as c:
        with pytest.raises(WebSocketDisconnect) as closed:
            with feed(c) as socket:
                until(socket, "never")
        assert closed.value.code == 4001


def test_cors_allows_only_the_dashboard(api: TestClient) -> None:
    def preflight(origin: str) -> Any:
        return api.options("/v1/live/ws-tickets", headers={
            "origin": origin, "access-control-request-method": "POST",
            "access-control-request-headers": "x-dev-officer"})

    allowed = preflight(DASH)
    assert allowed.headers["access-control-allow-origin"] == DASH
    assert "access-control-allow-credentials" not in allowed.headers
    other = preflight("http://evil.example")
    assert other.status_code == 400 and "access-control-allow-origin" not in other.headers


def test_the_dashboard_origin_must_be_exact(live_cfg: Settings) -> None:
    for bad in ("*", "https://*.example.org", "http://dash.example.org", "https://a.example/x",
                "https://a.example/", "a.example", "https://u@a.example"):
        with pytest.raises(RuntimeError):
            check_origin(live_cfg.model_copy(update={"dashboard_origin": bad}))
    for good in ("", DASH, "https://dash.example.org:8443"):
        check_origin(live_cfg.model_copy(update={"dashboard_origin": good}))


def test_events_arrive_and_resume_after_reconnecting(api: TestClient, db: Database,
                                                     rooms: FakeRooms, live_cfg: Settings,
                                                     worker: Worker) -> None:
    with feed(api) as socket:
        start_at = until(socket, "hello")["eventId"]
        sid = start(api, person(db)).json()["sessionId"]
        first = until(socket, "session.started")
        assert first["callId"] == sid and first["eventId"] > start_at
    ready(api, sid)  # while disconnected

    with feed(api, after=first["eventId"]) as socket:
        until(socket, "hello")
        assert until(socket, "session.status_changed")["status"] == "ready"
        rooms.rooms[sid] = {"inmate"}
        worker.tick(2)
        assert until(socket, "session.participant_joined")["side"] == "inmate"
        work(live_cfg, lambda r: r.partial(UUID(sid), "inmate", 0, "draft"))
        assert until(socket, "transcript.partial")["text"] == "draft"
        work(live_cfg, lambda r: r.partial(UUID(sid), "inmate", 0, "draft two"))
        assert until(socket, "transcript.partial")["text"] == "draft two"
    with feed(api, after=first["eventId"]) as socket:  # the current draft comes again
        assert until(socket, "transcript.partial")["text"] == "draft two"
        say(live_cfg, sid, [("inmate", 0, "one"), ("inmate", 600, "two")])
        assert until(socket, "transcript.final")["text"] == "one"
        assert until(socket, "transcript.final")["text"] == "two"
        worker.ingest(sid).quiet = {"inmate": 99}
        worker.tick()
        assert until(socket, "session.error")["code"] == "no_audio"
        assert until(socket, "session.status_changed")["monitoring"] == "failed"
        ended = until(socket, "session.ended")
        assert (ended["reason"], ended["callStatus"]) == ("no_audio", "partial")
    assert audit_actions(db).count("transcript_open") == 2  # once per call and connection
    assert "live_events_subscribe" in audit_actions(db)
    assert query(db.owner, "SELECT 1 FROM live_events WHERE payload::text LIKE '%draft%' "
                 "OR payload::text LIKE '%two%'") == []  # words are not copied into events


def test_another_prison_receives_nothing(api: TestClient, db: Database, rooms: FakeRooms,
                                         live_cfg: Settings, worker: Worker) -> None:
    with feed(api, B) as other:
        until(other, "hello")
        sid = capturing(api, db, rooms, worker)
        work(live_cfg, lambda r: r.partial(UUID(sid), "inmate", 0, "draft"))
        say(live_cfg, sid, [("inmate", 0, "words")])
        work(live_cfg, lambda r: r.partial(UUID(sid), "outside", 0, "draft"))
        time.sleep(1)  # several polls
        own = start(api, person(db, prison="prison-b"), B).json()["sessionId"]
        message = other.receive_json()
        assert (message["type"], message["callId"]) == ("session.started", own)
    # Nor by replaying from the beginning.
    with feed(api, B, after=0) as replay:
        until(replay, "hello")
        assert replay.receive_json()["callId"] == own


def test_a_switched_off_officer_loses_the_feed(api: TestClient, db: Database,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("vigilvoice.live_ws.RECHECK_S", 0.2)
    try:
        with pytest.raises(WebSocketDisconnect) as closed:
            with feed(api, {"x-dev-officer": "SUP-A"}) as socket:
                until(socket, "hello")
                query(db.owner, "UPDATE officers SET active=false WHERE staff_no='SUP-A'")
                until(socket, "never")
        assert closed.value.code == 1008
    finally:
        query(db.owner, "UPDATE officers SET active=true WHERE staff_no='SUP-A'")
