"""Module 08: sign-in limits, sessions and the live feed, request sizes and closed documentation."""

from collections.abc import Iterator
from typing import Any

import pytest
from conftest import DEV, LOCAL, Database, query
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from test_auth import PASSWORD, app, login, signin  # noqa: F401
from test_live import FakeRooms, live_cfg, rooms, until  # noqa: F401

from vigilvoice.api import create_app
from vigilvoice.auth import COOKIE
from vigilvoice.config import Settings
from vigilvoice.limits import MAX_KEYS, Failures, client_address

WS = "ws://127.0.0.1/v1/live/events"


# ---- Failed sign-ins from one address ----

def test_the_counter() -> None:
    now = [0.0]
    counter = Failures(2, 10, lambda: now[0])
    assert [counter.take("a"), counter.take("a")] == [0, 0]
    assert counter.take("a") == 10 and counter.take("b") == 0
    counter.give_back("a")
    assert counter.take("a") == 0 and counter.take("a") > 0
    now[0] = 10.1
    assert counter.take("a") == 0  # the time is over
    for i in range(MAX_KEYS + 50):
        counter.take(f"k{i}")
    assert len(counter._seen) <= MAX_KEYS


def test_only_a_named_proxy_may_say_whose_request_it_is() -> None:
    def seen(host: str, real: str | None, trusted: str = "10.0.0.1") -> str:
        class Request:
            client = type("C", (), {"host": host})()
            headers = {"x-real-ip": real} if real is not None else {}
        return client_address(Request(), trusted)  # type: ignore[arg-type]

    assert seen("10.0.0.1", "203.0.113.9") == "203.0.113.9"
    assert seen("198.51.100.7", "203.0.113.9") == "198.51.100.7"  # it only claims to be one
    assert seen("10.0.0.1", "203.0.113.9", trusted="") == "10.0.0.1"
    assert seen("10.0.0.1", None) == "10.0.0.1"
    assert seen("10.0.0.1", "nonsense") == "unknown"
    assert seen("2001:db8::1", None) == seen("2001:db8::ffff", None)  # one network
    assert seen("::ffff:198.51.100.7", None) == "198.51.100.7"


def test_one_address_cannot_try_many_officers_or_lock_them_all(signin: Settings,  # noqa: F811
                                                               db: Database) -> None:
    cfg = signin.model_copy(update={"login_address_failures": 6})
    with TestClient(create_app(cfg), base_url=LOCAL, client=("198.51.100.7", 1)) as bad:
        for staff in ("MON-A", "MON-B", "AUD-A") * 2:
            assert login(bad, staff, "wrong password here").status_code == 401
        for staff in ("MON-A", "MON-B", "AUD-A", "OFF-A") * 3:
            answer = login(bad, staff, "wrong password here")
            assert (answer.status_code, answer.json()["code"]) == (429, "too_many_attempts")
        assert login(bad, "MON-A", PASSWORD).status_code == 429
        elsewhere = TestClient(bad.app, base_url=LOCAL, client=("198.51.100.8", 1))
        elsewhere.portal = bad.portal
        assert login(elsewhere, "MON-A", PASSWORD).status_code == 200  # not locked
    assert query(db.owner, "SELECT count(*) FROM officer_credentials "
                 "WHERE locked_until IS NOT NULL") == [(0,)]


def test_right_passwords_are_not_counted(signin: Settings, db: Database) -> None:  # noqa: F811
    cfg = signin.model_copy(update={"login_address_failures": 2})
    with TestClient(create_app(cfg), base_url=LOCAL, client=("127.0.0.1", 1)) as c:
        for _ in range(6):
            assert login(c).status_code == 200


# ---- Sizes ----

def test_a_large_body_is_refused_before_anyone_is_asked_who_they_are(
        app: TestClient) -> None:  # noqa: F811
    big = b'{"staffNo":"' + b"a" * 100_000 + b'","password":"x"}'
    head = {"content-type": "application/json"}

    def slowly() -> Iterator[bytes]:  # no Content-Length
        for i in range(0, len(big), 10_000):
            yield big[i:i + 10_000]

    for content in (big, slowly()):
        for path in ("/v1/auth/login",):
            answer = app.post(path, content=content, headers=head)
            assert (answer.status_code, answer.json()) == (
                413, {"detail": "This request is too large."})
    assert app.post("/v1/incidents", content=big, headers=head).status_code == 413
    lying = app.post("/v1/auth/login", content=slowly(), headers={**head, "content-length": "10"})
    assert lying.status_code in (400, 413)


# ---- The feed ends with its session ----

@pytest.fixture
def live(signin: Settings, live_cfg: Settings, rooms: FakeRooms,  # noqa: F811
         monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr("vigilvoice.live_ws.RECHECK_S", 0.2)
    query(signin.migration_database_url, "DELETE FROM ws_tickets")
    with TestClient(create_app(live_cfg.model_copy(update={"dev_auth": False})), base_url=LOCAL,
                    client=("127.0.0.1", 5000)) as c:
        yield c


def browser(live: TestClient) -> TestClient:
    c = TestClient(live.app, base_url=LOCAL, client=("127.0.0.1", 5000))
    c.portal = live.portal
    assert login(c).status_code == 200
    return c


def connect(c: TestClient, cookie: bool = True) -> Any:
    ticket = c.post("/v1/live/ws-tickets").json()["ticket"]
    headers = {"cookie": f"{COOKIE}={c.cookies[COOKIE]}"} if cookie else {}
    plain = TestClient(c.app, base_url=LOCAL, client=("127.0.0.1", 5000))
    plain.portal = c.portal
    socket = plain.websocket_connect(WS, headers=headers)
    return socket, ticket


ENDINGS = {
    "sign_out": None,
    "idle": "UPDATE officer_sessions SET last_seen_at = now() - interval '1 day'",
    "expired": "UPDATE officer_sessions SET created_at = now() - interval '2 days', "
               "last_seen_at = now() - interval '2 days', expires_at = now() - interval '1 day'",
    "ended": "UPDATE officer_sessions SET ended_at = now()",
    "account": "UPDATE officers SET active = false WHERE staff_no = 'MON-A'"}


@pytest.mark.parametrize("cookie", [True, False])
@pytest.mark.parametrize("how", ENDINGS)
def test_the_feed_stops_when_the_session_does(live: TestClient, db: Database, how: str,
                                              cookie: bool) -> None:
    officer = browser(live)
    socket, ticket = connect(officer, cookie)
    try:
        with pytest.raises(WebSocketDisconnect) as closed:
            with socket as s:
                s.send_json({"type": "auth", "ticket": ticket})
                until(s, "hello")
                sql = ENDINGS[how]
                if sql is None:
                    assert officer.post("/v1/auth/logout").status_code == 204
                else:
                    query(db.owner, sql)
                until(s, "never")
        assert closed.value.code == 1008
    finally:
        query(db.owner, "UPDATE officers SET active = true WHERE staff_no = 'MON-A'")


def test_signing_out_in_one_browser_leaves_the_other(live: TestClient) -> None:
    here, there = browser(live), browser(live)
    first, first_ticket = connect(here)
    second, second_ticket = connect(there)
    with second as stays:
        stays.send_json({"type": "auth", "ticket": second_ticket})
        until(stays, "hello")
        with pytest.raises(WebSocketDisconnect):
            with first as goes:
                goes.send_json({"type": "auth", "ticket": first_ticket})
                until(goes, "hello")
                here.post("/v1/auth/logout")
                until(goes, "never")
        third, ticket = connect(there)
        with third as s:  # that session is still good
            s.send_json({"type": "auth", "ticket": ticket})
            until(s, "hello")


def test_a_ticket_does_not_outlive_the_session_that_asked_for_it(live: TestClient) -> None:
    officer = browser(live)
    socket, ticket = connect(officer)
    officer.post("/v1/auth/logout")
    with pytest.raises(WebSocketDisconnect) as refused:
        with socket as s:
            s.send_json({"type": "auth", "ticket": ticket})
            until(s, "hello")
    assert refused.value.code == 1008


# ---- What the officer is told, and what strangers are not ----

def test_the_officer_sees_when_the_session_ends(app: TestClient,  # noqa: F811
                                                client: TestClient) -> None:
    login(app)
    me = app.get("/v1/auth/me").json()
    assert me["expiresAt"] and me["idleMinutes"] > 0
    assert client.get("/v1/auth/me", headers=DEV).json()["expiresAt"] is None


def test_the_list_of_routes_is_for_developers(cfg: Settings, db: Database) -> None:
    pages = ("/openapi.json", "/docs", "/redoc")

    def answers(**change: Any) -> list[int]:
        with TestClient(create_app(cfg.model_copy(update=change)), base_url=LOCAL,
                        client=("127.0.0.1", 1)) as c:
            return [c.get(p).status_code for p in pages]

    assert answers() == [200] * 3  # development sign-in
    assert answers(dev_auth=False) == [404] * 3
    assert answers(dev_auth=False, api_docs=True) == [200] * 3
    assert answers(dev_auth=False, app_env="production") == [404] * 3
    for wrong in ({"api_docs": True, "dev_auth": False}, {"dev_auth": True}):
        with pytest.raises(RuntimeError, match="APP_ENV=development"):
            create_app(cfg.model_copy(update={"app_env": "production", **wrong}))
