"""Module 4 incidents on a real PostgreSQL. Findings come from the real worker with a
FAKE model; see test_alerts.py."""
from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from conftest import DEV, Database, query
from test_alerts import (MON2, REASON, WORDS, events, make_alert, officer, post,  # noqa: F401
                         reviewing, second_monitor, steps)
from test_detection_flow import OTHER_PRISON, SUP, actions
from test_live import api, feed, live_cfg, rooms, until  # noqa: F401
from vigilvoice.config import Settings


@pytest.fixture
def two(cfg: Settings, db: Database, client: TestClient) -> list[str]:
    """Two acknowledged alerts, from two calls."""
    found = [make_alert(cfg, db), make_alert(cfg, db, specificity="some")]
    for alert_id in found:
        assert post(client, alert_id, "acknowledge").status_code == 200
    return found


def make(c: TestClient, alerts: list[str], headers: dict[str, str] = DEV, **more: Any) -> Any:
    return c.post("/v1/incidents", headers=headers, json={
        "title": "Threat on two calls", "description": "The same person is named in both.",
        "alertIds": alerts, **more})


def act(c: TestClient, incident: str, what: str, body: Any, headers: dict[str, str] = DEV) -> Any:
    return c.post(f"/v1/incidents/{incident}/{what}", json=body, headers=headers)


def read(c: TestClient, path: str = "", headers: dict[str, str] = DEV) -> Any:
    return c.get(f"/v1/incidents{path}", headers=headers)


def test_an_officer_opens_an_incident_from_related_alerts(client: TestClient, db: Database,
                                                          two: list[str]) -> None:
    made = make(client, two)
    assert made.status_code == 201
    body = made.json()
    me = officer(db, "MON-A")
    assert (body["status"], body["category"], body["severity"], body["assignedTo"],
            body["createdBy"], body["prisonId"]) == ("open", "threat", "high", me, me, "prison-a")
    assert [a["alertId"] for a in body["alerts"]] == two and len(body["callIds"]) == 2
    assert len(body["evidence"]) == 2 and WORDS not in made.text
    assert read(client, f"/{body['incidentId']}").json()["alerts"] == body["alerts"]
    assert steps(client, two[0])[-1] == "incident_linked"
    assert client.get(f"/v1/alerts/{two[0]}", headers=DEV).json()["incidentIds"] == [
        body["incidentId"]]
    [h] = read(client, f"/{body['incidentId']}/history").json()["history"]
    assert (h["action"], h["officerId"], h["detail"]["alertIds"]) == ("created", me, two)
    assert "incident_created" in actions(db)


def test_nothing_opens_an_incident_by_itself(cfg: Settings, db: Database) -> None:
    make_alert(cfg, db)
    assert query(db.owner, "SELECT count(*) FROM incidents") == [(0,)]


def test_only_alerts_taken_up_by_a_person_can_join(cfg: Settings, db: Database,
                                                   client: TestClient, two: list[str]) -> None:
    fresh, theirs = make_alert(cfg, db), make_alert(cfg, db, prison="prison-b")
    assert make(client, [fresh]).json()["code"] == "alert_not_acknowledged"
    for unknown in (theirs, str(uuid4())):  # another prison's looks like none
        refused = make(client, [two[0], unknown])
        assert (refused.status_code, refused.json()["code"]) == (422, "unknown_alert")
    reviewing(client, fresh)
    post(client, fresh, "dismiss", REASON)
    assert make(client, [fresh]).json()["code"] == "alert_dismissed"
    assert make(client, []).status_code == 422
    assert query(db.owner, "SELECT count(*) FROM incidents") == [(0,)]


def test_more_alerts_can_be_linked_once_each(cfg: Settings, db: Database, client: TestClient,
                                             two: list[str]) -> None:
    incident = make(client, two[:1]).json()["incidentId"]
    for _ in range(2):
        body = act(client, incident, "alerts", {"alertIds": two}).json()
        assert [a["alertId"] for a in body["alerts"]] == two
    changes = [h["action"] for h in read(client, f"/{incident}/history").json()["history"]]
    assert changes == ["created", "alert_linked"]
    assert steps(client, two[0]).count("incident_linked") == 1
    [found] = read(client, f"?alertId={two[1]}").json()["incidents"]
    assert found["incidentId"] == incident


def test_details_assignment_and_notes(client: TestClient, db: Database, two: list[str]) -> None:
    incident = make(client, two).json()["incidentId"]
    changed = act(client, incident, "update", {"title": "New title", "severity": "critical"})
    assert (changed.json()["title"], changed.json()["severity"]) == ("New title", "critical")
    assert act(client, incident, "update", {}).status_code == 422
    assert act(client, incident, "update", {"status": "closed"}).status_code == 422
    other = officer(db, "MON-A2")
    assert act(client, incident, "assign", {"officerId": other}).status_code == 403
    assert act(client, incident, "assign", {"officerId": officer(db, "MON-B")}, SUP
               ).json()["code"] == "unknown_officer"
    assert act(client, incident, "assign", {"officerId": other}, SUP
               ).json()["assignedTo"] == other
    assert act(client, incident, "notes", {"note": "No longer mine."}).status_code == 403
    assert act(client, incident, "notes", {"note": "Spoke to the wing."}, MON2).status_code == 200
    rows = read(client, f"/{incident}/history").json()["history"]
    assert [h["action"] for h in rows] == ["created", "updated", "assigned", "note"]
    assert rows[1]["detail"]["before"] == {"title": "Threat on two calls", "severity": "high"}
    assert rows[2]["detail"] == {"assignedFrom": officer(db, "MON-A"), "assignedTo": other}
    assert rows[3]["note"] == "Spoke to the wing."
    # The alerts keep the severity the rules gave them.
    assert {s for s, in query(db.owner, "SELECT severity FROM alerts")} == {"high", "medium"}
    logged = str(query(db.owner, "SELECT detail FROM audit_log"))
    assert "Spoke" not in logged and "New title" not in logged


def test_from_open_to_closed_and_the_evidence_stays(client: TestClient, db: Database,
                                                    two: list[str]) -> None:
    before = query(db.owner, "SELECT * FROM detection_evidence ORDER BY id")
    findings = query(db.owner, "SELECT * FROM detections ORDER BY id")
    incident = make(client, two).json()["incidentId"]

    def move(status: str, reason: str | None = None, who: dict[str, str] = DEV) -> Any:
        return act(client, incident, "status", {"status": status, "reason": reason}, who)

    assert move("in_progress").json()["status"] == "in_progress"
    assert move("resolved").json()["code"] == "reason_required"
    done = move("resolved", "Both men were moved apart by agreement.").json()
    assert (done["status"], done["closureReason"]) == (
        "resolved", "Both men were moved apart by agreement.") and done["resolvedAt"]
    assert move("closed", "Finished.").status_code == 403  # a supervisor closes
    assert move("in_progress", "New call.").status_code == 403
    again = move("in_progress", "New call.", SUP).json()
    assert (again["closureReason"], again["resolvedAt"]) == (None, None)
    closed = move("closed", "Finished.", SUP).json()
    assert closed["status"] == "closed" and closed["closedAt"]
    for what, body in (("notes", {"note": "late"}), ("update", {"title": "late"}),
                       ("alerts", {"alertIds": two}), ("status", {"status": "in_progress",
                                                                  "reason": "again"})):
        assert act(client, incident, what, body, SUP).json()["code"] == "incident_closed"
    # The first resolution is still in the history.
    notes = [(h["fromStatus"], h["toStatus"], h["note"]) for h in read(
        client, f"/{incident}/history").json()["history"] if h["action"] == "status_changed"]
    assert notes[1] == ("in_progress", "resolved", "Both men were moved apart by agreement.")
    assert notes[-1] == ("in_progress", "closed", "Finished.") and len(notes) == 4
    assert query(db.owner, "SELECT * FROM detection_evidence ORDER BY id") == before
    assert query(db.owner, "SELECT * FROM detections ORDER BY id") == findings


def test_steps_out_of_order_are_refused(client: TestClient, db: Database, two: list[str]) -> None:
    incident = make(client, two).json()["incidentId"]
    act(client, incident, "status", {"status": "resolved", **REASON})
    twice = act(client, incident, "status", {"status": "resolved", **REASON})
    assert (twice.status_code, twice.json()["code"]) == (409, "invalid_transition")
    assert act(client, incident, "status", {"status": "open"}).status_code == 422
    act(client, incident, "status", {"status": "closed", **REASON}, SUP)
    with pytest.raises(Exception, match="closed incident cannot change"):
        query(db.owner, "UPDATE incidents SET title='other'")


def test_lists_filters_and_pages(client: TestClient, db: Database, two: list[str]) -> None:
    ids = [make(client, two[:1], title=f"Incident {i}").json()["incidentId"] for i in range(3)]
    page = read(client, "?limit=2").json()
    rest = client.get("/v1/incidents", headers=DEV,
                      params={"limit": 2, "cursor": page["nextCursor"]}).json()
    assert [i["incidentId"] for i in page["incidents"] + rest["incidents"]] == ids[::-1]
    assert rest["nextCursor"] is None
    act(client, ids[0], "status", {"status": "resolved", **REASON})
    for query_string, count in (("status=resolved", 1), ("status=open&status=resolved", 3),
                                ("severity=low", 0), ("category=threat", 3), ("assignedTo=me", 3),
                                (f"assignedTo={officer(db, 'SUP-A')}", 0)):
        assert len(read(client, f"?{query_string}").json()["incidents"]) == count


def test_another_prison_finds_no_incident(client: TestClient, db: Database, two: list[str]
                                          ) -> None:
    incident = make(client, two).json()["incidentId"]
    assert read(client, "", OTHER_PRISON).json()["incidents"] == []
    assert read(client, "?prisonId=prison-a", OTHER_PRISON).status_code == 403
    for path in ("", "/history"):
        assert read(client, f"/{incident}{path}", OTHER_PRISON).status_code == 404
    for what, body in (("notes", {"note": "abc"}), ("update", {"title": "abc"}),
                       ("assign", {"officerId": officer(db, "MON-B")}),
                       ("alerts", {"alertIds": two}),
                       ("status", {"status": "closed", **REASON})):
        assert act(client, incident, what, body, OTHER_PRISON).status_code == 404
    assert make(client, two, OTHER_PRISON).status_code == 422
    assert actions(db).count("access_refused") == 8


def test_dashboards_hear_of_incidents(api: TestClient, live_cfg: Settings,  # noqa: F811
                                      db: Database) -> None:
    alert_id = make_alert(live_cfg, db)
    post(api, alert_id, "acknowledge")
    with feed(api) as mine, feed(api, OTHER_PRISON) as other:
        until(mine, "hello")
        until(other, "hello")
        incident = make(api, [alert_id], title="SECRET title").json()["incidentId"]
        created = until(mine, "incident.created")
        assert (created["incidentId"], created["status"]) == (incident, "open")
        assert "callId" not in created
        act(api, incident, "status", {"status": "resolved", "reason": "SECRET reason"})
        assert until(mine, "incident.status_changed")["status"] == "resolved"
        own = make_alert(live_cfg, db, prison="prison-b")
        assert other.receive_json()["alertId"] == own
    assert "SECRET" not in str(events(db))
