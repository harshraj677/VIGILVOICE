"""The intelligence report, exact quotes, a second analysis and migration 0014.

A real PostgreSQL and the real worker with a FAKE model (see test_detection_flow.py), so
nothing here says how well a model judges. All conversations are invented.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest
from alembic import command
from fastapi.testclient import TestClient

from conftest import DEV, Database, make_database, query
from test_detection import finding, line
from test_detection_flow import (KN_COERCION, OTHER_PRISON, SUP, THREAT, Scripted, actions,
                                 call_with, detections, jobs, quoting, run)
from test_live import CATALOG
from vigilvoice.config import Settings
from vigilvoice.detection import (LONGEST_WORD_MS, FullOutput, Line, ProviderFailure, Reply,
                                  Window, asked, assess, check, inline, language_of, locate,
                                  place, spoken)

SAID = "my friends will break his legs"
LONG = f"Listen to me. Tell Ravi that {SAID}. They know where he lives."


def words(text: str, step: int = 500) -> list[dict[str, Any]]:
    return [{"text": w, "startMs": i * step, "endMs": i * step + step - 50}
            for i, w in enumerate(text.split(" "))]


def one_line(text: str, times: bool = True) -> Line:
    said = words(text)
    return Line(1, "unknown", 0, said[-1]["endMs"], text, "en",
                words=tuple((w["text"], w["startMs"], w["endMs"]) for w in said) if times else ())


def full(text_or_lines: str | list[Line], *findings: dict[str, Any], **more: Any) -> Any:
    lines = [one_line(text_or_lines)] if isinstance(text_or_lines, str) else text_or_lines
    return check(Window("c", tuple(lines), full=True),
                 Reply(json.dumps({"findings": list(findings), **more}, ensure_ascii=False)))


# Where the words are, and when they were said

def test_a_quote_is_found_in_the_original_text_of_every_script() -> None:
    for text, quote, exact in (
            (LONG, "MY FRIENDS, will break his legs!", SAID),
            (KN_COERCION, "statement ಕೊಟ್ರೆ ಸರಿ ಇರಲ್ಲ", "statement ಕೊಟ್ರೆ ಸರಿ ಇರಲ್ಲ"),
            ("उसको बोल देना, गवाही दी तो ठीक नहीं होगा।", "गवाही दी", "गवाही दी"),
            ("Usko bol dena, गवाही mat dena ಆಯ್ತಾ?", "गवाही mat dena ಆಯ್ತಾ", "गवाही mat dena ಆಯ್ತಾ")):
        span = locate(quote, text)
        assert span and text[span[0]:span[1]] == exact
    for text, quote in ((LONG, "break his leg"), (LONG, "friends break his legs"), (LONG, "..."),
                        (KN_COERCION, "ಕೊಟ್")):
        assert locate(quote, text) is None


def test_the_place_counts_as_javascript_does() -> None:
    text = "😀 he said 😡 stop it now"
    found = place("stop it", one_line(text))
    assert found and text.encode("utf-16-le")[found.start * 2:found.end * 2].decode(
        "utf-16-le") == "stop it"


def test_word_times_are_used_only_when_they_can_be_trusted() -> None:
    good = one_line(LONG)
    span = locate(SAID, LONG)
    assert span
    start, end, timing = spoken(good, span)
    assert (start, end, timing) == (6 * 500, 11 * 500 + 450, "word")  # the 7th to the 12th word
    whole = (good.start_ms, good.end_ms, "provider")
    assert spoken(one_line(LONG, times=False), span) == whole

    def with_words(words_: Any) -> Any:
        return spoken(Line(1, "unknown", 0, good.end_ms, LONG, "en", words=words_), span)

    w = good.words
    for bad in (w[:-1],  # a word is missing
                (*w[:7], (w[7][0], 90_000, 90_100), *w[8:]),  # a quoted word outside the line
                (*w[:7], (w[7][0], 100, 200), *w[8:]),  # the quote runs backwards
                (*w[:5], (w[5][0], 5000, 5100), *w[6:])):  # the word before it comes after it
        assert with_words(bad) == whole
    # A wrong time far from the quote says nothing about the quote.
    assert with_words((*w[:1], (w[1][0], 90_000, 90_100), *w[2:])) == (start, end, "word")


def test_the_end_of_a_quote_is_the_end_of_its_last_word() -> None:
    text = "I will hurt him. Tomorrow."
    said = (("I", 0, 200), ("will", 200, 400), ("hurt", 400, 700), ("him.", 700, 9000),
            ("Tomorrow.", 9000, 9500))  # a long silence, counted to the last word
    for given in (said, tuple((w.strip("."), a, b) for w, a, b in said)):  # or without signs
        one = Line(1, "unknown", 0, 9500, text, "en", words=given)
        assert spoken(one, (2, 15)) == (200, 700 + LONGEST_WORD_MS, "word")
        assert spoken(one, (17, 25)) == (9000, 9500, "word")


def test_the_language_of_a_quote_follows_its_letters() -> None:
    assert language_of("सुरेश को मार देंगे", "en") == "hi"
    assert language_of("ಕೈ ಮುರಿಯುತ್ತೇನೆ", "hi-IN") == "kn"
    assert language_of("ಕೈ ಮುರಿಯುತ್ತೇನೆ", "kn-IN") == "kn-IN"
    assert language_of("धमकी", "mr") == "mr"  # the letters are those of Marathi too
    assert language_of("usko maar denge", "hi") == "hi" and language_of("100", None) is None


# What the model may and may not say

def test_names_and_times_must_have_been_said() -> None:
    [f] = full(LONG, finding(("s1", SAID), target="Ravi", time_reference="on Monday night",
                             uncertainty=" ", review_steps=["Listen again."])).findings
    assert (f.target, f.time_reference, f.uncertainty) == ("Ravi", None, None)
    assert f.review_steps == ["Listen again."]


def test_a_translation_is_kept_with_its_doubt_and_only_when_it_is_one() -> None:
    kn = [line(2, KN_COERCION, lang="kn")]
    e = {"segment_id": "s2", "quote": "ಸರಿ ಇರಲ್ಲ", "translation": "it will not be good",
         "translation_unsure": True}
    [f] = full(kn, {**finding(), "evidence": [e]}).findings
    assert (f.proofs[0].translation, f.proofs[0].translation_unsure) == ("it will not be good", True)
    same = {"segment_id": "s1", "quote": SAID, "translation": SAID.capitalize(),
            "translation_unsure": True}
    [g] = full(LONG, {**finding(), "evidence": [same]}).findings
    assert (g.proofs[0].translation, g.proofs[0].translation_unsure) == (None, False)


def test_checks_are_about_this_call_and_name_a_time_not_an_id() -> None:
    [f] = full([line(101, SAID)], finding(("s101", SAID), review_steps=[
        "Listen to s101 again.", "Monitor future calls.",
        "Have the visit on Thursday confirmed."])).findings
    at = line(101, SAID).start_ms // 1000
    assert f.review_steps == [f"Listen to the line at {at // 60}:{at % 60:02} again.",
                              "Have the visit on Thursday confirmed."]


def test_a_summary_belongs_to_a_finished_transcript() -> None:
    made = full(LONG, summary=" They spoke. ", limits="")
    assert (made.summary, made.limits) == ("They spoke.", None)
    with pytest.raises(Exception, match="schema"):
        check(Window("c", (one_line(LONG),)), Reply('{"findings": [], "summary": "x"}'))


def test_the_request_asks_for_every_field_without_limits_of_length() -> None:
    schema = asked(inline(FullOutput.model_json_schema()))
    found = schema["properties"]["findings"]["items"]
    assert set(found["required"]) == set(found["properties"]) and "summary" in schema["required"]
    text = json.dumps(schema)
    assert not [w for w in ("maxLength", "minLength", "maxItems", "anyOf", "$ref") if w in text]


@pytest.mark.parametrize(("facts", "level", "reason"), [
    # category, specificity, immediacy, certainty, incomplete, explicitness
    (("planned_violence", "high", "now", "high", False, "explicit"), "critical", "plain words"),
    (("planned_violence", "high", "now", "high", False, "implied"), "high", "only implied"),
    (("escape", "high", "now", "high", False, "unclear"), "medium", "could mean something else"),
    (("threat", "high", "now", "high", False, "explicit"), "high", "who, where"),
    (("threat", "high", "now", "low", False, "explicit"), "medium", "uncertain"),
    (("threat", "high", "now", "high", True, "explicit"), "medium", "missing"),
    (("threat", "none", "none", "high", False, "explicit"), "medium", "plain words"),
    (("threat", "none", "none", "high", False, "implied"), "low", "Vague"),
    (("abuse", "high", "now", "high", False, "explicit"), "medium", "Some detail"),
    (("abuse", "none", "none", "high", False, "explicit"), "low", "Vague"),
    (("distress", "none", "now", "low", True, "unclear"), "critical", "danger"),
])
def test_severity_has_a_documented_reason(facts: tuple[Any, ...], level: str, reason: str) -> None:
    got = assess(*facts)
    assert got[0] == level and reason in got[1]


# The report

SPEECH = [("outside", "How is mother?", "en"), ("inmate", KN_COERCION, "kn"),
          ("outside", "Do not say that.", "en"), ("inmate", "Fine. Send the shirts.", "en")]


def telling(**more: Any) -> Callable[[Window], str]:
    """A finding in the Kannada line, as version 2 of the prompt gives it."""
    def answer(w: Window) -> str:
        said = next(x for x in w.lines if x.lang == "kn")
        f = finding(category="coercion", specificity="high", certainty="high",
                    explicitness="implied", target="statement", time_reference="tomorrow",
                    uncertainty="Whose statement is not said.", review_steps=["Hear line 2 again."],
                    **more)
        f["evidence"] = [{"segment_id": f"s{said.segment_id}", "quote": "statement ಕೊಟ್ರೆ ಸರಿ ಇರಲ್ಲ",
                          "translation": "if he gives a statement it will not go well",
                          "translation_unsure": True}]
        out: dict[str, Any] = {"findings": [f]}
        if w.full:
            out |= {"summary": "A warning is passed on.", "limits": "One word may be misheard."}
        return json.dumps(out, ensure_ascii=False)
    return answer


def report(c: TestClient, call: str, headers: dict[str, str] = DEV) -> Any:
    return c.get(f"/v1/calls/{call}/report", headers=headers)


def test_the_report_answers_every_question_from_the_transcript(
        cfg: Settings, db: Database, client: TestClient) -> None:
    call, run_id = call_with(db, SPEECH)
    run(cfg, Scripted(telling()))
    r = report(client, call).json()
    assert (r["recording_id"], r["transcript_id"], r["analysis"]) == (call, run_id, "done")
    assert r["conversation_summary"] == "A warning is passed on."
    assert r["overall_risk"] == "high" and "who, where" in r["overall_risk_reason"]
    assert r["language"] == ["en", "kn"] and r["requires_human_review"] is True
    assert r["threat_categories"] == [{"category": "coercion", "findings": 1,
                                       "highest_severity": "high"}]
    assert "One word may be misheard." in r["uncertainty_notes"]
    [f] = r["findings"]
    [e] = f["evidence"]
    assert e["evidence_text"] == KN_COERCION[e["mark"]["start"]:e["mark"]["end"]]
    assert e["translated_evidence"].startswith("if he gives") and e["translation_uncertain"]
    assert (e["speaker_id"], e["start_time"], e["end_time"], e["timing"]) == (
        "inmate", 4.0, 7.5, "provider")
    assert [x["text"] for x in f["context_before"]] == ["How is mother?"]
    assert [x["text"] for x in f["context_after"]] == ["Do not say that.", "Fine. Send the shirts."]
    assert (f["mentioned_target"], f["time_reference"]) == ("statement", None)  # nobody said a time
    assert f["alternative_interpretation"] and f["contextual_explanation"]
    assert f["verdict"] == "not_verified" and f["alert_id"] and f["review_status"] == "open"
    assert any("whole line" in n for n in f["uncertainty_notes"])
    assert any("translation" in s for s in f["recommended_review_actions"])
    assert "Hear line 2 again." in r["recommended_review_actions"]
    assert actions(db)[-1] == "intelligence_report_open"
    logged = query(db.owner, "SELECT detail::text FROM audit_log ORDER BY seq DESC LIMIT 1")[0][0]
    assert "ಕೊಟ್ರೆ" not in logged


def test_a_long_recorded_line_gives_the_time_of_the_words(cfg: Settings, db: Database,
                                                           client: TestClient) -> None:
    call, run_id = call_with(db, [("unknown", LONG, "en")], status="processing")
    said = words(LONG)
    query(db.owner, "ALTER TABLE transcript_segments DISABLE TRIGGER USER")
    query(db.owner, "UPDATE transcript_segments SET words=CAST(:w AS jsonb), end_time_ms=:e,"
          "speaker_label='Speaker 1'", w=json.dumps(said), e=said[-1]["endMs"])
    query(db.owner, "ALTER TABLE transcript_segments ENABLE TRIGGER USER")
    query(db.owner, "UPDATE transcripts SET status='completed', is_current=true, full_text='x',"
          "completed_at=now() WHERE id=:r", r=run_id)
    run(cfg, Scripted(quoting(SAID, "threat", "high")))
    e = report(client, call).json()["findings"][0]["evidence"][0]
    assert (e["evidence_text"], e["start_time"], e["end_time"], e["timing"], e["speaker_id"]) == (
        SAID, 3.0, 5.95, "word", "Speaker 1")
    [a] = client.get("/v1/alerts", headers=DEV).json()["alerts"]
    assert (a["startMs"], a["endMs"]) == (3000, 5950)  # not 0:00, where the line begins


def test_a_quote_that_is_not_in_its_line_is_never_shown(cfg: Settings, db: Database,
                                                        client: TestClient) -> None:
    call, _ = call_with(db, THREAT)
    run(cfg, Scripted(quoting("I will break his legs", "threat")))
    query(db.owner, "UPDATE detection_evidence SET quote='we attack tonight'")
    r = report(client, call)
    assert "attack" not in r.text and r.json()["findings"] == []
    assert r.json()["quotes_left_out"] == 1 and r.json()["overall_risk"] is None
    listed = client.get("/v1/alerts?quotes=true", headers=DEV)
    assert "attack" not in listed.text and listed.json()["alerts"][0]["preview"] is None


def test_nothing_found_is_not_called_safe_and_a_failure_is_not_called_nothing(
        cfg: Settings, db: Database, client: TestClient) -> None:
    calm, _ = call_with(db, THREAT)
    run(cfg, Scripted())
    r = report(client, calm).json()
    assert r["overall_risk"] is None and "can miss" in r["overall_risk_reason"]
    failed, _ = call_with(db, THREAT)
    fake = Scripted()
    fake.queue = [ProviderFailure("refused", "refused:400")]
    run(cfg, fake)
    r = report(client, failed).json()
    assert r["analysis"] == "incomplete" and r["overall_risk_reason"].startswith("Not assessed")


def test_an_officers_false_alarm_leaves_the_overall_risk(cfg: Settings, db: Database,
                                                        client: TestClient) -> None:
    call, _ = call_with(db, SPEECH)
    run(cfg, Scripted(telling()))
    decide(client, report(client, call).json()["findings"][0]["alert_id"])
    r = report(client, call).json()
    assert r["findings"][0]["verdict"] == "officer_false_alarm"
    assert r["overall_risk"] is None and r["threat_categories"] == []
    assert "false alarm" in r["overall_risk_reason"] and r["requires_human_review"] is False


def test_who_may_read_a_report(cfg: Settings, db: Database, client: TestClient) -> None:
    call, _ = call_with(db, SPEECH)
    run(cfg, Scripted(telling()))
    assert report(client, call, OTHER_PRISON).status_code == 404
    for staff in ("AUD-A", "ADM-A"):
        for r in (report(client, call, {"x-dev-officer": staff}),
                  client.post(f"/v1/calls/{call}/analyse", headers={"x-dev-officer": staff})):
            assert r.status_code == 403
    assert report(client, call, {}).status_code == 401
    assert client.post(f"/v1/calls/{call}/analyse", headers=OTHER_PRISON).status_code == 404
    query(db.owner, "UPDATE calls SET monitored=false WHERE id=:c", c=call)  # as a private call
    r = report(client, call)
    assert r.json()["analysis"] == "not_analysed" and r.json()["findings"] == []
    assert "ಕೊಟ್ರೆ" not in r.text and "will not go well" not in r.text  # quote, translation
    assert r.json()["conversation_summary"] is None
    refused = client.post(f"/v1/calls/{call}/analyse", headers=DEV)
    assert (refused.status_code, refused.json()["code"]) == (409, "analysis_not_monitored")


def test_the_alert_list_shows_words_only_when_asked_and_records_it(
        cfg: Settings, db: Database, client: TestClient) -> None:
    call_with(db, SPEECH)
    run(cfg, Scripted(telling()))
    assert "preview" not in client.get("/v1/alerts", headers=DEV).json()["alerts"][0]
    [a] = client.get("/v1/alerts?quotes=true", headers=DEV).json()["alerts"]
    p = a["preview"]
    assert p["quote"] in KN_COERCION and p["translation"] and p["translationUnsure"] is True
    assert (p["startMs"], p["speaker"], p["quotes"]) == (4000, "inmate", 1) and p["explanation"]
    [(action, detail)] = query(db.owner, "SELECT action, detail FROM audit_log ORDER BY seq DESC "
                               "LIMIT 1")
    assert (action, detail) == ("alert_quotes_shown", {"alertIds": [a["alertId"]]})
    other = client.get("/v1/alerts?quotes=true", headers=OTHER_PRISON).json()
    assert other["alerts"] == []


def test_the_preview_has_every_quote_with_its_times_and_the_reason(
        cfg: Settings, db: Database, client: TestClient) -> None:
    call_with(db, [("inmate", f"Tell Ravi that {SAID}.", "en"),
                   ("inmate", f"I mean it, {SAID}.", "en")])

    def answer(w: Window) -> str:
        return json.dumps({"findings": [finding(
            *((f"s{x.segment_id}", SAID) for x in w.lines), category="threat")]})

    run(cfg, Scripted(answer))
    [a] = client.get("/v1/alerts?quotes=true", headers=DEV).json()["alerts"]
    p = a["preview"]
    assert [(x["quote"], x["startMs"], x["endMs"]) for x in p["words"]] == [
        (SAID, 0, 3500), (SAID, 4000, 7500)]
    assert p["quotes"] == 2 and p["quote"] == SAID and p["explanation"] and p["severityReason"]
    [same] = client.get(f"/v1/alerts?quotes=true&detectionId={a['detectionId']}",
                        headers=DEV).json()["alerts"]
    assert same["preview"] == p


def test_the_evidence_says_where_the_words_are(cfg: Settings, db: Database,
                                               client: TestClient) -> None:
    call_with(db, SPEECH)
    run(cfg, Scripted(telling()))
    [a] = client.get("/v1/alerts", headers=DEV).json()["alerts"]
    for path in (f"/v1/alerts/{a['alertId']}/evidence",
                 f"/v1/detections/{a['detectionId']}/evidence"):
        body = client.get(path, headers=DEV).json()
        [e] = body["evidence"]
        text = next(x["text"] for x in body["context"] if x["quoted"])
        assert text[e["mark"]["start"]:e["mark"]["end"]] == e["quote"]


# Asking for another analysis

def again(c: TestClient, call: str) -> Any:
    return c.post(f"/v1/calls/{call}/analyse", headers=DEV)


def decide(c: TestClient, alert: str) -> None:
    for step in ("acknowledge", "start-review"):
        assert c.post(f"/v1/alerts/{alert}/{step}", headers=DEV).status_code == 200
    assert c.get(f"/v1/alerts/{alert}/evidence", headers=DEV).status_code == 200
    assert c.post(f"/v1/alerts/{alert}/dismiss", json={"reason": "Advice about his case."},
                  headers=DEV).status_code == 200


def test_a_call_analysed_before_gets_its_details_without_a_second_alert(
        cfg: Settings, db: Database, client: TestClient) -> None:
    call, _ = call_with(db, SPEECH)
    run(cfg, Scripted(quoting("statement ಕೊಟ್ರೆ ಸರಿ ಇರಲ್ಲ", "coercion", "high")))  # as version 1
    old = report(client, call).json()
    assert old["outdated"] and old["can_analyse_again"]
    assert old["findings"][0]["evidence"][0]["translated_evidence"] is None
    assert again(client, call).status_code == 202
    assert again(client, call).json()["code"] == "analysis_waiting"
    assert report(client, call).json()["analysis"] == "in_progress"
    run(cfg, Scripted(telling()))
    new = report(client, call).json()
    assert not new["outdated"] and new["conversation_summary"]
    [f] = new["findings"]
    assert f["finding_id"] == old["findings"][0]["finding_id"]
    assert f["evidence"][0]["translated_evidence"] and f["explicitness"] == "implied"
    assert query(db.owner, "SELECT run, status FROM detection_jobs ORDER BY id") == [
        (1, "done"), (2, "done")]
    assert query(db.owner, "SELECT count(*) FROM alerts") == [(1,)]
    assert "analysis_requested" in actions(db)
    run(cfg, Scripted(telling()))
    assert len(jobs(db)) == 2  # asked once, done once


def test_what_an_officer_has_judged_is_not_raised_again(cfg: Settings, db: Database,
                                                        client: TestClient) -> None:
    call, _ = call_with(db, [("unknown", LONG + " And bring the phone inside the rice.", "en")])
    run(cfg, Scripted(quoting(SAID, "threat")))
    decide(client, report(client, call).json()["findings"][0]["alert_id"])
    assert again(client, call).status_code == 202
    run(cfg, Scripted(quoting(SAID, "threat")))
    assert query(db.owner, "SELECT count(*) FROM alerts") == [(1,)]
    # The same line, but another concern: that is new.
    assert again(client, call).status_code == 202
    run(cfg, Scripted(quoting("the phone inside the rice", "prohibited_activity")))
    assert sorted(d[0] for d in detections(db)) == ["prohibited_activity", "threat"]


def about(*said: tuple[str, str], category: str = "threat", specificity: str = "some"
          ) -> Callable[[Window], str]:
    """A finding for each (target, quote) that a line says."""
    def answer(w: Window) -> str:
        return json.dumps({"findings": [
            finding((f"s{x.segment_id}", quote), category=category, target=target,
                    specificity=specificity)
            for target, quote in said for x in w.lines if quote in x.text], "summary": "Talk."})
    return answer


BOTH = ("I will break Ravi's legs, and tell Suresh that he will not wake up tomorrow.")
ONE = ("Ravi", "I will break Ravi's legs")
TWO = ("Suresh", "he will not wake up tomorrow")


def test_a_new_threat_in_a_line_that_was_judged_is_raised(cfg: Settings, db: Database,
                                                          client: TestClient) -> None:
    """The line has no word times, so both threats have the time of the whole line. Before,
    the decision on the first one kept the second one from ever being raised."""
    call, _ = call_with(db, [("unknown", BOTH, "en")])
    run(cfg, Scripted(about(ONE)))
    decide(client, report(client, call).json()["findings"][0]["alert_id"])
    assert again(client, call).status_code == 202
    run(cfg, Scripted(about(ONE, TWO)))
    r = report(client, call).json()
    assert {(f["mentioned_target"], f["verdict"]) for f in r["findings"]} == {
        ("Ravi", "officer_false_alarm"), ("Suresh", "not_verified")}
    assert query(db.owner, "SELECT count(*) FROM alerts") == [(2,)]
    # The one that was held back is in the audit log, and the decision is as it was.
    [(detail,)] = query(db.owner, "SELECT detail FROM audit_log "
                        "WHERE action='detection_not_raised_again'")
    assert detail["category"] == "threat" and len(detail["decided"]) == 1
    assert query(db.owner, "SELECT closure_reason FROM alerts WHERE status='dismissed'") == [
        ("Advice about his case.",)]


def test_a_finding_that_is_not_made_again_stays_open_and_says_so(
        cfg: Settings, db: Database, client: TestClient) -> None:
    call, _ = call_with(db, [("inmate", ONE[1], "en"),
                               ("inmate", f"Tell Suresh {TWO[1]}.", "en")])
    run(cfg, Scripted(about(ONE, TWO)))
    assert not any(f["not_found_again"] for f in report(client, call).json()["findings"])
    history = query(db.owner, "SELECT * FROM alert_history ORDER BY id")
    assert again(client, call).status_code == 202
    assert not any(f["not_found_again"] for f in report(client, call).json()["findings"])
    run(cfg, Scripted(about(ONE)))
    found = {f["mentioned_target"]: f for f in report(client, call).json()["findings"]}
    assert found["Ravi"]["not_found_again"] is False
    gone = found["Suresh"]
    assert gone["not_found_again"] and gone["verdict"] == "not_verified"
    assert gone["review_status"] == "open" and "stays open" in gone["uncertainty_notes"][0]
    listed = {a["preview"]["target"]: a["preview"]["notFoundAgain"] for a in
              client.get("/v1/alerts?quotes=true", headers=DEV).json()["alerts"]}
    assert listed == {"Ravi": False, "Suresh": True}
    assert query(db.owner, "SELECT * FROM alert_history ORDER BY id") == history
    decide(client, gone["alert_id"])  # then it is no longer in question
    found = {f["mentioned_target"]: f for f in report(client, call).json()["findings"]}
    assert not found["Suresh"]["not_found_again"]


def test_the_same_words_in_two_categories_name_each_other(cfg: Settings, db: Database,
                                                          client: TestClient) -> None:
    call, _ = call_with(db, THREAT)

    def answer(w: Window) -> str:
        said = f"s{w.lines[1].segment_id}"
        return json.dumps({"findings": [
            finding((said, "I will break his legs"), category="threat"),
            finding((said, "break his legs when I get out"), category="planned_violence")]})

    run(cfg, Scripted(answer))
    found = report(client, call).json()["findings"]
    assert {(f["threat_category"], *f["also_flagged_as"]) for f in found} == {
        ("threat", "planned_violence"), ("planned_violence", "threat")}
    assert query(db.owner, "SELECT count(*) FROM alerts") == [(2,)]  # neither is hidden


def test_a_failed_analysis_can_be_asked_for_again_and_finishes_the_call(
        cfg: Settings, db: Database, client: TestClient) -> None:
    call, _ = call_with(db, THREAT)
    fake = Scripted()
    fake.queue = [ProviderFailure("transient", "transient:503")] * 3
    run(cfg, fake)
    assert query(db.owner, "SELECT status FROM calls") == [("analysing",)]
    spent = query(db.owner, "SELECT sum(attempts) FROM detection_jobs")
    assert again(client, call).status_code == 202
    run(cfg, Scripted(telling_nothing))
    assert query(db.owner, "SELECT status FROM calls") == [("complete",)]
    r = report(client, call).json()
    assert r["analysis"] == "done" and r["conversation_summary"] == "Ordinary talk."
    # What the failed tries cost still counts toward the day's limit.
    assert query(db.owner, "SELECT sum(attempts) FROM detection_jobs")[0][0] == spent[0][0] + 1
    states = client.get(f"/v1/calls/{call}/analysis", headers=DEV).json()
    assert (states["analysis"], states["jobCounts"]["failed"]) == ("done", 0)
    totals = client.get("/v1/dashboard/summary", headers=SUP).json()["recordings"]
    assert totals["analysed"] == 1


def telling_nothing(w: Window) -> str:
    return json.dumps({"findings": [], "summary": "Ordinary talk.", "limits": ""})


def test_there_must_be_a_finished_transcript(db: Database, client: TestClient) -> None:
    call, _ = call_with(db, THREAT, source="live", status="processing")
    assert again(client, call).json()["code"] == "analysis_no_transcript"
    assert report(client, call).json()["analysis"] == "not_started"


# The database

def test_what_each_role_may_change(cfg: Settings, db: Database) -> None:
    call_with(db, SPEECH)
    run(cfg, Scripted(telling()))
    for sql in ("UPDATE detection_evidence SET quote='other'",
                "UPDATE calls SET analysis_requested_at=now()"):
        with pytest.raises(Exception, match="permission denied"):
            query(db.worker, sql)
    for sql in ("UPDATE detection_jobs SET summary='x'", "UPDATE detections SET target='x'",
                "UPDATE detection_evidence SET translation='x'"):
        with pytest.raises(Exception, match="permission denied"):
            query(db.api, sql)
    query(db.owner, "UPDATE detections SET status='reviewed', review_outcome='concern', "
          "reviewed_by=(SELECT id FROM officers WHERE staff_no='SUP-A'), reviewed_at=now(), "
          "review_note='seen'")
    query(db.worker, "UPDATE detection_evidence SET translation='changed later'")
    query(db.worker, "UPDATE detections SET explanation='changed later'")
    assert query(db.owner, "SELECT count(*) FROM detection_evidence WHERE translation LIKE "
                 "'changed%'") == [(0,)]
    assert query(db.owner, "SELECT count(*) FROM detections WHERE explanation LIKE "
                 "'changed%'") == [(0,)]


def test_migration_0014_reverses_but_not_once_there_is_a_summary() -> None:
    for scratch in make_database():
        command.upgrade(scratch.alembic(), "0008")
        call_with(scratch, THREAT)
        query(scratch.owner, "INSERT INTO detection_jobs(call_id,prison_id,transcript_id,kind,"
              "first_index,last_index,provider,model_name,prompt_version) SELECT call_id,"
              "prison_id,id,'full',0,2,'x','x','v1' FROM transcripts")
        before = query(scratch.owner, CATALOG)
        command.upgrade(scratch.alembic(), "0014")
        assert query(scratch.owner, "SELECT run, summary FROM detection_jobs") == [(1, None)]
        command.downgrade(scratch.alembic(), "0008")
        assert query(scratch.owner, CATALOG) == before
        command.upgrade(scratch.alembic(), "0014")
        query(scratch.owner, "UPDATE detection_jobs SET summary='kept'")
        with pytest.raises(Exception, match="there are summaries"):
            command.downgrade(scratch.alembic(), "0008")
        assert query(scratch.owner, "SELECT version_num FROM alembic_version") == [("0014",)]
