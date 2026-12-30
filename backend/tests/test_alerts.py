"""Module 4 on a real PostgreSQL: alerts from findings, their lifecycle and security.

Findings come from the real detection worker with a FAKE model (see
test_detection_flow.py), so nothing here says how well a model judges. LiveKit is
FAKE where a live call is needed. All transcripts are invented.
"""
from __future__ import annotations

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import uuid4

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from conftest import DEV, Database, make_database, query
from test_detection_flow import (OTHER_PRISON, SUP, THREAT, Scripted, actions, add_line,
                                 call_with, quoting, run)
from test_live import (CATALOG, FakeRooms, api, feed, live_cfg, person, rooms,  # noqa: F401
                       start, until)
from vigilvoice import audit
from vigilvoice.config import Settings
from vigilvoice.db import API_ROLE, make_app_engine, make_engine, make_sessions, transaction
from vigilvoice.models import AuditLog

MON2 = {"x-dev-officer": "MON-A2"}
WORDS = "I will break his legs"
REASON = {"reason": "Checked the transcript."}


@pytest.fixture(autouse=True)
def second_monitor(migrated: Database) -> None:
    query(migrated.owner, "INSERT INTO officers(staff_no,name,role,prison_id) VALUES "
          "('MON-A2','t2','monitor','prison-a') ON CONFLICT DO NOTHING")


def officer(db: Database, staff: str) -> str:
    return str(query(db.owner, "SELECT id FROM officers WHERE staff_no=:s", s=staff)[0][0])


def make_alert(cfg: Settings, db: Database, prison: str = "prison-a", category: str = "threat",
               specificity: str = "high") -> str:
    """Through the real path: transcript, worker, finding, alert."""
    call_id, _ = call_with(db, THREAT, prison=prison)
    run(cfg, Scripted(quoting(WORDS, category, specificity=specificity)))
    return str(query(db.owner, "SELECT id FROM alerts WHERE call_id=:c", c=call_id)[0][0])


@pytest.fixture
def alert(cfg: Settings, db: Database) -> str:
    return make_alert(cfg, db)


def post(c: TestClient, alert_id: str, what: str, body: Any = None,
         headers: dict[str, str] = DEV) -> Any:
    return c.post(f"/v1/alerts/{alert_id}/{what}", json=body, headers=headers)


def get(c: TestClient, path: str = "", headers: dict[str, str] = DEV) -> Any:
    return c.get(f"/v1/alerts{path}", headers=headers)


def reviewing(c: TestClient, alert_id: str, headers: dict[str, str] = DEV) -> None:
    """Acknowledged, under review and with the evidence opened."""
    assert post(c, alert_id, "acknowledge", headers=headers).status_code == 200
    assert post(c, alert_id, "start-review", headers=headers).status_code == 200
    assert get(c, f"/{alert_id}/evidence", headers).status_code == 200


def steps(c: TestClient, alert_id: str) -> list[str]:
    return [h["action"] for h in get(c, f"/{alert_id}/history").json()["history"]]


def events(db: Database) -> list[tuple[str, dict[str, Any]]]:
    return [(t, p) for t, p in query(
        db.owner, "SELECT type, payload FROM live_events WHERE call_id IS NULL ORDER BY seq")]


# From a finding to an alert

def test_a_finding_raises_one_alert_that_keeps_the_ai_result(cfg: Settings, db: Database,
                                                             client: TestClient, alert: str
                                                             ) -> None:
    body = get(client, f"/{alert}").json()
    [finding] = client.get("/v1/detections", headers=DEV).json()["detections"]
    assert body["finding"] == finding and body["detectionId"] == finding["detectionId"]
    for key in ("callId", "prisonId", "category", "severity", "startMs", "endMs"):
        assert body[key] == finding[key]
    assert body["finding"]["model"] == {"provider": "fake", "name": "fake-detector",
                                        "promptVersion": "test"}
    assert (body["source"], body["status"], body["assignedTo"], body["closure"]) == (
        "ai", "open", None, None)
    assert body["requiresHumanReview"] is True and "not proof" in body["notice"].lower()
    assert body["evidence"][0]["channel"] == "inmate" and body["transcriptId"]
    assert WORDS not in json.dumps(body)  # the words are only in /evidence
    [created] = get(client, f"/{alert}/history").json()["history"]
    assert (created["action"], created["actor"], created["officerId"]) == (
        "created", "system:detection-worker", None)
    assert "alert_created" in actions(db)


@pytest.mark.parametrize(("category", "specificity", "immediacy"), [
    ("threat", "none", "none"), ("threat", "some", "none"),
    ("threat", "high", "none"), ("planned_violence", "high", "now")])
def test_severity_is_copied_from_the_rules(cfg: Settings, db: Database, category: str,
                                           specificity: str, immediacy: str) -> None:
    call_with(db, THREAT)
    run(cfg, Scripted(quoting(WORDS, category, specificity, immediacy, "high")))
    [(found, raised)] = query(db.owner, "SELECT d.severity, a.severity FROM alerts a "
                              "JOIN detections d ON d.id = a.detection_id")
    assert found == raised


def test_all_four_severities_are_accepted_and_filtered(cfg: Settings, db: Database,
                                                       client: TestClient) -> None:
    for level in ("low", "medium", "high", "critical"):
        call_with(db, THREAT)
        run(cfg, Scripted(quoting(WORDS, "threat")))
        # The rules decide severity; set it here only to have one of each to list.
        query(db.owner, "UPDATE detections SET severity=:s WHERE id=(SELECT detection_id FROM "
              "alerts ORDER BY created_at DESC LIMIT 1)", s=level)
        query(db.owner, "UPDATE alerts SET severity=:s WHERE id=(SELECT id FROM alerts "
              "ORDER BY created_at DESC LIMIT 1)", s=level)
    for level in ("low", "medium", "high", "critical"):
        [one] = get(client, f"?severity={level}").json()["alerts"]
        assert one["severity"] == level
    assert len(get(client, "?severity=high&severity=critical").json()["alerts"]) == 2
    seen: list[str] = []
    cursor = ""
    for _ in range(4):  # most urgent first, one to a page
        page = client.get("/v1/alerts", headers=DEV, params={
            "sort": "urgent", "limit": 1, **({"cursor": cursor} if cursor else {})}).json()
        seen.append(page["alerts"][0]["severity"])
        cursor = page["nextCursor"]
    assert seen == ["critical", "high", "medium", "low"] and cursor is None


def test_processing_again_never_duplicates(cfg: Settings, db: Database, client: TestClient,
                                           alert: str) -> None:
    run(cfg, Scripted(quoting(WORDS, "threat", specificity="high")))
    finding = get(client, f"/{alert}").json()["detectionId"]
    for body in ({}, {"detectionIds": [finding]}):
        again = client.post("/v1/alerts/process-detections", json=body, headers=DEV)
        assert again.status_code == 200 and again.json()["created"] == []
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: client.post("/v1/alerts/process-detections", json={},
                                            headers=DEV), range(4)))
    assert query(db.owner, "SELECT count(*) FROM alerts") == [(1,)]
    assert [t for t, _ in events(db)] == ["alert.created"]


def test_findings_older_than_this_module_can_be_processed(cfg: Settings, db: Database,
                                                          client: TestClient, alert: str) -> None:
    finding = get(client, f"/{alert}").json()["detectionId"]
    query(db.owner, "DELETE FROM alert_history")
    query(db.owner, "DELETE FROM alerts")
    other = client.post("/v1/alerts/process-detections", json={"detectionIds": [finding]},
                        headers=OTHER_PRISON).json()
    assert other == {"created": [], "skipped": 1}  # another prison's finding is not there
    made = client.post("/v1/alerts/process-detections", json={}, headers=DEV).json()
    assert len(made["created"]) == 1
    assert get(client, f"/{made['created'][0]}").json()["detectionId"] == finding
    [created] = get(client, f"/{made['created'][0]}/history").json()["history"]
    assert created["officerId"] == officer(db, "MON-A")


def test_a_reviewed_finding_is_not_raised(cfg: Settings, db: Database, client: TestClient,
                                          alert: str) -> None:
    finding = get(client, f"/{alert}").json()["detectionId"]
    query(db.owner, "DELETE FROM alert_history")
    query(db.owner, "DELETE FROM alerts")
    assert client.post(f"/v1/detections/{finding}/review", headers=DEV, json={
        "outcome": "no_concern", "note": "seen"}).status_code == 200
    assert client.post("/v1/alerts/process-detections", json={"detectionIds": [finding]},
                       headers=DEV).json() == {"created": [], "skipped": 1}


def test_an_alert_follows_its_finding_when_severity_rises(cfg: Settings, db: Database,
                                                          client: TestClient) -> None:
    _, run_id = call_with(db, THREAT, source="live", status="processing")
    run(cfg, Scripted(quoting(WORDS, "threat", "some")), detection_debounce_s=0)
    before = query(db.owner, "SELECT id::text, severity FROM alerts")[0]
    add_line(db, run_id, "prison-a", 3, "inmate", f"{WORDS}, Monday.", "en")
    run(cfg, Scripted(quoting(WORDS, "threat", "high")), detection_debounce_s=0)
    [after] = query(db.owner, "SELECT id::text, severity FROM alerts")
    assert before[1] == "medium" and (after[0], after[1]) == (before[0], "high")
    assert steps(client, before[0]) == ["created", "severity_raised"]
    # A higher severity, and one more line quoted: an officer who reads it is told of both.
    assert [(t, p.get("change")) for t, p in events(db)] == [
        ("alert.created", None), ("alert.updated", "severity_raised"),
        ("alert.updated", "evidence_added")]


def test_words_after_an_unclear_closure_raise_a_new_alert(cfg: Settings, db: Database,
                                                          client: TestClient) -> None:
    _, run_id = call_with(db, THREAT, source="live", status="processing")
    run(cfg, Scripted(quoting(WORDS, "threat", "some")), detection_debounce_s=0)
    [(first,)] = query(db.owner, "SELECT id::text FROM alerts")
    reviewing(client, first)
    assert post(client, first, "resolve", {"assessment": "unclear", "reason": "Cannot tell."}
                ).status_code == 200
    # Module 3 has no "unclear", so its own review is left for a person.
    assert query(db.owner, "SELECT status FROM detections") == [("pending_review",)]
    add_line(db, run_id, "prison-a", 3, "inmate", f"{WORDS}, Monday.", "en")
    run(cfg, Scripted(quoting(WORDS, "threat", "high")), detection_debounce_s=0)
    assert sorted(s for s, in query(db.owner, "SELECT status FROM alerts")) == [
        "open", "resolved"]


# The lifecycle

def test_from_open_to_resolved_with_the_whole_history(client: TestClient, db: Database,
                                                      alert: str) -> None:
    me = officer(db, "MON-A")
    taken = post(client, alert, "acknowledge").json()
    assert (taken["status"], taken["assignedTo"]) == ("acknowledged", me)
    assert post(client, alert, "start-review").json()["status"] == "under_review"
    evidence = get(client, f"/{alert}/evidence?context=1").json()
    assert evidence["evidence"][0]["quote"] == WORDS
    assert [(x["index"], x["quoted"]) for x in evidence["context"]] == [
        (0, False), (1, True), (2, False)]
    assert post(client, alert, "notes", {"note": "  Listened twice.  "}).status_code == 200
    done = post(client, alert, "resolve", {"assessment": "confirmed",
                                           "reason": "The words match the concern."}).json()
    assert done["status"] == "resolved" and done["requiresHumanReview"] is False
    assert done["closure"] == {"assessment": "confirmed", "closedBy": me,
                               "reason": "The words match the concern.",
                               "closedAt": done["closure"]["closedAt"]}
    rows = get(client, f"/{alert}/history").json()["history"]
    assert [(h["action"], h["fromStatus"], h["toStatus"], h["note"]) for h in rows] == [
        ("created", None, "open", None), ("acknowledged", "open", "acknowledged", None),
        ("review_started", "acknowledged", "under_review", None),
        ("evidence_viewed", None, None, None), ("note", None, None, "Listened twice."),
        ("resolved", "under_review", "resolved", "The words match the concern.")]
    assert all(h["officerId"] == me and h["at"] for h in rows[1:])
    for action in ("alert_acknowledged", "alert_review_started", "alert_note", "alert_resolved",
                   "detection_reviewed"):
        assert action in actions(db)
    # The same decision is Module 3's one review; what the model found is unchanged.
    finding = get(client, f"/{alert}").json()["finding"]
    assert finding["review"]["outcome"] == "concern" and finding["severity"] == "high"
    assert query(db.owner, "SELECT status FROM calls") == [("complete",)]


def test_dismissing_keeps_the_evidence(client: TestClient, db: Database, alert: str) -> None:
    reviewing(client, alert)
    before = query(db.owner, "SELECT * FROM detection_evidence")
    facts = "SELECT category, severity, explanation, model_name, start_ms FROM detections"
    found = query(db.owner, facts)
    done = post(client, alert, "dismiss", REASON).json()
    assert (done["status"], done["closure"]["assessment"]) == ("dismissed", "false_alarm")
    assert query(db.owner, "SELECT * FROM detection_evidence") == before
    assert query(db.owner, facts) == found
    assert query(db.owner, "SELECT review_outcome FROM detections") == [("no_concern",)]
    assert get(client, f"/{alert}/evidence").json()["evidence"][0]["quote"] == WORDS


def test_an_earlier_module_3_review_is_kept(client: TestClient, db: Database, alert: str) -> None:
    finding = get(client, f"/{alert}").json()["detectionId"]
    client.post(f"/v1/detections/{finding}/review", headers=SUP,
                json={"outcome": "concern", "note": "first"})
    assert get(client, f"/{alert}").json()["status"] == "open"  # the alert still needs a person
    reviewing(client, alert)
    assert post(client, alert, "dismiss", REASON).status_code == 200
    assert query(db.owner, "SELECT review_outcome, review_note FROM detections") == [
        ("concern", "first")]


def test_escalation_waits_for_a_supervisor(client: TestClient, db: Database, alert: str) -> None:
    post(client, alert, "acknowledge")
    assert post(client, alert, "escalate", {}).status_code == 422  # a reason is required
    up = post(client, alert, "escalate", {"reason": "Needs a senior decision."}).json()
    assert up["status"] == "escalated" and up["escalatedAt"]
    get(client, f"/{alert}/evidence")
    assert post(client, alert, "dismiss", REASON).status_code == 403
    assert post(client, alert, "start-review").status_code == 403
    assert post(client, alert, "dismiss", REASON, SUP).json()["code"] == "evidence_not_reviewed"
    get(client, f"/{alert}/evidence", SUP)
    assert post(client, alert, "resolve", {"assessment": "confirmed", **REASON}, SUP
                ).json()["status"] == "resolved"


def test_a_supervisor_can_take_up_an_escalated_alert(client: TestClient, db: Database,
                                                     alert: str) -> None:
    assert post(client, alert, "escalate", REASON, SUP).status_code == 200  # straight from open
    taken = post(client, alert, "start-review", headers=SUP).json()
    assert (taken["status"], taken["assignedTo"]) == ("under_review", officer(db, "SUP-A"))


def test_no_decision_without_the_newest_evidence(client: TestClient, db: Database,
                                                 alert: str) -> None:
    post(client, alert, "acknowledge")
    post(client, alert, "start-review")
    refused = post(client, alert, "resolve", {"assessment": "confirmed", **REASON})
    assert (refused.status_code, refused.json()["code"]) == (422, "evidence_not_reviewed")
    get(client, f"/{alert}/evidence", SUP)  # someone else reading it does not count
    assert post(client, alert, "dismiss", REASON).status_code == 422
    get(client, f"/{alert}/evidence")
    query(db.owner, "UPDATE detection_evidence SET created_at = now()")  # a newer line
    assert post(client, alert, "dismiss", REASON).status_code == 422
    get(client, f"/{alert}/evidence")
    assert post(client, alert, "dismiss", REASON).status_code == 200


def test_steps_out_of_order_are_refused(client: TestClient, db: Database, alert: str) -> None:
    decide = {"assessment": "confirmed", **REASON}
    for what, body in (("start-review", None), ("resolve", decide), ("dismiss", REASON)):
        response = post(client, alert, what, body)
        assert (response.status_code, response.json()["code"]) == (409, "invalid_transition")
    reviewing(client, alert)
    assert post(client, alert, "acknowledge").json()["code"] == "invalid_transition"
    assert post(client, alert, "dismiss", REASON).status_code == 200
    seen = steps(client, alert)
    for what, body in (("acknowledge", None), ("start-review", None), ("resolve", decide),
                       ("dismiss", REASON), ("escalate", REASON), ("notes", {"note": "late"}),
                       ("assign", {"officerId": officer(db, "SUP-A")})):
        response = post(client, alert, what, body, SUP)
        assert (response.status_code, response.json()["code"]) == (409, "alert_closed")
    assert steps(client, alert) == seen


def test_two_officers_acknowledge_at_once_and_one_succeeds(client: TestClient, db: Database,
                                                           alert: str) -> None:
    with ThreadPoolExecutor(2) as pool:
        codes = sorted(pool.map(lambda who: post(client, alert, "acknowledge", headers=who)
                                .status_code, (DEV, MON2)))
    assert codes == [200, 409] and steps(client, alert) == ["created", "acknowledged"]


# Assignment

def test_assignment_and_its_history(client: TestClient, db: Database, alert: str) -> None:
    one, two = officer(db, "MON-A"), officer(db, "MON-A2")
    assert post(client, alert, "assign", {"officerId": one, "note": "Your wing."}, SUP
                ).json()["assignedTo"] == one
    assert post(client, alert, "acknowledge", headers=MON2).status_code == 403
    assert post(client, alert, "assign", {"officerId": one}, SUP).json()["code"] == (
        "already_assigned")
    assert post(client, alert, "assign", {"officerId": two}, SUP).status_code == 200
    changes = [(h["detail"]["assignedFrom"], h["detail"]["assignedTo"], h["officerId"], h["note"])
               for h in get(client, f"/{alert}/history").json()["history"]
               if h["action"] == "assigned"]
    boss = officer(db, "SUP-A")
    assert changes == [(None, one, boss, "Your wing."), (one, two, boss, None)]
    for value, who, count in (("me", MON2, 1), ("me", DEV, 0), ("none", DEV, 0), (two, DEV, 1)):
        assert len(get(client, f"?assignedTo={value}", who).json()["alerts"]) == count
    names = {o["officerId"] for o in get(client, "/assignees").json()["officers"]}
    assert {one, two, boss} <= names and officer(db, "MON-B") not in names
    assert officer(db, "AUD-A") not in names and officer(db, "OFF-A") not in names


def test_who_may_assign_and_to_whom(client: TestClient, db: Database, alert: str) -> None:
    mine = {"officerId": officer(db, "MON-A")}
    assert post(client, alert, "assign", {"officerId": officer(db, "MON-A2")}).status_code == 403
    for staff in ("MON-B", "AUD-A", "OFF-A"):  # another prison, wrong role, switched off
        refused = post(client, alert, "assign", {"officerId": officer(db, staff)}, SUP)
        assert (refused.status_code, refused.json()["code"]) == (422, "unknown_officer")
    assert post(client, alert, "assign", mine).status_code == 200  # nobody had it
    assert post(client, alert, "assign", {"officerId": officer(db, "MON-A2")}, MON2
                ).status_code == 403  # now somebody does
    post(client, alert, "escalate", REASON)
    assert post(client, alert, "assign", {"officerId": officer(db, "MON-A2")}, SUP
                ).json()["code"] == "needs_supervisor"


def test_only_the_owner_or_a_supervisor_acts(client: TestClient, db: Database,
                                             alert: str) -> None:
    assert post(client, alert, "escalate", REASON).status_code == 403  # nobody's yet
    reviewing(client, alert)
    get(client, f"/{alert}/evidence", MON2)
    for what, body in (("notes", {"note": "hello"}), ("escalate", REASON), ("dismiss", REASON),
                       ("resolve", {"assessment": "confirmed", **REASON})):
        assert post(client, alert, what, body, MON2).status_code == 403
    assert post(client, alert, "notes", {"note": "from above"}, SUP).status_code == 200
    assert actions(db).count("access_refused") == 5


# Security

def test_another_prison_finds_nothing_and_the_attempt_is_logged(
        client: TestClient, db: Database, alert: str) -> None:
    assert get(client, "", OTHER_PRISON).json()["alerts"] == []
    for path in ("", "/evidence", "/history"):
        assert get(client, f"/{alert}{path}", OTHER_PRISON).status_code == 404
    for what, body in (("acknowledge", None), ("start-review", None), ("notes", {"note": "abc"}),
                       ("assign", {"officerId": officer(db, "MON-B")}), ("escalate", REASON),
                       ("dismiss", REASON), ("resolve", {"assessment": "confirmed", **REASON})):
        assert post(client, alert, what, body, OTHER_PRISON).status_code == 404
    refusals = query(db.owner, "SELECT actor, object FROM audit_log "
                     "WHERE action='access_refused'")
    assert refusals == [(officer(db, "MON-B"), f"alert:{alert}")] * 10
    assert steps(client, alert) == ["created"]
    assert get(client, "?prisonId=prison-a").status_code == 200
    assert get(client, "?prisonId=prison-b").status_code == 403


@pytest.mark.parametrize("headers", [{}, {"x-dev-officer": "AUD-A"}, {"x-dev-officer": "ADM-A"},
                                     {"x-dev-officer": "OFF-A"}, {"x-dev-officer": "nobody"}])
def test_every_endpoint_needs_a_permitted_officer(client: TestClient, headers: dict[str, str]
                                                  ) -> None:
    schema = client.get("/openapi.json").json()["paths"]
    tried = 0
    for path, methods in schema.items():
        if not path.startswith(("/v1/alerts", "/v1/incidents")) and not path.endswith("/help"):
            continue
        for method in methods:
            url = path.replace("{alert_id}", str(uuid4())).replace(
                "{incident_id}", str(uuid4())).replace("{call_id}", str(uuid4()))
            assert client.request(method, url, headers=headers, json={}).status_code in (401, 403)
            tried += 1
    assert tried == 23


def test_production_has_no_sign_in_yet(cfg: Settings, db: Database) -> None:
    from vigilvoice.api import create_app
    production = cfg.model_copy(update={"dev_auth": False, "app_env": "production"})
    with TestClient(create_app(production), base_url="http://127.0.0.1",
                    client=("127.0.0.1", 5000)) as c:
        assert get(c).status_code == 401


def test_input_is_checked(client: TestClient, alert: str) -> None:
    reviewing(client, alert)
    for what, body in (("notes", {"note": " a "}), ("notes", {"note": "x" * 2001}),
                       ("notes", {"note": "bad\x00byte"}), ("notes", {"note": "fine", "x": 1}),
                       ("resolve", {"assessment": "guilty", **REASON}),
                       ("dismiss", {"reason": "  "}), ("assign", {"officerId": "me"})):
        assert post(client, alert, what, body).status_code == 422
    for bad in ("?status=new", "?severity=urgent", "?assignedTo=bob", "?cursor=x",
                "?sort=urgent&cursor=9|2026-01-01T00:00:00+00:00|" + str(uuid4()), "?limit=0"):
        assert get(client, bad).status_code == 422
    # Text is stored as text.
    trick = "'; DROP TABLE alerts; --"
    assert post(client, alert, "notes", {"note": trick}).status_code == 200
    assert get(client, f"/{alert}/history").json()["history"][-1]["note"] == trick


def as_api(db: Database, sql: str, prison: str = "prison-a", **params: Any) -> Any:
    async def go() -> Any:
        engine = make_app_engine(db.api, API_ROLE)
        try:
            async with transaction(make_sessions(engine), prison) as s:
                return (await s.execute(text(sql), params)).rowcount  # type: ignore[attr-defined]
        finally:
            await engine.dispose()

    return asyncio.run(go())


@pytest.mark.parametrize("sql", [
    "UPDATE detection_evidence SET quote='other'", "DELETE FROM detection_evidence",
    "UPDATE detections SET explanation='other'", "DELETE FROM detections",
    "UPDATE alerts SET severity='low'", "UPDATE alerts SET detection_id=NULL",
    "UPDATE alerts SET source='help_button'", "DELETE FROM alerts",
    "UPDATE alert_history SET note='other'", "DELETE FROM alert_history",
    "DELETE FROM incidents", "DELETE FROM incident_alerts", "DELETE FROM incident_history",
    "UPDATE incident_history SET note='other'"])
def test_the_api_role_cannot_rewrite_the_record(db: Database, alert: str, sql: str) -> None:
    with pytest.raises(Exception, match="permission denied"):
        as_api(db, sql)


def test_the_database_enforces_the_rules_itself(db: Database, alert: str) -> None:
    with pytest.raises(Exception, match="cannot go from open to resolved"):
        as_api(db, "UPDATE alerts SET status='resolved'")
    assert as_api(db, "UPDATE alerts SET updated_at=now()", prison="prison-b") == 0
    invented = ("INSERT INTO alerts(prison_id,source,detection_id,call_id,category,severity,"
                "start_ms,end_ms,source_at) SELECT prison_id,'ai',id,call_id,category,'critical',"
                "start_ms,end_ms,now() FROM detections")
    with pytest.raises(Exception, match="must match a finding"):
        as_api(db, invented)
    # The worker neither decides nor acts as an officer.
    for sql in ("UPDATE alerts SET status='dismissed'", "DELETE FROM alerts",
                "SELECT * FROM incidents"):
        with pytest.raises(Exception, match="permission denied"):
            query(db.worker, sql)
    with pytest.raises(Exception, match="row-level security"):
        query(db.worker, "INSERT INTO alert_history(alert_id,prison_id,actor,action) "
              "SELECT id,prison_id,'x','resolved' FROM alerts")
    with pytest.raises(Exception, match="row-level security"):
        as_api(db, "INSERT INTO live_events(prison_id,type,payload) "
               "VALUES ('prison-b','alert.created','{}')")
    with pytest.raises(Exception, match="severity follows the finding"):
        query(db.owner, "UPDATE alerts SET severity='critical'")


def test_nothing_changes_if_the_audit_entry_fails(client: TestClient, db: Database, alert: str,
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    real = audit.append

    async def broken(s: Any, actor: str, action: str, *rest: Any) -> None:
        if action == "alert_acknowledged":
            raise OSError("no audit")
        await real(s, actor, action, *rest)

    monkeypatch.setattr("vigilvoice.alerts.audit.append", broken)
    failed = post(client, alert, "acknowledge")
    assert failed.status_code == 503 and "audit" not in failed.text
    assert query(db.owner, "SELECT status, assigned_to FROM alerts") == [("open", None)]
    assert steps(client, alert) == ["created"] and len(events(db)) == 1


def test_the_audit_chain_holds_and_carries_no_officer_text(client: TestClient, db: Database,
                                                           alert: str) -> None:
    reviewing(client, alert)
    post(client, alert, "notes", {"note": "PRIVATE-NOTE"})
    post(client, alert, "dismiss", {"reason": "PRIVATE-REASON"})

    async def rows() -> list[AuditLog]:
        engine = make_engine(db.owner)
        async with transaction(make_sessions(engine)) as s:
            found = list(await s.scalars(select(AuditLog).order_by(AuditLog.seq)))
        await engine.dispose()
        return found

    assert audit.broken_entry(asyncio.run(rows())) is None
    for table in ("audit_log", "live_events"):
        whole = str(query(db.owner, f"SELECT * FROM {table}"))
        assert "PRIVATE" not in whole and WORDS not in whole


# Events

def test_dashboards_hear_of_alerts_without_their_words(
        api: TestClient, live_cfg: Settings, db: Database) -> None:  # noqa: F811
    with feed(api) as mine, feed(api, OTHER_PRISON) as other:
        first = until(mine, "hello")["eventId"]
        until(other, "hello")
        alert_id = make_alert(live_cfg, db)
        created = until(mine, "alert.created")
        assert created == {
            "type": "alert.created", "eventId": created["eventId"], "at": created["at"],
            "alertId": alert_id, "callId": created["callId"], "source": "ai",
            "detectionId": created["detectionId"], "category": "threat", "severity": "high",
            "startMs": 4000, "status": "open", "assignedTo": None}
        post(api, alert_id, "assign", {"officerId": officer(db, "MON-A")}, SUP)
        assert until(mine, "alert.assigned")["assignedTo"] == officer(db, "MON-A")
        post(api, alert_id, "acknowledge")
        assert until(mine, "alert.acknowledged")["status"] == "acknowledged"
        post(api, alert_id, "escalate", {"reason": "SECRET reason"})
        assert until(mine, "alert.escalated")["status"] == "escalated"
        own = make_alert(live_cfg, db, prison="prison-b")
        assert other.receive_json()["alertId"] == own  # the first thing prison-b hears
    with feed(api, after=first) as again:  # nothing is lost by reconnecting
        until(again, "hello")
        assert [again.receive_json()["type"] for _ in range(4)] == [
            "alert.created", "alert.assigned", "alert.acknowledged", "alert.escalated"]
    whole = str(events(db))
    assert "SECRET" not in whole and WORDS not in whole


# Help

def test_a_help_request_is_its_own_kind_of_alert(api: TestClient, db: Database  # noqa: F811
                                                 ) -> None:
    sid = start(api, person(db, privileged=True)).json()["sessionId"]  # even on a private call
    event = str(uuid4())
    url = f"/v1/live-sessions/{sid}/help"
    made = api.post(url, json={"eventId": event}, headers=DEV)
    body = made.json()
    assert made.status_code == 201
    assert (body["source"], body["category"], body["severity"], body["detectionId"]) == (
        "help_button", "help_request", "critical", None)
    again = api.post(url, json={"eventId": event}, headers=DEV)
    assert again.status_code == 200 and again.json()["alertId"] == body["alertId"]
    assert [t for t, _ in events(db)] == ["alert.created"]
    assert events(db)[0][1]["source"] == "help_button"
    assert get(api, f"/{body['alertId']}/evidence").json()["evidence"] == []
    [first, *_] = get(api, f"/{body['alertId']}/history").json()["history"]
    assert first["actor"] == "device:help_button"
    # Nothing was said that an officer must read first.
    post(api, body["alertId"], "acknowledge")
    post(api, body["alertId"], "start-review")
    assert post(api, body["alertId"], "resolve", {
        "assessment": "confirmed", "reason": "Officer attended."}).status_code == 200
    assert "help_alert_created" in actions(db)


def test_help_needs_an_open_call_of_this_prison(api: TestClient, db: Database  # noqa: F811
                                                ) -> None:
    sid = start(api, person(db, privileged=True)).json()["sessionId"]
    url, body = f"/v1/live-sessions/{sid}/help", {"eventId": str(uuid4())}
    assert api.post(url, json=body, headers=OTHER_PRISON).status_code == 404
    assert api.post(url, json={}, headers=DEV).status_code == 422
    api.post(f"/v1/live-sessions/{sid}/end", headers=DEV)
    assert api.post(url, json=body, headers=DEV).json()["code"] == "call_ended"


# Migration

def test_migration_0008_reverses_but_not_once_there_are_alerts(cfg: Settings) -> None:
    for scratch in make_database():
        command.upgrade(scratch.alembic(), "0007")
        call_id, _ = call_with(scratch, THREAT)  # existing records are kept
        before = query(scratch.owner, CATALOG)
        command.upgrade(scratch.alembic(), "0008")
        command.downgrade(scratch.alembic(), "0007")
        assert query(scratch.owner, CATALOG) == before
        command.upgrade(scratch.alembic(), "0008")
        assert query(scratch.owner, "SELECT id::text FROM calls") == [(call_id,)]
        command.upgrade(scratch.alembic(), "head")  # the worker needs the newest tables
        run(cfg.model_copy(update={"worker_database_url": scratch.worker}),
            Scripted(quoting(WORDS, "threat")))
        assert query(scratch.owner, "SELECT count(*) FROM alerts") == [(1,)]
        query(scratch.owner, "UPDATE detections SET details=NULL")  # or 0013 refuses first
        command.downgrade(scratch.alembic(), "0008")
        with pytest.raises(Exception, match="there are alerts"):
            command.downgrade(scratch.alembic(), "0007")
        assert query(scratch.owner, "SELECT version_num FROM alembic_version") == [("0008",)]
