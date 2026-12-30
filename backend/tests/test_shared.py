"""Module 6: what every module relies on. Sign-in, isolation, errors, health, start-up."""

import asyncio
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from alembic import command
from conftest import DEV, LOCAL, Database, make_database, query, send
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

import vigilvoice.db as db_module
from vigilvoice import audit, serve
from vigilvoice.api import create_app
from vigilvoice.check import api_problems, newest, notes, worker_problems
from vigilvoice.config import Settings
from vigilvoice.db import (API_ROLE, WORKER_ROLE, OldSchema, make_app_engine, make_engine,
                           make_sessions, transaction, verify)
from vigilvoice.dev import plan
from vigilvoice.heartbeat import beating, latest
from vigilvoice.models import AuditLog
from vigilvoice.verify_audit import verify_chain
from vigilvoice.worker import run

OPEN = {"/v1/ready", "/v1/version", "/v1/auth/login", "/v1/auth/logout"}  # need no officer
OTHER = {"x-dev-officer": "MON-B"}


def routes(client: TestClient) -> list[tuple[str, str]]:
    paths = client.get("/openapi.json").json()["paths"]
    return [(method.upper(), path) for path, methods in paths.items() for method in methods]


def ask(client: TestClient, method: str, path: str, headers: dict[str, str] | None = None) -> Any:
    for name in ("call_id", "alert_id", "incident_id", "detection_id", "officer_id",
                 "word_id"):
        path = path.replace("{" + name + "}", str(uuid4()))
    assert "{" not in path, path
    return client.request(method, path, headers=headers or {})


# Every route, whoever wrote it

def test_no_two_routes_are_the_same(cfg: Settings) -> None:
    seen: set[tuple[str, str]] = set()
    for route in create_app(cfg).routes:
        for method in getattr(route, "methods", None) or ():
            key = (method, getattr(route, "path", ""))
            assert key not in seen, key
            seen.add(key)


def test_every_route_needs_an_officer(client: TestClient) -> None:
    listed = [r for r in routes(client) if r[1] not in OPEN]
    assert len(listed) > 50
    for method, path in listed:
        for headers in ({}, {"x-dev-officer": "NOBODY"}, {"x-dev-officer": "OFF-A"}):
            answer = ask(client, method, path, headers)
            if path.startswith("/v1/device/"):  # a party's room token, never an officer
                assert answer.status_code == 401, path
                continue
            assert (answer.status_code, answer.json()) == (401, {"detail": "Sign in again"}), path


def test_every_answer_is_kept_out_of_caches(client: TestClient) -> None:
    for method, path in routes(client):
        answer = ask(client, method, path, DEV)
        assert answer.headers["cache-control"] == "no-store", path
        assert answer.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("working", [0, 1, 2])
def test_a_lost_database_is_503_everywhere(client: TestClient, working: int) -> None:
    """It goes away before the officer is looked up, or one or two transactions later."""
    app: Any = client.app
    real = app.state.sessions
    dead = make_sessions(make_engine("postgresql+asyncpg://x:y@127.0.0.1:1/none"))

    class Failing:
        used = 0
        kw = dead.kw

        def __call__(self) -> AsyncSession:
            self.used += 1
            return real() if self.used <= working else dead()

    try:
        for method, path in routes(client):
            if method == "GET" or not working:  # a POST without a body is refused first
                app.state.sessions = Failing()
                answer = ask(client, method, path, DEV)
                if app.state.sessions.used <= working and path != "/v1/ready":
                    continue  # it needed no more than that
                if path in OPEN and path != "/v1/ready":
                    continue
                if path.endswith("/search"):  # it needs its question first
                    continue
                assert answer.status_code in ((503,) if not working else (503, 404)), path
                assert "127.0.0.1" not in answer.text and "asyncpg" not in answer.text
    finally:
        app.state.sessions = real


# Refusals

def test_a_refusal_by_role_is_audited_once_everywhere(client: TestClient, db: Database) -> None:
    for method, path in routes(client):
        if path in OPEN or path.startswith("/v1/dashboard"):  # those have their own tests
            continue
        query(db.owner, "ALTER TABLE audit_log DISABLE TRIGGER USER")
        query(db.owner, "TRUNCATE audit_log")
        query(db.owner, "ALTER TABLE audit_log ENABLE TRIGGER USER")
        answer = ask(client, method, path, {"x-dev-officer": "ADM-A"})
        if answer.status_code == 401 or path.startswith("/v1/auth"):
            continue
        assert answer.status_code == 403, path
        found = [r[0] for r in query(db.owner, "SELECT action FROM audit_log")]
        if path.startswith(("/v1/alerts", "/v1/incidents")) or path.endswith("/help"):
            continue  # Module 4 audits in its own way: test_alerts.py
        assert found == ["access_refused"], path


def test_asking_for_another_prison_is_not_found_and_audited(client: TestClient, db: Database
                                                            ) -> None:
    call = send(client).json()["callId"]
    path = f"/v1/recordings/{call}/transcript/status"
    assert client.get(path, headers=DEV).status_code == 200
    answer = client.get(path, headers=OTHER)
    assert (answer.status_code, answer.json()) == (404, {"detail": "Not found"})
    rows = query(db.owner, "SELECT object, detail FROM audit_log WHERE action='access_refused'")
    assert [(r[0], r[1]) for r in rows] == [(f"path:{path}", {"method": "GET", "status": 404})]


def test_the_refusal_stands_if_it_cannot_be_audited(client: TestClient,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    async def fail(*_: Any, **__: Any) -> None:
        raise RuntimeError

    monkeypatch.setattr(audit, "append", fail)
    answer = client.get("/v1/detections", headers={"x-dev-officer": "AUD-A"})
    assert answer.status_code == 403


# Errors

def test_invalid_input_is_not_sent_back(client: TestClient) -> None:
    answer = client.post("/v1/live-sessions", headers=DEV,
                         json={"inmateId": "SECRET-WORDS", "contactId": 1, "x": "PRIVATE"})
    assert answer.status_code == 422
    assert "SECRET-WORDS" not in answer.text and "PRIVATE" not in answer.text
    assert all(set(e) == {"type", "loc", "msg"} for e in answer.json()["detail"])


def test_an_unexpected_error_says_nothing(cfg: Settings) -> None:
    app = create_app(cfg)

    @app.get("/v1/test-broken")
    async def broken() -> None:
        raise ValueError("a private detail")

    with TestClient(app, base_url=LOCAL, client=("127.0.0.1", 1),
                    raise_server_exceptions=False) as c:
        answer = c.get("/v1/test-broken")
    assert (answer.status_code, answer.json()) == (
        500, {"detail": "Something went wrong. Try again."})


# The prison of a transaction

def test_connections_do_not_carry_a_prison_over(db: Database) -> None:
    for prison, number in (("prison-a", 3), ("prison-b", 5)):
        for _ in range(number):
            query(db.owner, "INSERT INTO calls(id,source,prison_id,authority_ref,monitored,"
                  "started_at,status) VALUES (:c,'upload',:p,'ORDER',true,now(),'queued')",
                  c=str(uuid4()), p=prison)

    async def go() -> None:
        engine = make_app_engine(db.api, API_ROLE)
        sessions = make_sessions(engine)

        async def look(i: int) -> tuple[int, int]:
            prison, expected = ((None, 0), ("prison-a", 3), ("prison-b", 5))[i % 3]
            try:
                async with transaction(sessions, prison) as s:
                    count = await s.scalar(text("SELECT count(*) FROM calls")) or 0
                    await asyncio.sleep(0.001 * (i % 4))
                    if i % 5 == 0:
                        raise KeyError  # rolled back
            except KeyError:
                pass
            return count, expected

        try:
            results = await asyncio.gather(*(look(i) for i in range(150)))
        finally:
            await engine.dispose()
        assert all(count == expected for count, expected in results)

    asyncio.run(go())


def test_a_slow_statement_is_ended_and_the_pool_survives(db: Database,
                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(db_module, "STATEMENT_S", 0.3)

    async def go() -> None:
        engine = make_app_engine(db.api, API_ROLE)
        sessions = make_sessions(engine)
        with pytest.raises(TimeoutError):
            async with transaction(sessions, "prison-a") as s:
                await s.execute(text("SELECT pg_sleep(5)"))
        async with transaction(sessions) as s:
            assert not await s.scalar(text("SELECT current_setting('app.prison_id', true)"))
        await engine.dispose()

    asyncio.run(go())


def test_the_audit_chain_holds_under_many_writers(db: Database, tmp_path: Path) -> None:
    async def go() -> None:
        engine = make_app_engine(db.api, API_ROLE)
        sessions = make_sessions(engine)

        async def write(i: int) -> None:
            async with transaction(sessions) as s:
                await audit.append(s, f"actor-{i}", "test", "none")

        await asyncio.gather(*(write(i) for i in range(40)))
        for change in ("UPDATE audit_log SET actor='x'", "DELETE FROM audit_log",
                       "SELECT detail FROM audit_log"):
            with pytest.raises(Exception, match="permission denied"):
                async with transaction(sessions) as s:
                    await s.execute(text(change))
        await engine.dispose()

    asyncio.run(go())
    assert query(db.owner, "SELECT count(*) FROM audit_log")[0][0] == 40
    assert asyncio.run(verify_chain(db.owner, tmp_path / "points")) == []
    assert AuditLog.__tablename__ == "audit_log"


# Start-up

def test_an_old_database_stops_the_start() -> None:
    for old in make_database():
        command.upgrade(old.alembic(), "0007")

        async def go(url: str, role: str) -> None:
            engine = make_app_engine(url, role)
            try:
                await verify(engine)
            finally:
                await engine.dispose()

        for url, role in ((old.api, API_ROLE), (old.worker, WORKER_ROLE)):
            with pytest.raises(OldSchema, match="alerts"):
                asyncio.run(go(url, role))


def test_ready(client: TestClient) -> None:
    assert client.get("/v1/ready").json() == {"ready": True}


def test_wrong_settings_are_named_without_their_values(monkeypatch: pytest.MonkeyPatch,
                                                       capsys: pytest.CaptureFixture[str]) -> None:
    def cfg(**values: Any) -> Settings:
        make: Any = Settings
        found: Settings = make(_env_file=None, **values)
        return found

    monkeypatch.delenv("DATABASE_URL", raising=False)
    good = "postgresql+asyncpg://vigilvoice_api:hidden-pass@127.0.0.1/x"
    assert api_problems(cfg(database_url=good)) == []
    for values, words in (
            ({"database_url": ""}, "DATABASE_URL is not set"),
            ({"database_url": "hidden-pass"}, "not a database address"),
            ({"database_url": good.replace("hidden-pass", "CHANGE_ME")}, "example password"),
            ({"database_url": good.replace("vigilvoice_api", "postgres")}, "vigilvoice_api"),
            ({"database_url": good, "dev_auth": True, "app_env": "production"}, "DEV_AUTH"),
            ({"database_url": good, "livekit_url": "ws://far.example"}, "LIVEKIT_URL"),
            ({"database_url": good, "dashboard_origin": "http://far.example"},
             "DASHBOARD_ORIGIN")):
        found = api_problems(cfg(**values))
        assert len(found) == 1 and words in found[0] and "hidden-pass" not in found[0]
    assert "WORKER_DATABASE_URL" in worker_problems(cfg())[0]
    assert "GEMINI_API_KEY is empty" in " ".join(notes(cfg(detection_enabled=True)))
    monkeypatch.setattr(serve, "Settings", lambda: cfg(database_url="hidden-pass"))
    with pytest.raises(SystemExit) as stop:
        serve.main([])
    assert "DATABASE_URL" in str(stop.value) and "hidden-pass" not in str(stop.value)


def test_two_migrations_with_one_number_are_found(tmp_path: Path) -> None:
    assert newest()[1] == []  # this branch
    for name, number, after in (("a", "0001", ""), ("b", "0002", "0001"), ("c", "0002", "0001")):
        (tmp_path / f"{name}.py").write_text(
            f'revision = "{number}"\ndown_revision = "{after}"\n', "utf-8")
    assert "numbered 0002" in newest(tmp_path)[1][0]


def test_only_workers_with_something_to_do_are_started() -> None:
    assert plan(Settings(_env_file=None, gemini_api_key="")) == []  # type: ignore[call-arg, arg-type]


# Heartbeats

@pytest.fixture
def detecting(cfg: Settings) -> Iterator[tuple[Settings, TestClient]]:
    on = cfg.model_copy(update={"detection_enabled": True, "worker_heartbeat_s": 0.05})
    with TestClient(create_app(on), base_url=LOCAL, client=("127.0.0.1", 1)) as client:
        yield on, client


def shown(client: TestClient) -> str:
    services = client.get("/v1/dashboard/health", headers=DEV).json()["services"]
    return str(next(s["state"] for s in services if s["name"] == "Detection worker"))


def test_health_follows_the_heartbeat(detecting: tuple[Settings, TestClient]) -> None:
    cfg, client = detecting
    assert shown(client) == "unknown"
    seen: list[str] = []

    async def work() -> None:
        first = latest(cfg.state_path, "detection")
        await asyncio.sleep(0.2)
        second = latest(cfg.state_path, "detection")
        assert first and second and second.at > first.at
        seen.append(await asyncio.to_thread(shown, client))

    asyncio.run(run("detection", cfg, work))
    assert seen == ["running"]
    assert shown(client) == "offline"  # it stopped by itself
    file = next((cfg.state_path / "workers").glob("detection-*.json"))
    old = datetime.now(UTC) - timedelta(seconds=cfg.worker_stale_s + 1)
    file.write_text(json.dumps({"at": old.isoformat(), "stopped": False}), "utf-8")
    assert shown(client) == "offline"  # it died without a word
    file.write_text("not json", "utf-8")
    assert shown(client) == "unknown"


def test_a_worker_that_hangs_stops_beating(cfg: Settings) -> None:
    async def go() -> None:
        import time
        async with beating(cfg.state_path, "live", 0.02):
            before = latest(cfg.state_path, "live")
            time.sleep(0.2)  # blocks the loop on purpose
            assert latest(cfg.state_path, "live") == before

    asyncio.run(go())


def test_a_worker_that_is_told_to_stop_finishes_what_it_is_doing(cfg: Settings) -> None:
    done: list[str] = []

    async def work() -> None:
        try:
            await asyncio.sleep(60)
        finally:
            await asyncio.sleep(0.05)
            done.append("saved")

    async def go() -> int:
        task = asyncio.create_task(run("live", cfg, work))
        await asyncio.sleep(0.1)
        task.cancel()
        return await task

    assert asyncio.run(go()) == 0 and done == ["saved"]
    beat = latest(cfg.state_path, "live")
    assert beat and beat.stopped
