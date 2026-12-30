"""Module 3 end to end on a real PostgreSQL: scheduling, the worker, storage, the API.

The classifier here is FAKE. It answers from a script, so these tests check the
plumbing, the checks and the security rules, not whether a model judges
correctly. That is measured against the real model in test_detection_real.py.
All transcripts are invented.
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Sequence
from typing import Any
from uuid import UUID, uuid4

import pytest
from alembic import command
from fastapi.testclient import TestClient

from conftest import DEV, Database, make_database, query
from test_live import CATALOG
from vigilvoice import heartbeat
from vigilvoice.config import Settings
from vigilvoice.db import WORKER_ROLE, make_app_engine, make_sessions
from vigilvoice.detection import NO_ALTERNATIVE, ProviderFailure, Reply, Window
from vigilvoice.detection_store import WorkerDetections, full_windows
from vigilvoice.detection_worker import DetectionWorker
from vigilvoice.reanalyse import reanalyse

SUP = {"x-dev-officer": "SUP-A"}
OTHER_PRISON = {"x-dev-officer": "MON-B"}
KN_COERCION = "ಅವನಿಗೆ ಹೇಳು, statement ಕೊಟ್ರೆ ಸರಿ ಇರಲ್ಲ."


class Scripted:
    """FAKE model. `answer` maps a window to the reply text, or raises."""

    provider, model_name, prompt_version = "fake", "fake-detector", "test"

    def __init__(self, answer: Callable[[Window], str] | None = None) -> None:
        self.answer = answer or (lambda w: '{"findings": []}')
        self.windows: list[Window] = []
        self.queue: list[str | Exception] = []

    async def classify(self, window: Window) -> Reply:
        self.windows.append(window)
        if self.queue:
            step = self.queue.pop(0)
            if isinstance(step, Exception):
                raise step
            return Reply(step, request_id=f"fake-{len(self.windows)}")
        return Reply(self.answer(window), request_id=f"fake-{len(self.windows)}",
                     input_tokens=100, output_tokens=10)


def quoting(phrase: str, category: str, specificity: str = "some", immediacy: str = "none",
            certainty: str = "medium") -> Callable[[Window], str]:
    """A finding for every line that contains `phrase`, quoting it."""
    def answer(window: Window) -> str:
        found = [{"category": category, "specificity": specificity, "immediacy": immediacy,
                  "certainty": certainty, "explanation": f"Mentions {category}.",
                  "evidence": [{"segment_id": f"s{x.segment_id}", "quote": phrase}]}
                 for x in window.lines if phrase.lower() in x.text.lower()]
        return json.dumps({"findings": found}, ensure_ascii=False)
    return answer


def call_with(db: Database, lines: Sequence[tuple[str, str, str | None]], prison: str = "prison-a",
              source: str = "upload", status: str = "completed",
              gaps: list[dict[str, Any]] | None = None) -> tuple[str, str]:
    """An invented, monitored call with a transcript. Returns (call id, transcript id)."""
    call_id, run_id = str(uuid4()), str(uuid4())
    finished = status in ("completed", "partial")
    query(db.owner, "INSERT INTO calls(id,source,prison_id,authority_ref,monitored,started_at,"
          "status) VALUES (:c,:s,:p,'ORDER-1',true,now(),:st)", c=call_id, s=source, p=prison,
          st="analysing" if status == "completed" else ("partial" if finished else "live"))
    query(db.owner, "INSERT INTO transcripts(id,call_id,prison_id,version,status,provider,"
          "model_name,processing_started_at) VALUES (:r,:c,:p,1,'processing','fake','fake',"
          "now())", r=run_id, c=call_id, p=prison)
    for i, (channel, text, lang) in enumerate(lines):
        add_line(db, run_id, prison, i, channel, text, lang)
    if finished:  # lines are added only while a transcript is processing
        query(db.owner, "UPDATE transcripts SET status=:st, is_current=true, full_text=:txt, "
              "gaps=CAST(:g AS jsonb), completed_at=now() WHERE id=:r", r=run_id, st=status,
              txt="\n".join(t for _, t, _ in lines), g=json.dumps(gaps or []))
    return call_id, run_id


def add_line(db: Database, run_id: str, prison: str, i: int, channel: str, text: str,
             lang: str | None) -> None:
    query(db.owner, "INSERT INTO transcript_segments(transcript_id,prison_id,segment_index,"
          "start_time_ms,end_time_ms,text,lang,channel,part_index,words) VALUES "
          "(:r,:p,:i,:a,:b,:t,:l,:ch,0,'[]')", r=run_id, p=prison, i=i, a=i * 4000,
          b=i * 4000 + 3500, t=text, l=lang, ch=channel)


def run(cfg: Settings, classifier: Scripted, steps: int = 20, **settings: Any) -> DetectionWorker:
    """Run the worker until it has nothing to do."""
    cfg = cfg.model_copy(update={"detection_retry_s": 0.01, **settings})

    async def go() -> DetectionWorker:
        engine = make_app_engine(cfg.worker_database_url, WORKER_ROLE)
        try:
            worker = DetectionWorker(cfg, WorkerDetections(make_sessions(engine), cfg, classifier),
                                     classifier)
            for _ in range(steps):
                if not await worker.run_once():
                    await asyncio.sleep(0.02)
                    if not await worker.run_once():
                        break
            return worker
        finally:
            await engine.dispose()

    return asyncio.run(go())


def detections(db: Database) -> list[Any]:
    return query(db.owner, "SELECT category, severity, status, channels, languages, incomplete, "
                 "times_seen, call_id::text FROM detections ORDER BY created_at")


def jobs(db: Database) -> list[Any]:
    return query(db.owner, "SELECT kind, status, attempts, invalid_outputs, error_code, findings, "
                 "rejected, provider_request_id FROM detection_jobs ORDER BY id")


def actions(db: Database) -> list[str]:
    return [r[0] for r in query(db.owner, "SELECT action FROM audit_log ORDER BY seq")]


THREAT = [("outside", "Did you meet the lawyer?", "en"),
          ("inmate", "Tell Ravi I will break his legs when I get out.", "en"),
          ("outside", "Don't talk like that.", "en")]


# Analysis and storage

def test_a_finding_is_stored_with_its_evidence_for_review(cfg: Settings, db: Database) -> None:
    call_id, _ = call_with(db, THREAT)
    run(cfg, Scripted(quoting("I will break his legs", "threat", specificity="high")))
    [d] = detections(db)
    assert d[:7] == ("threat", "high", "pending_review", ["inmate"], ["en"], False, 1)
    [e] = query(db.owner, "SELECT quote, channel, start_ms, end_ms, lang FROM detection_evidence")
    assert e == ("I will break his legs", "inmate", 4000, 7500, "en")
    assert jobs(db) == [("full", "done", 1, 0, None, 1, 0, "fake-1")]
    assert query(db.owner, "SELECT status FROM calls WHERE id=:c", c=call_id) == [("complete",)]
    assert actions(db) == ["detection_created", "alert_created", "analysis_completed"]


def test_a_harmless_call_leaves_nothing_but_a_finished_job(cfg: Settings, db: Database) -> None:
    call_with(db, [("inmate", "I'll kill you if you're late again, ha ha.", "en")])
    run(cfg, Scripted())  # the model says: nothing qualifies
    assert detections(db) == [] and jobs(db)[0][:2] == ("full", "done")


def test_only_final_lines_are_sent_and_the_window_marks_gaps(cfg: Settings, db: Database) -> None:
    call_id, _ = call_with(db, THREAT, status="partial",
                           gaps=[{"startMs": 6000, "endMs": 9000, "channel": "outside"}])
    query(db.owner, "INSERT INTO live_partials(call_id,channel,prison_id,start_ms,text) "
          "SELECT :c,'inmate','prison-a',0,'interim words' WHERE false", c=call_id)
    fake = Scripted(quoting("I will break his legs", "threat", specificity="high"))
    run(cfg, fake)
    [window] = fake.windows
    assert [x.text for x in window.lines] == [t for _, t, _ in THREAT]
    assert window.complete is False and [(g.start_ms, g.end_ms) for g in window.gaps] == [
        (6000, 9000)]
    # Missing words beside the evidence: kept, flagged and held at medium.
    assert detections(db)[0][1] == "medium" and detections(db)[0][5] is True


def test_a_quote_the_transcript_does_not_contain_is_dropped(cfg: Settings, db: Database) -> None:
    call_with(db, THREAT)
    invented = json.dumps({"findings": [{
        "category": "planned_violence", "specificity": "high", "immediacy": "now",
        "certainty": "high", "explanation": "x",
        "evidence": [{"segment_id": "s1", "quote": "we attack tonight"}]}]})
    run(cfg, Scripted(lambda w: invented.replace('"s1"', f'"s{w.lines[1].segment_id}"')))
    assert detections(db) == [] and jobs(db)[0][5:7] == (0, 1)  # one rejected
    assert jobs(db)[0][1:3] == ("done", 3)  # asked again, within the usual limit


def test_a_miscopied_quote_is_asked_for_again_and_nothing_is_doubled(cfg: Settings,
                                                                    db: Database) -> None:
    call_with(db, THREAT)
    good = quoting("I will break his legs", "threat")

    def half(w: Window) -> str:  # one finding checks out, the other is miscopied
        found = json.loads(good(w))["findings"]
        bad = json.loads(json.dumps(found[0]).replace("break his legs", "brake hiss legs"))
        return json.dumps({"findings": [*found, {**bad, "category": "coercion"}]})

    answers = iter([half, good])
    fake = Scripted(lambda w: next(answers)(w))
    run(cfg, fake)
    [d] = detections(db)
    assert d[0] == "threat" and jobs(db)[0][:7] == ("full", "done", 2, 0, None, 1, 0)
    assert query(db.owner, "SELECT count(*) FROM detection_evidence") == [(1,)]
    assert actions(db).count("alert_created") == 1


def test_hindi_and_kannada_quotes_are_checked_and_kept(cfg: Settings, db: Database) -> None:
    call_with(db, [("inmate", KN_COERCION, "kn"),
                   ("outside", "उसको बोल देना, गवाही दी तो ठीक नहीं होगा।", "hi")])

    def answer(w: Window) -> str:
        kn, hi = w.lines
        return json.dumps({"findings": [{
            "category": "coercion", "specificity": "some", "immediacy": "none",
            "certainty": "medium", "explanation": "A warning about giving a statement.",
            "evidence": [{"segment_id": f"s{kn.segment_id}", "quote": "statement ಕೊಟ್ರೆ ಸರಿ ಇರಲ್ಲ"},
                         {"segment_id": f"s{hi.segment_id}", "quote": "गवाही दी तो ठीक नहीं होगा"}]}]},
            ensure_ascii=False)

    run(cfg, Scripted(answer))
    [d] = detections(db)
    assert d[0:5] == ("coercion", "medium", "pending_review", ["inmate", "outside"], ["hi", "kn"])


# Failures

def test_invalid_output_is_retried_twice_then_left_for_a_person(cfg: Settings,
                                                               db: Database) -> None:
    call_with(db, THREAT)
    fake = Scripted(lambda w: '{"findings": [{"category": "threat"}]}')
    run(cfg, fake)
    assert len(fake.windows) == 3  # one request and two retries, never more
    assert detections(db) == []
    assert jobs(db)[0][:5] == ("full", "needs_review", 3, 3, "invalid_output")
    assert "detection_job_needs_review" in actions(db)


def test_one_invalid_reply_then_a_valid_one_is_saved_once(cfg: Settings, db: Database) -> None:
    call_with(db, THREAT)
    fake = Scripted(quoting("I will break his legs", "threat"))
    fake.queue = ["not json"]
    run(cfg, fake)
    assert len(detections(db)) == 1 and jobs(db)[0][:4] == ("full", "done", 2, 1)


@pytest.mark.parametrize(("failure", "status", "requests"), [
    (ProviderFailure("transient", "transient:500"), "failed", 3),
    (ProviderFailure("refused", "refused:400"), "failed", 1),
    (ProviderFailure("blocked", "blocked:400"), "needs_review", 1),
])
def test_provider_failures_are_bounded_and_never_silent(cfg: Settings, db: Database,
                                                        failure: ProviderFailure, status: str,
                                                        requests: int) -> None:
    call_id, _ = call_with(db, THREAT)
    fake = Scripted()
    fake.queue = [failure] * 5
    run(cfg, fake)
    assert len(fake.windows) == requests
    assert jobs(db)[0][1:3] == (status, requests) and jobs(db)[0][4] == failure.code
    assert f"detection_job_{status}" in actions(db)
    # The call is not marked analysed while part of it was not.
    assert query(db.owner, "SELECT status FROM calls WHERE id=:c", c=call_id) == [("analysing",)]


@pytest.mark.parametrize("code", ["auth:401", "auth:403", "model:404"])
def test_a_refused_key_or_model_ends_in_silence_and_not_in_endless_requests(
        cfg: Settings, db: Database, code: str) -> None:
    for _ in range(3):
        call_with(db, THREAT)
    fake = Scripted()
    fake.queue = [ProviderFailure("setup", code)] * 50
    now = [0.0]

    async def go() -> DetectionWorker:
        engine = make_app_engine(cfg.worker_database_url, WORKER_ROLE)
        worker = DetectionWorker(cfg, WorkerDetections(make_sessions(engine), cfg, fake), fake,
                                 clock=lambda: now[0])
        for _ in range(100):  # a day and more, in quarters of an hour
            await worker.run_once()
            await asyncio.to_thread(query, db.owner,
                                    "UPDATE detection_jobs SET next_attempt_at=now()")
            now[0] += 900
        await engine.dispose()
        return worker

    worker = asyncio.run(go())
    assert len(fake.windows) == 4 and worker.blocked_until == float("inf")
    assert heartbeat._faults["detection"] == f"fake_{code}"  # with its provider
    assert {j[1:3] for j in jobs(db)} == {("queued", 0)}  # no call is lost or to blame
    heartbeat.fault("detection", None)


def test_requests_that_are_all_refused_pause_the_worker(cfg: Settings, db: Database) -> None:
    for _ in range(6):
        call_with(db, THREAT)
    fake = Scripted()
    fake.queue = [ProviderFailure("refused", "refused:400")] * 6
    worker = run(cfg, fake)
    assert len(fake.windows) == 3 and worker.blocked_kind == "setup"
    heartbeat.fault("detection", None)


def test_an_outage_does_not_cost_a_request_for_every_window(cfg: Settings, db: Database) -> None:
    for _ in range(6):
        call_with(db, THREAT)
    fake = Scripted()
    fake.queue = [ProviderFailure("transient", "transient:503")] * 20
    worker = run(cfg, fake, detection_retry_s=60)
    assert len(fake.windows) == 3 and worker.blocked_kind == "transient"


def test_a_rate_limit_pauses_the_worker_and_the_job_waits(cfg: Settings, db: Database) -> None:
    call_with(db, THREAT)
    fake = Scripted()
    fake.queue = [ProviderFailure("rate", "rate_limited:429")]
    worker = run(cfg, fake)
    assert len(fake.windows) == 1 and worker.blocked_kind == "rate"
    # Waiting, and the refused request does not count against the job.
    assert jobs(db)[0][1:3] == ("queued", 0)


def test_rate_limits_in_a_row_never_spend_a_job(cfg: Settings, db: Database) -> None:
    call_with(db, THREAT)
    fake = Scripted(quoting("I will break his legs", "threat"))
    fake.queue = [ProviderFailure("rate", "rate_limited:429")] * 4
    for _ in range(5):
        worker = run(cfg, fake)
        query(db.owner, "UPDATE detection_jobs SET next_attempt_at=now()")
    assert len(fake.windows) == 5 and jobs(db)[0][1:3] == ("done", 1)
    assert len(detections(db)) == 1


def test_the_daily_request_limit_stops_requests(cfg: Settings, db: Database) -> None:
    call_with(db, THREAT)
    call_with(db, THREAT)
    fake = Scripted()
    run(cfg, fake, detection_daily_requests=1)
    assert len(fake.windows) == 1
    assert sorted(j[1] for j in jobs(db)) == ["done", "queued"]


# Duplicates and merging

def test_scheduling_and_saving_twice_creates_nothing_twice(cfg: Settings, db: Database) -> None:
    call_with(db, THREAT)
    fake = Scripted(quoting("I will break his legs", "threat"))
    run(cfg, fake)
    run(cfg, fake)
    assert len(jobs(db)) == 1 and len(fake.windows) == 1 and len(detections(db)) == 1

    # A job still leased to another worker cannot be taken.
    query(db.owner, "UPDATE detection_jobs SET status='running', lease_owner='late', "
          "lease_until=now() + interval '1 minute', finished_at=NULL")

    async def again() -> None:
        engine = make_app_engine(cfg.worker_database_url, WORKER_ROLE)
        store = WorkerDetections(make_sessions(engine), cfg, fake)
        job = await store.claim("other")  # leased to someone else: nothing to claim
        assert job is None
        await engine.dispose()

    asyncio.run(again())
    assert query(db.owner, "SELECT count(*) FROM detection_evidence") == [(1,)]


def test_live_windows_merge_repeats_and_only_raise_severity(cfg: Settings, db: Database) -> None:
    call_id, run_id = call_with(db, THREAT, source="live", status="processing")
    fake = Scripted(quoting("I will break his legs", "threat", specificity="some"))
    run(cfg, fake, detection_debounce_s=0)
    add_line(db, run_id, "prison-a", 3, "inmate", "I will break his legs, I mean it, Monday.",
             "en")
    fake.answer = quoting("I will break his legs", "threat", specificity="high")
    run(cfg, fake, detection_debounce_s=0)
    fake.answer = quoting("I will break his legs", "threat", specificity="none")
    add_line(db, run_id, "prison-a", 4, "outside", "Stop it.", "en")
    run(cfg, fake, detection_debounce_s=0)
    assert [j[0] for j in jobs(db)] == ["live_window"] * 3
    [d] = detections(db)
    # Seen 5 times: once, then twice in each later window (two lines say it).
    assert d[1] == "high" and d[6] == 5  # raised once, never lowered
    assert query(db.owner, "SELECT count(*) FROM detection_evidence") == [(2,)]
    assert actions(db).count("detection_created") == 1
    # Window 2 raised the severity and added a line; window 3 added nothing.
    assert actions(db).count("detection_updated") == 2
    assert query(db.owner, "SELECT status FROM calls WHERE id=:c", c=call_id) == [("live",)]


def two_threats(window: Window) -> str:
    """Two people threatened in one minute, each with words and reasons of their own."""
    found = []
    for x in window.lines:
        for name, quote in (("Ravi", "I will break Ravi's legs"),
                            ("Suresh", "Suresh will not wake up tomorrow")):
            if quote in x.text:
                found.append({"category": "threat", "specificity": "some", "immediacy": "none",
                              "certainty": "medium", "target": name,
                              "explanation": f"A threat against {name}.",
                              "alternatives": [{"segment_id": f"s{x.segment_id}", "quote": quote,
                                                "reading": "Could be anger only."}],
                              "evidence": [{"segment_id": f"s{x.segment_id}", "quote": quote}]})
    return json.dumps({"findings": found})


@pytest.mark.parametrize("lines", [
    [("inmate", "I will break Ravi's legs.", "en"),
     ("inmate", "And Suresh will not wake up tomorrow.", "en")],
    [("inmate", "I will break Ravi's legs, and Suresh will not wake up tomorrow.", "en")]])
def test_two_threats_in_one_minute_stay_two_findings(
        cfg: Settings, db: Database, lines: list[tuple[str, str, str | None]]) -> None:
    call_with(db, lines)
    run(cfg, Scripted(two_threats))
    rows = query(db.owner, "SELECT d.target, d.explanation, array_agg(e.quote) FROM detections d "
                 "JOIN detection_evidence e ON e.detection_id=d.id GROUP BY d.id ORDER BY 1")
    assert [tuple(r) for r in rows] == [
        ("Ravi", "A threat against Ravi.", ["I will break Ravi's legs"]),
        ("Suresh", "A threat against Suresh.", ["Suresh will not wake up tomorrow"])]
    assert query(db.owner, "SELECT count(*) FROM alerts") == [(2,)]


def test_later_windows_keep_two_threats_apart(cfg: Settings, db: Database) -> None:
    _, run_id = call_with(db, [("inmate", "I will break Ravi's legs.", "en")], source="live",
                          status="processing")
    fake = Scripted(two_threats)
    run(cfg, fake, detection_debounce_s=0)
    add_line(db, run_id, "prison-a", 1, "inmate", "And Suresh will not wake up tomorrow.", "en")
    run(cfg, fake, detection_debounce_s=0)
    add_line(db, run_id, "prison-a", 2, "outside", "Stop it.", "en")
    run(cfg, fake, detection_debounce_s=0)
    assert query(db.owner, "SELECT target, times_seen FROM detections ORDER BY 1") == [
        ("Ravi", 3), ("Suresh", 2)]
    assert query(db.owner, "SELECT count(*) FROM alerts") == [(2,)]


def test_a_live_call_comes_before_a_recording(cfg: Settings, db: Database) -> None:
    call_with(db, THREAT)
    live, _ = call_with(db, THREAT, source="live", status="processing")
    fake = Scripted()
    run(cfg, fake)
    assert len(fake.windows) == 2 and fake.windows[0].call_id == live


def test_a_long_recording_does_not_hold_up_a_live_alert(cfg: Settings, db: Database) -> None:
    """The real loop of the worker. The FAKE model needs 4 s for a recording and 0.2 s for a
    live window, so with one lane
    the live alert came after 3 s here: when the recording was done."""
    call_with(db, THREAT)

    class Slow(Scripted):
        async def classify(self, window: Window) -> Reply:
            await asyncio.sleep(4 if window.full else 0.2)
            return await super().classify(window)

    async def go() -> float:
        engine = make_app_engine(cfg.worker_database_url, WORKER_ROLE)
        fake = Slow(quoting("I will break his legs", "threat"))
        worker = DetectionWorker(cfg, WorkerDetections(make_sessions(engine), cfg, fake), fake)
        stop = asyncio.Event()
        running = asyncio.create_task(worker.run(stop))
        try:
            await asyncio.sleep(1.2)  # the recording is being read by now
            live, _ = await asyncio.to_thread(call_with, db, THREAT, "prison-a", "live",
                                              "processing")
            began = asyncio.get_running_loop().time()
            while not await asyncio.to_thread(
                    query, db.owner, "SELECT 1 FROM alerts WHERE call_id=:c", c=live):
                await asyncio.sleep(0.02)
            return asyncio.get_running_loop().time() - began
        finally:
            stop.set()
            await running
            await engine.dispose()

    waited = asyncio.run(asyncio.wait_for(go(), 20))
    print(f"live alert after {waited:.2f} s")
    assert waited < 2


def test_windows_missed_in_an_outage_cost_one_request(cfg: Settings, db: Database) -> None:
    _, run_id = call_with(db, THREAT, source="live", status="processing")
    fake = Scripted()
    fake.queue = [ProviderFailure("rate", "rate_limited:429")]
    run(cfg, fake, detection_debounce_s=0)
    for i in range(3, 6):
        add_line(db, run_id, "prison-a", i, "inmate", f"Line {i}.", "en")
        fake.queue = [ProviderFailure("rate", "rate_limited:429")]
        run(cfg, fake, detection_debounce_s=0)
    query(db.owner, "UPDATE detection_jobs SET next_attempt_at=now()")
    fake.windows, fake.queue = [], []
    run(cfg, fake, detection_debounce_s=0)
    [window] = fake.windows
    assert len(window.lines) == 6  # every line was still read
    assert [j[4] for j in jobs(db)][:-1] == ["superseded"] * 3


def test_live_windows_wait_for_new_lines_and_the_pause(cfg: Settings, db: Database) -> None:
    call_with(db, THREAT, source="live", status="processing")
    fake = Scripted()
    run(cfg, fake, detection_debounce_s=3600)
    run(cfg, fake, detection_debounce_s=3600)
    assert len(fake.windows) == 1 and len(fake.windows[0].lines) == 3


def test_long_calls_are_covered_by_overlapping_windows() -> None:
    assert full_windows(0, 100) == []
    assert full_windows(100, 100) == [(0, 99)]
    assert full_windows(250, 100) == [(0, 99), (60, 159), (120, 219), (180, 249)]


# Gates

def test_a_call_that_is_not_monitored_is_never_analysed(cfg: Settings, db: Database) -> None:
    call_id, run_id = call_with(db, THREAT)
    query(db.owner, "UPDATE calls SET monitored=false WHERE id=:c", c=call_id)
    fake = Scripted()
    run(cfg, fake)
    assert fake.windows == [] and jobs(db) == []
    with pytest.raises(Exception, match="may not be analysed"):
        query(db.worker, "INSERT INTO detection_jobs(call_id,prison_id,transcript_id,kind,"
              "first_index,last_index,provider,model_name,prompt_version) VALUES "
              "(:c,'prison-a',:r,'full',0,0,'x','x','x')", c=call_id, r=run_id)


def test_a_failed_transcript_is_not_analysed(cfg: Settings, db: Database) -> None:
    call_id, run_id = call_with(db, THREAT, status="processing")
    query(db.owner, "UPDATE transcripts SET status='failed', completed_at=now(), "
          "error_code='x' WHERE id=:r", r=run_id)
    with pytest.raises(Exception, match="may not be analysed"):
        query(db.worker, "INSERT INTO detection_jobs(call_id,prison_id,transcript_id,kind,"
              "first_index,last_index,provider,model_name,prompt_version) VALUES "
              "(:c,'prison-a',:r,'full',0,0,'x','x','x')", c=call_id, r=run_id)


# API, isolation and review

@pytest.fixture
def found(cfg: Settings, db: Database) -> str:
    call_with(db, THREAT)
    run(cfg, Scripted(quoting("I will break his legs", "threat", specificity="high")))
    query(db.owner, "ALTER TABLE audit_log DISABLE TRIGGER USER")
    query(db.owner, "TRUNCATE audit_log")
    query(db.owner, "ALTER TABLE audit_log ENABLE TRIGGER USER")
    return str(query(db.owner, "SELECT id FROM detections")[0][0])


def test_findings_can_be_listed_filtered_and_read(client: TestClient, db: Database,
                                                  found: str) -> None:
    body = client.get("/v1/detections", headers=DEV).json()
    assert "Not proof" in body["notice"]
    [d] = body["detections"]
    assert (d["detectionId"], d["category"], d["severity"], d["requiresHumanReview"]) == (
        found, "threat", "high", True)
    assert d["model"] == {"provider": "fake", "name": "fake-detector", "promptVersion": "test"}
    assert client.get("/v1/detections?category=escape", headers=DEV).json()["detections"] == []
    assert client.get("/v1/detections?severity=high", headers=DEV).json()["detections"]
    assert client.get(f"/v1/detections?callId={d['callId']}", headers=DEV).json()["detections"]
    assert client.get("/v1/detections?severity=urgent", headers=DEV).status_code == 422
    one = client.get(f"/v1/detections/{found}", headers=DEV).json()
    assert one["evidence"][0]["quote"] == "I will break his legs"
    evidence = client.get(f"/v1/detections/{found}/evidence?context=1", headers=DEV).json()
    assert [(c["index"], c["quoted"]) for c in evidence["context"]] == [
        (0, False), (1, True), (2, False)]
    assert actions(db) == ["detections_list"] * 4 + ["detection_open", "detection_evidence_open"]
    status = client.get(f"/v1/calls/{d['callId']}/analysis", headers=DEV).json()
    assert (status["analysis"], status["jobCounts"]["done"], status["detections"]) == (
        "done", 1, {"pendingReview": 1, "reviewed": 0})


def test_another_prison_sees_nothing(client: TestClient, found: str) -> None:
    assert client.get("/v1/detections", headers=OTHER_PRISON).json()["detections"] == []
    assert client.get(f"/v1/detections/{found}", headers=OTHER_PRISON).status_code == 404
    assert client.get(f"/v1/detections/{found}/evidence",
                      headers=OTHER_PRISON).status_code == 404
    review = client.post(f"/v1/detections/{found}/review", headers=OTHER_PRISON,
                         json={"outcome": "no_concern", "note": "not mine"})
    assert review.status_code == 404


@pytest.mark.parametrize("headers", [{}, {"x-dev-officer": "AUD-A"},
                                     {"x-dev-officer": "ADM-A"}, {"x-dev-officer": "OFF-A"}])
def test_unauthorised_officers_are_refused(client: TestClient, found: str,
                                           headers: dict[str, str]) -> None:
    for response in (client.get("/v1/detections", headers=headers),
                     client.get(f"/v1/detections/{found}", headers=headers),
                     client.post(f"/v1/detections/{found}/review", headers=headers,
                                 json={"outcome": "concern", "note": "seen"})):
        assert response.status_code in (401, 403)


def test_a_person_reviews_a_finding_once_and_nothing_follows(client: TestClient,
                                                             db: Database, found: str) -> None:
    assert client.post(f"/v1/detections/{found}/review", headers=SUP,
                       json={"outcome": "concern", "note": "  "}).status_code == 422
    done = client.post(f"/v1/detections/{found}/review", headers=SUP,
                       json={"outcome": "no_concern", "note": "Figure of speech, checked audio."})
    assert done.status_code == 200
    body = done.json()
    assert body["status"] == "reviewed" and body["requiresHumanReview"] is False
    assert body["review"]["outcome"] == "no_concern" and body["severity"] == "high"
    again = client.post(f"/v1/detections/{found}/review", headers=DEV,
                        json={"outcome": "concern", "note": "changing it"})
    assert again.status_code == 409
    assert actions(db) == ["detection_reviewed"]
    # Only the review changed: the call and the finding's facts are as they were.
    assert query(db.owner, "SELECT status FROM calls") == [("complete",)]


def test_the_database_keeps_review_with_people(db: Database, found: str) -> None:
    # The worker can neither review nor touch a finding once reviewed.
    with pytest.raises(Exception, match="permission denied"):
        query(db.worker, "UPDATE detections SET review_outcome='concern'")
    query(db.owner, "UPDATE detections SET status='reviewed', review_outcome='concern', "
          "reviewed_by=(SELECT id FROM officers WHERE staff_no='SUP-A'), reviewed_at=now(), "
          "review_note='seen'")
    query(db.worker, "UPDATE detections SET severity='low'")
    assert query(db.owner, "SELECT severity FROM detections") == [("high",)]
    with pytest.raises(Exception, match="row-level security"):
        query(db.worker, "INSERT INTO detection_evidence(detection_id,prison_id,segment_id,"
              "job_id,quote,channel,start_ms,end_ms,timing) SELECT d.id,d.prison_id,s.id,"
              "d.job_id,'more','inmate',0,1,'provider' FROM detections d, transcript_segments s "
              "LIMIT 1")
    # The API cannot change what the model found, or review for another prison.
    with pytest.raises(Exception, match="permission denied"):
        query(db.api, "UPDATE detections SET severity='low'")
    with pytest.raises(Exception, match="permission denied"):
        query(db.api, "INSERT INTO detection_jobs(call_id,prison_id,transcript_id,kind,"
              "first_index,last_index,provider,model_name,prompt_version) "
              "SELECT call_id,prison_id,transcript_id,'full',9,9,'x','x','x' FROM detections")


def test_migration_0007_reverses_but_not_once_calls_are_analysed() -> None:
    for scratch in make_database():
        command.upgrade(scratch.alembic(), "0006")
        before = query(scratch.owner, CATALOG)
        command.upgrade(scratch.alembic(), "0007")
        command.downgrade(scratch.alembic(), "0006")
        assert query(scratch.owner, CATALOG) == before
        command.upgrade(scratch.alembic(), "0007")
        call_with(scratch, THREAT)
        query(scratch.owner, "INSERT INTO detection_jobs(call_id,prison_id,transcript_id,kind,"
              "first_index,last_index,provider,model_name,prompt_version) SELECT call_id,"
              "prison_id,id,'full',0,2,'x','x','x' FROM transcripts")
        with pytest.raises(Exception, match="have been analysed"):
            command.downgrade(scratch.alembic(), "0006")
        assert query(scratch.owner, "SELECT version_num FROM alembic_version") == [("0007",)]


# The acted recording that prompt v1 explained away, and what a finding is made of

HINDI = ("ठीक है, ठीक है आज रात आराम से सो ले तू कल तुझे मिलके दिखाऊंगा मैं कौन हूं? तुझे तब पता "
         "चलेगा कि मैं क्या हूं? देसी कट्टा लेके आऊंगा फिर बात करेंगे.")
WEAPON = "देसी कट्टा लेके आऊंगा"
SHOWN = "कल तुझे मिलके दिखाऊंगा मैं कौन हूं"


def as_in_v1(w: Window) -> str:
    """The weapon left out, and the threat itself quoted as its own excuse."""
    at = f"s{w.lines[0].segment_id}"
    return json.dumps({"findings": [{
        "evidence": [{"segment_id": at, "quote": SHOWN}], "category": "threat",
        "explanation": "Says they will show who they are.", "specificity": "some",
        "immediacy": "days", "certainty": "medium",
        "alternatives": [{"segment_id": at, "quote": SHOWN,
                          "reading": "Angry exaggeration in a theatrical argument."}]}]},
        ensure_ascii=False)


def owner(cfg: Settings, db: Database) -> Settings:
    return cfg.model_copy(update={"migration_database_url": db.owner})


def test_the_hindi_recording_reaches_an_officer_as_a_weapon_threat(
        cfg: Settings, db: Database, client: TestClient) -> None:
    call_with(db, [("unknown", HINDI, "hi")])
    run(cfg, Scripted(as_in_v1))
    [d] = client.get("/v1/detections", headers=DEV).json()["detections"]
    assert (d["category"], d["severity"], d["reviewPriority"]) == ("threat", "high", "high")
    assert {"weapon", "intimidation"} <= set(d["indicators"])
    assert d["innocentReading"] is None and d["innocentReadingSupported"] is False
    assert d["scripts"] == ["Devanagari"] and d["requiresHumanReview"] is True
    [a] = client.get("/v1/alerts", headers=DEV).json()["alerts"]
    assert a["severity"] == "high"
    # The words of the call are in the evidence, whose opening is audited, and nowhere else.
    opened = client.get(f"/v1/alerts/{a['alertId']}", headers=DEV).text
    assert "कट्टा" not in opened and "कट्टा" not in json.dumps(d, ensure_ascii=False)
    shown = client.get(f"/v1/alerts/{a['alertId']}/evidence", headers=DEV).json()
    assert WEAPON in [i["quote"] for i in shown["indicatorEvidence"]["indicators"]]
    assert all(i["quote"] in HINDI for i in shown["indicatorEvidence"]["indicators"])
    assert client.get(f"/v1/alerts/{a['alertId']}/evidence",
                      headers=OTHER_PRISON).status_code == 404


def test_a_weapon_threat_the_model_missed_still_reaches_a_person(
        cfg: Settings, db: Database, client: TestClient) -> None:
    call_with(db, [("unknown", HINDI, "hi")])
    run(cfg, Scripted())  # nothing qualifies, it says
    [d] = client.get("/v1/detections", headers=DEV).json()["detections"]
    assert (d["foundBy"], d["severity"], d["certainty"]) == ("rules", "medium", "low")
    assert "did not report" in d["explanation"]


def test_analysing_again_raises_the_old_finding_and_replaces_its_reason(
        cfg: Settings, db: Database) -> None:
    call_id, _ = call_with(db, [("unknown", HINDI, "hi")])
    run(cfg, Scripted(as_in_v1))
    # As prompt v1 left it.
    query(db.owner, "UPDATE detections SET severity='medium', details=NULL, prompt_version='v1',"
          "explanation='old', innocent_reading='Angry exaggeration.'")
    query(db.owner, "UPDATE alerts SET severity='medium'")
    assert asyncio.run(reanalyse(owner(cfg, db), UUID(call_id))) == 1
    assert asyncio.run(reanalyse(owner(cfg, db), UUID(call_id))) == 0  # already waiting
    run(cfg, Scripted(as_in_v1))
    assert query(db.owner, "SELECT severity, explanation, innocent_reading, details IS NOT NULL "
                 "FROM detections") == [
        ("high", "Says they will show who they are.", NO_ALTERNATIVE, True)]
    assert query(db.owner, "SELECT severity FROM alerts") == [("high",)]
    assert actions(db).count("reanalysis_requested") == 1
    assert asyncio.run(reanalyse(owner(cfg, db), uuid4())) == 0  # no such call


def test_analysing_again_leaves_a_reviewed_finding_as_it_was(cfg: Settings, db: Database) -> None:
    call_id, _ = call_with(db, [("unknown", HINDI, "hi")])
    run(cfg, Scripted(as_in_v1))
    query(db.owner, "UPDATE detections SET severity='medium', status='reviewed', "
          "review_outcome='concern', reviewed_at=now(), review_note='seen', "
          "reviewed_by=(SELECT id FROM officers WHERE staff_no='SUP-A')")
    before = query(db.owner, "SELECT * FROM detections")
    asyncio.run(reanalyse(owner(cfg, db), UUID(call_id)))
    run(cfg, Scripted(as_in_v1))
    assert before[0] in query(db.owner, "SELECT * FROM detections")


def test_migration_0013_reverses_but_not_once_details_are_stored(cfg: Settings) -> None:
    for scratch in make_database():
        command.upgrade(scratch.alembic(), "0008")
        before = query(scratch.owner, CATALOG)
        command.upgrade(scratch.alembic(), "0013")
        command.downgrade(scratch.alembic(), "0008")
        assert query(scratch.owner, CATALOG) == before
        command.upgrade(scratch.alembic(), "0013")
        call_with(scratch, THREAT)
        query(scratch.owner, "INSERT INTO detection_jobs(call_id,prison_id,transcript_id,kind,"
              "first_index,last_index,provider,model_name,prompt_version) SELECT call_id,"
              "prison_id,id,'full',0,2,'x','x','x' FROM transcripts")
        query(scratch.owner, "INSERT INTO detections(id,call_id,prison_id,transcript_id,job_id,"
              "last_job_id,category,severity,specificity,immediacy,certainty,explanation,"
              "innocent_reading,start_ms,end_ms,channels,languages,incomplete,provider,"
              "model_name,prompt_version,details) SELECT gen_random_uuid(),call_id,prison_id,"
              "transcript_id,id,id,'threat','high','some','none','high','x','x',0,1,"
              "'{inmate}','{en}',false,'x','x','x','{}' FROM detection_jobs")
        with pytest.raises(Exception, match="findings hold details"):
            command.downgrade(scratch.alembic(), "0008")
