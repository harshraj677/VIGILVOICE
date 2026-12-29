"""Officer sign-in (migration 0008): passwords, sessions, lockout and origins.

The app runs with DEV_AUTH off, so only a real session lets a request in.
"""

import asyncio
import hashlib
import logging
from collections.abc import Iterator
from typing import Any

import pytest
from conftest import LOCAL, Database, query, send
from fastapi.testclient import TestClient
from sqlalchemy.exc import DBAPIError

from vigilvoice.api import create_app
from vigilvoice.auth import COOKIE
from vigilvoice.auth_api import WRONG
from vigilvoice.config import Settings
from vigilvoice.officers import set_password
from vigilvoice.passwords import WeakPassword, hash_password, verify_password

PASSWORD = "correct horse battery staple"


@pytest.fixture
def signin(cfg: Settings, db: Database) -> Settings:
    cfg = cfg.model_copy(update={"dev_auth": False, "migration_database_url": db.owner})
    for staff in ("MON-A", "MON-B", "AUD-A", "OFF-A"):
        asyncio.run(set_password(cfg, staff, PASSWORD))
    query(db.owner, "ALTER TABLE audit_log DISABLE TRIGGER USER")
    query(db.owner, "TRUNCATE audit_log")
    query(db.owner, "ALTER TABLE audit_log ENABLE TRIGGER USER")
    return cfg


@pytest.fixture
def app(signin: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(signin), base_url=LOCAL, client=("127.0.0.1", 5000)) as c:
        yield c


def login(client: TestClient, staff: str = "MON-A", password: str = PASSWORD,
          **headers: str) -> Any:
    return client.post("/v1/auth/login", json={"staffNo": staff, "password": password},
                       headers=headers)


def audits(db: Database) -> list[tuple[str, str, Any]]:
    return [tuple(r) for r in query(db.owner, "SELECT actor, action, detail FROM audit_log "
                                              "ORDER BY seq")]


def test_a_password_signs_in_with_an_httponly_strict_cookie_and_no_token_in_the_body(
        app: TestClient, db: Database) -> None:
    answer = login(app)
    assert answer.status_code == 200
    cookie = answer.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE}=") and "HttpOnly" in cookie
    assert "SameSite=strict" in cookie or "SameSite=Strict" in cookie
    assert "Secure" not in cookie  # development, over http on this machine
    token = app.cookies[COOKIE]
    assert token not in answer.text
    body = answer.json()
    assert body["officer"]["staffNo"] == "MON-A" and body["officer"]["prisonId"] == "prison-a"
    # Only the hash is stored.
    [stored] = query(db.owner, "SELECT token_hash FROM officer_sessions WHERE ended_at IS NULL")
    assert stored[0] == hashlib.sha256(token.encode()).hexdigest()
    assert app.get("/v1/auth/me").json()["staffNo"] == "MON-A"
    assert answer.headers["cache-control"] == "no-store"


def test_the_cookie_alone_lets_an_officer_upload_and_the_header_does_not(
        app: TestClient) -> None:
    assert send(app, headers={"x-dev-officer": "MON-A"}).status_code == 401
    assert send(app, headers={}).status_code == 401
    login(app)
    assert send(app, headers={}).status_code == 202


def test_a_session_keeps_to_its_own_prison(app: TestClient, signin: Settings) -> None:
    login(app)
    call_id = send(app, headers={}).json()["callId"]
    assert app.get(f"/v1/recordings/{call_id}/transcript/status").status_code == 200
    with TestClient(create_app(signin), base_url=LOCAL, client=("127.0.0.1", 5000)) as other:
        login(other, "MON-B")
        assert other.get(f"/v1/recordings/{call_id}/transcript/status").status_code == 404


@pytest.mark.parametrize("staff,password,reason", [
    ("MON-A", "the wrong password!", "wrong_password"),
    ("NOBODY", PASSWORD, "unknown"),
    ("OFF-A", PASSWORD, "inactive"),
    ("SUP-A", PASSWORD, "no_password")])
def test_every_failure_gets_the_same_answer_and_is_audited(
        app: TestClient, db: Database, staff: str, password: str, reason: str,
        caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    answer = login(app, staff, password)
    assert (answer.status_code, answer.json()) == (401, {"detail": WRONG})
    assert COOKIE not in answer.headers.get("set-cookie", "")
    [(actor, action, detail)] = audits(db)
    assert (actor, action, detail["reason"]) == ("anonymous", "auth.login_failed", reason)
    assert password not in str(audits(db)) and password not in caplog.text


def test_an_account_locks_after_five_failures_even_for_the_right_password(
        app: TestClient, db: Database) -> None:
    for _ in range(5):
        assert login(app, password="not the password").status_code == 401
    assert login(app).status_code == 401  # locked
    assert [d["reason"] for _, _, d in audits(db)][-1] == "locked"
    assert audits(db)[4][2] == {"reason": "wrong_password", "failures": 5, "locked": True}
    query(db.owner, "UPDATE officer_credentials SET locked_until = now() - interval '1 s'")
    assert login(app).status_code == 200
    [(failures, locked)] = query(db.owner, "SELECT failed_attempts, locked_until "
                                           "FROM officer_credentials c JOIN officers o "
                                           "ON o.id = c.officer_id WHERE staff_no = 'MON-A'")
    assert (failures, locked) == (0, None)


def test_an_idle_or_old_session_must_sign_in_again(app: TestClient, db: Database) -> None:
    login(app)
    assert app.get("/v1/auth/me").status_code == 200
    query(db.owner, "UPDATE officer_sessions SET last_seen_at = now() - interval '16 min'")
    assert app.get("/v1/auth/me").status_code == 401
    login(app)
    query(db.owner, "UPDATE officer_sessions SET created_at = now() - interval '13 hours', "
                    "expires_at = now() - interval '1 hour' WHERE ended_at IS NULL")
    assert app.get("/v1/auth/me").status_code == 401


def test_sign_out_ends_the_session_for_good(app: TestClient, db: Database) -> None:
    login(app)
    token = app.cookies[COOKIE]
    assert app.post("/v1/auth/logout").status_code == 204
    app.cookies.set(COOKIE, token)  # a copy kept by someone else
    assert app.get("/v1/auth/me").status_code == 401
    assert [a for _, a, _ in audits(db)] == ["auth.login", "auth.logout"]


def test_an_officer_made_inactive_is_signed_out_at_once(app: TestClient, db: Database) -> None:
    login(app)
    query(db.owner, "UPDATE officers SET active = false WHERE staff_no = 'MON-A'")
    try:
        assert app.get("/v1/auth/me").status_code == 401
    finally:
        query(db.owner, "UPDATE officers SET active = true WHERE staff_no = 'MON-A'")


def test_a_new_password_ends_every_session(app: TestClient, signin: Settings) -> None:
    login(app)
    assert asyncio.run(set_password(signin, "MON-A", "another long passphrase")) == 1
    assert app.get("/v1/auth/me").status_code == 401


def test_a_request_from_another_site_cannot_use_the_cookie(app: TestClient) -> None:
    login(app)
    elsewhere = {"origin": "https://evil.example"}
    assert send(app, headers=elsewhere).status_code == 403
    assert send(app, headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert app.post("/v1/auth/logout", headers=elsewhere).status_code == 403
    assert login(app, **elsewhere).status_code == 403
    assert send(app, headers={"origin": LOCAL}).status_code == 202


def test_other_roles_sign_in_but_may_not_act(app: TestClient) -> None:
    login(app, "AUD-A")
    assert app.get("/v1/auth/me").json()["role"] == "auditor"
    assert send(app, headers={}).status_code == 403


def test_a_bad_request_never_echoes_the_password(app: TestClient) -> None:
    secret = "do-not-echo-" + "x" * 300
    for body in ({"staffNo": "MON-A", "password": secret}, {"staffNo": secret},
                 {"staffNo": "", "password": secret}):
        answer = app.post("/v1/auth/login", json=body)
        assert answer.status_code == 422 and "do-not-echo" not in answer.text
    assert app.post("/v1/auth/login", content=b"{" * 5000).status_code == 413
    assert app.post("/v1/auth/login", content=b"not json").status_code == 422


def test_production_cookies_are_secure(signin: Settings) -> None:
    production = signin.model_copy(update={"app_env": "production"})
    with TestClient(create_app(production), base_url="https://127.0.0.1",
                    client=("127.0.0.1", 5000)) as c:
        assert "Secure" in login(c).headers["set-cookie"]


@pytest.mark.parametrize("sql", [
    "UPDATE officer_credentials SET password_hash = 'scrypt$1$1$1$AA==$AA=='",
    "INSERT INTO officer_credentials (officer_id, password_hash) "
    "SELECT id, 'scrypt$1$1$1$AA==$AA==' FROM officers WHERE staff_no = 'ADM-A'",
    "DELETE FROM officer_credentials",
    "UPDATE officer_sessions SET expires_at = now() + interval '1 year'",
    "UPDATE officer_sessions SET officer_id = officer_id"])
def test_the_api_role_cannot_set_a_password_or_stretch_a_session(
        signin: Settings, db: Database, sql: str) -> None:
    with pytest.raises(DBAPIError, match="permission denied"):
        query(db.api, sql)


def test_passwords_are_salted_slow_hashes_and_weak_ones_are_refused() -> None:
    one, two = hash_password(PASSWORD), hash_password(PASSWORD)
    assert one != two and one.startswith("scrypt$32768$8$1$")
    assert verify_password(PASSWORD, one) and not verify_password(PASSWORD + "!", one)
    assert not verify_password(PASSWORD, "bcrypt$whatever") and not verify_password("", "")
    for weak in ("short", "aaaaaaaaaaaaaaaa", "x" * 300):
        with pytest.raises(WeakPassword):
            hash_password(weak)
