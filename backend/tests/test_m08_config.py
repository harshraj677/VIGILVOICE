"""Module 08: secrets, warnings, the audit history and what a person must decide."""

import re
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import DEV, LOCAL, ROOT, Database, query
from fastapi.testclient import TestClient
from test_alerts import alert, second_monitor  # noqa: F401

from vigilvoice.api import create_app
from vigilvoice.check import api_problems, open_to_others
from vigilvoice.config import Settings
from vigilvoice.posture import controls

FAKE = {"Google API key": "AIza" + "x" * 35, "private key": "-----BEGIN " + "PRIVATE KEY-----",
        "GitHub token": "ghp_" + "a" * 36, "AWS key": "AKIA" + "A" * 16,
        "secret in a setting": "LIVEKIT_API_SECRET" + "=" + "q" * 40,
        "database password": "postgresql://user:" + "longpassword@host/db"}


def test_nothing_secret_is_in_the_repository() -> None:
    done = subprocess.run([sys.executable, "tools/find_secrets.py"], cwd=ROOT,
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stdout


@pytest.mark.parametrize("kind", FAKE)
def test_the_scanner_finds_each_kind_and_does_not_repeat_it(tmp_path: Path, kind: str) -> None:
    (tmp_path / "app.js").write_text("one\n" + FAKE[kind] + "\n")
    done = subprocess.run([sys.executable, "tools/find_secrets.py", str(tmp_path)], cwd=ROOT,
                          capture_output=True, text=True)
    assert done.returncode == 1 and f"app.js:2: {kind}" in done.stdout
    assert FAKE[kind] not in done.stdout + done.stderr


def test_keys_for_the_ai_stay_in_the_backend() -> None:
    """No app that a person holds may read or name one."""
    for folder in ("dashboard/src", "dashboard/scripts", "mobile/src", "mobile/app.config.ts"):
        top = ROOT.parent / folder
        for path in [top] if top.is_file() else top.rglob("*"):
            if path.suffix in (".ts", ".tsx", ".mjs", ".js"):
                words = path.read_text("utf-8")
                assert not re.search(r"GEMINI_API_KEY|LIVEKIT_API_SECRET|DATABASE_URL", words), path


def test_the_example_settings_load_and_are_safe() -> None:
    example = Settings(_env_file=ROOT / ".env.example")  # type: ignore[call-arg]
    assert example.app_env == "production" and not example.dev_auth and not example.api_docs
    assert not example.retention_deletion_enabled and example.retention_audio_days is None
    assert "CHANGE_ME" in example.database_url


def test_files_that_others_can_read_are_named(tmp_path: Path) -> None:
    (tmp_path / "var" / "backups").mkdir(parents=True)
    for name, mode in ((".env", 0o644), ("var/backups/a.dump", 0o600),
                       ("var/backups/b.dump", 0o640)):
        (tmp_path / name).write_text("x")
        (tmp_path / name).chmod(mode)
    assert open_to_others(tmp_path) == [".env", "var/backups/b.dump"]


def test_the_check_names_unsafe_settings(cfg: Settings) -> None:
    text = "\n".join(api_problems(cfg.model_copy(update={
        "app_env": "production", "api_docs": True, "recording_key_file": "/nowhere/key"})))
    assert "API_DOCS" in text and "RECORDING_KEY_FILE" in text and "DEV_AUTH" in text


def test_the_status_claims_no_more_than_it_knows(cfg: Settings) -> None:
    dev = {c.name: c.state for c in controls(cfg, False)}
    assert dev["Officer sign-in"] == "warning" and dev["Recordings encrypted"] == "off"
    best = controls(cfg.model_copy(update={
        "app_env": "production", "dev_auth": False, "dashboard_origin": "https://a.example",
        "contact_policy_ref": "P-1"}), True, True, True)
    states = {c.name: c.state for c in best}
    assert states["HTTPS"] == "unknown" and states["Second factor"] == "off"
    assert states["Rule for classifying contacts"] == "warning"  # it cannot see an approval
    assert not re.search(r"compliant|certified|approved by|guarantee|fully secure",
                         " ".join(c.detail for c in best), re.IGNORECASE)


def test_settings_show_the_status_and_no_secret(cfg: Settings, db: Database, tmp_path: Path
                                                ) -> None:
    with TestClient(create_app(cfg), base_url=LOCAL, client=("127.0.0.1", 1)) as c:
        answer = c.get("/v1/dashboard/settings", headers={"x-dev-officer": "ADM-A"})
    states = {x["name"]: x["state"] for x in answer.json()["security"]}
    assert states["Monitoring orders can be revoked"] == "off"
    assert states["Audit log viewer"] in ("off", "on")
    assert "postgresql" not in answer.text and str(cfg.audio_storage_path) not in answer.text


# ---- AI results are for a person to judge ----

def test_a_finding_changes_nothing_until_a_person_decides(client: TestClient, db: Database,
                                                          alert: str) -> None:  # noqa: F811
    body = client.get(f"/v1/alerts/{alert}", headers=DEV).json()
    assert body["requiresHumanReview"] is True and "not proof" in body["notice"].lower()
    assert body["status"] == "open" and body["closure"] is None
    assert query(db.owner, "SELECT count(*) FROM incidents") == [(0,)]
    for what, reason in (("resolve", {"assessment": "confirmed", "reason": "Because."}),
                         ("dismiss", {"reason": "Because."})):  # nobody has read the evidence
        assert client.post(f"/v1/alerts/{alert}/{what}", json=reason, headers=DEV
                           ).status_code == 409
    with pytest.raises(Exception):  # the worker, which runs the model, cannot decide either
        query(db.worker, "UPDATE alerts SET status = 'resolved', assessment = 'confirmed'")


# ---- The history cannot be edited ----

def test_one_day_of_work_is_in_the_history_and_stays_there(client: TestClient, db: Database,
                                                           alert: str) -> None:  # noqa: F811
    client.post(f"/v1/alerts/{alert}/acknowledge", headers=DEV)
    client.post(f"/v1/alerts/{alert}/start-review", headers=DEV)
    client.get(f"/v1/alerts/{alert}/evidence", headers=DEV)
    closed = client.post(f"/v1/alerts/{alert}/resolve", headers=DEV,
                         json={"assessment": "confirmed", "reason": "Heard it myself."})
    assert closed.status_code == 200, closed.text
    client.get("/v1/detections", headers={"x-dev-officer": "AUD-A"})
    seen = {r[0] for r in query(db.owner, "SELECT action FROM audit_log")}
    assert {"alert_created", "alert_acknowledged", "access_refused"} <= seen, seen
    assert any("evidence" in a for a in seen) and any("resolve" in a for a in seen), seen
    edits = ["UPDATE audit_log SET actor = 'nobody'", "DELETE FROM audit_log",
             "TRUNCATE audit_log"]
    histories = ["DELETE FROM alert_history", "UPDATE alert_history SET action = 'x'",
                 "DELETE FROM incident_history"]
    for url in (db.api, db.worker):
        for sql in edits + histories:
            with pytest.raises(Exception, match="permission denied"):
                query(url, sql)
    for sql in edits:  # not even the owner. The owner CAN change the two histories: a known
        with pytest.raises(Exception, match="append-only"):  # limit, see the 08 report
            query(db.owner, sql)
