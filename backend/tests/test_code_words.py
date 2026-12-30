"""The officers' code words: exact matching, the list, and what a match raises.

PostgreSQL is real. The AI model is FAKE (test_detection_flow.Scripted), and every phrase and
line is invented.
"""
from __future__ import annotations

import json
from typing import Any

import pytest
from alembic import command
from fastapi.testclient import TestClient

from conftest import DEV, Database, make_database, query
from test_detection_flow import (OTHER_PRISON, SUP, Scripted, add_line, call_with, detections,
                                 jobs, quoting, run)
from vigilvoice.code_words import Entry, find
from vigilvoice.config import Settings
from vigilvoice.detection import ProviderFailure

KN, HI = "ಮಾವಿನ ಹಣ್ಣು", "आम की पेटी"
WORD = {"phrase": "Mango box", "aliases": ["aam ki peti", HI, KN], "language": "mixed",
        "meaning": "a phone brought in", "severity": "high"}


def entry(phrase: str, *aliases: str) -> Entry:
    return Entry("1", phrase, "x", "medium", (phrase, *aliases))


@pytest.mark.parametrize(("line", "quote"), [
    ("Send the MANGO, box today", "MANGO, box"),
    ("kal aam ki peti bhej dena", "aam ki peti"),
    (f"कल {HI}, भेज देना।", HI),
    (f"ನಾಳೆ {KN} ಕಳಿಸು", KN),
])
def test_the_phrase_and_its_aliases_match_as_whole_words(line: str, quote: str) -> None:
    [m] = find([entry("mango box", "aam ki peti", HI, KN)], [(7, line)])
    assert (m.segment_id, m.quote) == (7, quote)


@pytest.mark.parametrize("line", ["the mangos boxed", "mango juice in a box", "boxmango box",
                                  "a mongo box", "", "आम की पेटियां"])
def test_nothing_else_matches(line: str) -> None:
    assert find([entry("mango box", HI)], [(1, line)]) == []


def add(client: TestClient, **changes: Any) -> dict[str, Any]:
    made = client.post("/v1/code-words", headers=SUP, json={**WORD, **changes})
    assert made.status_code == 201, made.text
    body: dict[str, Any] = made.json()
    return body


def test_a_supervisor_keeps_the_list_and_every_change_is_recorded(client: TestClient,
                                                                  db: Database) -> None:
    word = add(client)
    url = f"/v1/code-words/{word['codeWordId']}"
    assert client.post(f"{url}/update", headers=SUP, json={"meaning": "a SIM card"}).json()[
        "meaning"] == "a SIM card"
    off = client.post(f"{url}/update", headers=SUP, json={"active": False}).json()
    assert off["active"] is False
    client.post(f"{url}/update", headers=SUP, json={"active": False})  # changes nothing
    history = client.get(f"{url}/history", headers=DEV).json()["history"]
    assert [h["action"] for h in history] == ["created", "updated", "deactivated"]
    assert history[1]["detail"] == {"meaning": {"from": "a phone brought in", "to": "a SIM card"}}
    listed = client.get("/v1/code-words", headers=DEV).json()
    assert len(listed["codeWords"]) == 1 and listed["canChange"] is False
    # The audit log says who and what, not the secret words.
    log = str(query(db.owner, "SELECT action, detail FROM audit_log"))
    assert "code_word_deactivated" in log and "SIM" not in log and "Mango" not in log


def test_the_list_is_protected(client: TestClient) -> None:
    word = add(client)
    url = f"/v1/code-words/{word['codeWordId']}"
    assert client.post("/v1/code-words", headers=DEV, json=WORD).status_code == 403
    assert client.post(f"{url}/update", headers=DEV, json={"active": False}).status_code == 403
    for headers in ({}, {"x-dev-officer": "AUD-A"}, {"x-dev-officer": "OFF-A"}):
        assert client.get("/v1/code-words", headers=headers).status_code in (401, 403)
    assert client.get("/v1/code-words", headers=OTHER_PRISON).json()["codeWords"] == []
    assert client.get(f"{url}/history", headers=OTHER_PRISON).status_code == 404
    again = client.post("/v1/code-words", headers=SUP, json={**WORD, "phrase": "mango  BOX"})
    assert again.status_code == 409
    for bad in ({"phrase": "?"}, {"language": "fr-FR"}, {"severity": "critical"}, {"extra": 1}):
        assert client.post("/v1/code-words", headers=SUP,
                           json={**WORD, **bad}).status_code == 422


def test_a_match_raises_one_alert_with_its_words_and_source(client: TestClient, cfg: Settings,
                                                            db: Database) -> None:
    word = add(client)
    call_with(db, [("inmate", "Send the mango box on Friday.", "en"),
                   ("outside", "Yes, the mango box.", "en"), ("inmate", "Good.", "en")])
    model = Scripted()
    run(cfg, model)
    [d] = detections(db)
    assert d[:4] == ("code_word", "high", "pending_review", ["inmate", "outside"])
    [alert] = client.get("/v1/alerts", headers=DEV).json()["alerts"]
    one = client.get("/v1/detections?category=code_word", headers=DEV).json()["detections"][0]
    assert one["model"]["provider"] == "dictionary"
    assert "does not show that they were meant as code" in one["explanation"]
    [(details,)] = query(db.owner, "SELECT details FROM detections")
    assert details["source"] == "dictionary" and details["codeWordId"] == word["codeWordId"]
    assert [q for (q,) in query(db.owner, "SELECT quote FROM detection_evidence ORDER BY id")] == [
        "mango box", "mango box"]
    assert client.get("/v1/alerts?category=code_word", headers=DEV).json()["alerts"] == [alert]
    # The model is told what the words mean here, and judges for itself.
    assert "a phone brought in" in model.windows[0].payload()


def test_an_unlisted_or_switched_off_phrase_is_never_called_a_code_word(
        client: TestClient, cfg: Settings, db: Database) -> None:
    word = add(client)
    client.post(f"/v1/code-words/{word['codeWordId']}/update", headers=SUP,
                json={"active": False})
    call_with(db, [("inmate", "Send the mango box.", "en"), ("outside", "The red kite.", "en")])
    run(cfg, Scripted())
    assert detections(db) == []


def test_another_prisons_words_do_not_count(client: TestClient, cfg: Settings,
                                            db: Database) -> None:
    add(client)
    call_with(db, [("inmate", "Send the mango box.", "en")], prison="prison-b")
    model = Scripted()
    run(cfg, model)
    assert detections(db) == [] and "phone brought in" not in model.windows[0].payload()


def test_a_match_does_not_need_the_ai_provider(client: TestClient, cfg: Settings,
                                               db: Database) -> None:
    add(client)
    call_with(db, [("inmate", "Send the mango box.", "en")])
    model = Scripted()
    model.queue = [ProviderFailure("refused", "refused:400")] * 9
    run(cfg, model)
    assert [d[0] for d in detections(db)] == ["code_word"]
    assert jobs(db)[0][1] != "done"  # and the AI's own part is not called finished


def test_windows_that_share_lines_do_not_repeat_an_alert(client: TestClient, cfg: Settings,
                                                         db: Database) -> None:
    add(client)
    call_id, run_id = call_with(db, [("inmate", "Send the mango box.", "en")], source="live",
                                status="processing")
    run(cfg, Scripted(), detection_debounce_s=0)
    for i in range(1, 5):
        add_line(db, run_id, "prison-a", i, "outside", "All right then.", "en")
    run(cfg, Scripted(), detection_debounce_s=0)
    assert len(jobs(db)) == 2  # two windows, and a new worker each time
    assert query(db.owner, "SELECT count(*) FROM alerts WHERE call_id=:c", c=call_id) == [(1,)]
    assert query(db.owner, "SELECT count(*) FROM detection_evidence") == [(1,)]


def test_mild_findings_can_be_kept_without_an_alert(client: TestClient, cfg: Settings,
                                                    db: Database) -> None:
    call_with(db, [("inmate", "You useless fool.", "en"), ("outside", "I feel hopeless.", "en")])

    def answer(window: Any) -> str:
        both = [json.loads(quoting(p, c)(window))["findings"] for p, c in
                (("useless fool", "abuse"), ("I feel hopeless", "distress"))]
        return json.dumps({"findings": both[0] + both[1]})

    run(cfg, Scripted(answer), alert_min_severity="critical")
    assert {d[0] for d in detections(db)} == {"abuse", "distress"}
    [alert] = client.get("/v1/alerts", headers=DEV).json()["alerts"]
    assert query(db.owner, "SELECT category FROM alerts") == [("distress",)] and alert


def test_the_migration_goes_down_and_up_but_not_over_data() -> None:
    maker = make_database()
    scratch = next(maker)
    try:
        command.upgrade(scratch.alembic(), "0014")
        call_with(scratch, [("inmate", "An earlier line.", "en")])
        before = query(scratch.owner, "SELECT id, text FROM transcript_segments")
        command.upgrade(scratch.alembic(), "0016")
        command.downgrade(scratch.alembic(), "0014")
        command.upgrade(scratch.alembic(), "0016")
        assert query(scratch.owner, "SELECT id, text FROM transcript_segments") == before
        query(scratch.owner, "INSERT INTO officers(staff_no,name,role,prison_id) "
              "VALUES ('S','t','supervisor','prison-a')")
        query(scratch.owner, "INSERT INTO code_words(prison_id,phrase,phrase_key,language,meaning,"
              "created_by,updated_by) SELECT prison_id,'a b','a b','en-IN','x y z',id,id "
              "FROM officers LIMIT 1")
        with pytest.raises(Exception, match="holds code words"):
            command.downgrade(scratch.alembic(), "0014")
        assert query(scratch.owner, "SELECT count(*) FROM code_words") == [(1,)]
    finally:
        maker.close()  # type: ignore[attr-defined]
