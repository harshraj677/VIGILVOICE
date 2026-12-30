"""Transcript storage, the worker's retry limits and the reading API.

The transcriber is a scripted stand-in. No request leaves this machine.
"""

import asyncio
import io
import logging
import os
import subprocess
import sys
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from alembic import command
from conftest import DEV, LOCAL, Database, make_database, query
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.exc import DBAPIError, IntegrityError
from test_processing import FFMPEG, tone_wav
from test_verification import catalog

from vigilvoice import heartbeat
from vigilvoice.assembly import PartResult, assemble, check_words, gaps
from vigilvoice.config import Settings
from vigilvoice.db import make_engine, make_sessions
from vigilvoice.heartbeat import beating, problem
from vigilvoice.provider import REFUSAL_WAITS_S
from vigilvoice.queue import FileJobQueue
from vigilvoice.records import ApiCalls, CallRecord, WorkerCalls
from vigilvoice.storage import LocalAudioStore
from vigilvoice.transcribe import (InvalidResponse, PendingTranscriber, RateLimited,
                                   RejectedAudio, ServiceUnavailable, TransientError,
                                   Transcription, Word)
from vigilvoice.transcripts import Limits, WorkerTranscripts
from vigilvoice.upload_worker import Outcome, Worker, limits, run

ROOT = Path(__file__).parent.parent
SHORT = tone_wav([(2, True)])
TWO_PARTS = tone_wav([(3, True), (1, False), (3, True)])  # parts 0-3.5 s and 3-7 s


def word(text: str, start: int, end: int, speaker: str | None = "spk:0",
         language: str | None = "en-IN") -> Word:
    return Word(text=text, start_ms=start, end_ms=end, speaker=speaker, language=language)


HELLO = [word("ನಮಸ್ಕಾರ", 100, 500, language="kn-IN"), word("hello", 600, 900)]


class Scripted:
    """Answers each request with the next item: words, or an error to raise."""

    provider, model_name, ready = "test", "scripted", True

    def __init__(self, *answers: Any, delay: float = 0) -> None:
        self.answers, self.requests, self.delay = list(answers), 0, delay

    async def transcribe(self, wav: Path) -> Transcription:
        self.requests += 1
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        await asyncio.sleep(self.delay)
        if isinstance(answer, BaseException):
            raise answer
        return Transcription(words=answer, request_id=f"req-{self.requests}")


def settings(cfg: Settings) -> Settings:
    return cfg.model_copy(update={"ffmpeg_path": FFMPEG, "split_seconds": 4.0,
                                  "overlap_seconds": 0.5})


def add_call(cfg: Settings, audio: bytes = SHORT, prison: str = "prison-a") -> str:
    async def go() -> str:
        engine = make_engine(cfg.database_url)
        store = LocalAudioStore(cfg.audio_storage_path, stop_percent=101)
        call_id = uuid4()
        key, digest = await store.save_original(call_id, io.BytesIO(audio), len(audio))
        await ApiCalls(make_sessions(engine)).create(CallRecord(
            id=call_id, prison_id=prison, authority_ref="o", started_at=datetime.now(UTC),
            audio_key=key, audio_sha256=digest), "tester", confirm_separate=True)
        await FileJobQueue(cfg.state_path).put(str(call_id))
        await engine.dispose()
        return str(call_id)

    return asyncio.run(go())


def with_worker(cfg: Settings, transcriber: Any,
                work: Callable[[Worker], Awaitable[Any]]) -> Any:
    cfg = settings(cfg)

    async def go() -> Any:
        engine = make_engine(cfg.worker_database_url)
        sessions = make_sessions(engine)
        worker = Worker(cfg, LocalAudioStore(cfg.audio_storage_path), WorkerCalls(sessions),
                        FileJobQueue(cfg.state_path), transcriber,
                        WorkerTranscripts(sessions, limits(cfg)))
        try:
            return await work(worker)
        finally:
            await engine.dispose()

    return asyncio.run(go())


def work(cfg: Settings, transcriber: Any) -> list[Outcome]:
    result: list[Outcome] = with_worker(cfg, transcriber, lambda w: w.run_once())
    return result


def one(db: Database, sql: str) -> Any:
    [row] = query(db.owner, sql)
    return row


def call(db: Database) -> Any:
    return one(db, "SELECT status, failure_reason FROM calls")


def parts(db: Database) -> list[Any]:
    return query(db.owner, "SELECT *, cardinality(sent_at) AS sent, "
                 "extract(epoch FROM next_attempt_at - now()) AS wait "
                 "FROM transcription_parts ORDER BY part_index")


def time_passes(db: Database) -> None:
    query(db.owner, "UPDATE transcription_parts SET next_attempt_at = now() - interval '1 second'")
    query(db.owner, "UPDATE transcription_parts SET lease_until = now() - interval '1 second' "
          "WHERE status = 'sending'")
    query(db.owner, "UPDATE transcripts SET next_attempt_at = now() - interval '1 second' "
          "WHERE status IN ('pending','processing')")


def actions(db: Database) -> list[str]:
    return [r.action for r in query(db.owner, "SELECT action FROM audit_log ORDER BY seq")
            if r.action != "upload" and not r.action.startswith("upload_")]


def jobs(cfg: Settings) -> int:
    return len(list(cfg.state_path.rglob("*.job")))


# Success

def test_a_transcript_is_saved(cfg: Settings, db: Database) -> None:
    add_call(cfg)
    transcriber = Scripted(HELLO)
    assert work(cfg, transcriber) == ["done"]
    run_ = one(db, "SELECT * FROM transcripts")
    assert (run_.status, run_.is_current, run_.version) == ("completed", True, 1)
    assert run_.full_text == "ನಮಸ್ಕಾರ hello" and run_.detected_languages == ["en-IN", "kn-IN"]
    assert run_.audio_duration_ms == 2000 and run_.gaps == []
    segment = one(db, "SELECT * FROM transcript_segments")
    assert (segment.segment_index, segment.start_time_ms, segment.end_time_ms) == (0, 100, 900)
    assert segment.speaker_label == "Speaker 1" and segment.provider_speaker == "spk:0"
    assert segment.confidence is None and segment.channel == "unknown"
    assert segment.words[0] == {"text": "ನಮಸ್ಕಾರ", "startMs": 100, "endMs": 500}
    [part] = parts(db)
    assert (part.status, part.attempts, part.sent, part.response) == ("done", 1, 1, None)
    assert part.provider_request_id == "req-1"
    assert call(db).status == "analysing"  # detection has not run
    assert actions(db) == ["transcription_started", "transcription_completed"]
    assert jobs(cfg) == 0 and work(cfg, transcriber) == [] and transcriber.requests == 1


def test_two_parts_are_joined(cfg: Settings, db: Database) -> None:
    add_call(cfg, TWO_PARTS)
    first = [word("one", 500, 900), word("both", 3100, 3300)]  # part starts at 0
    second = [word("both", 100, 300, "spk:7"), word("two", 1500, 1900, "spk:7")]  # at 3 s
    assert work(cfg, Scripted(first, second)) == ["done"]
    rows = query(db.owner, "SELECT text, speaker_label, start_time_ms, part_index "
                 "FROM transcript_segments ORDER BY segment_index")
    words = " ".join(r.text for r in rows).split()
    assert words == ["one", "both", "two"]  # the overlap word once
    assert {r.speaker_label for r in rows} == {"Speaker 1"}  # the same voice in both
    assert rows[-1].start_time_ms == pytest.approx(4500, abs=200) and rows[-1].part_index == 1


def test_no_speech_is_completed_and_empty(cfg: Settings, db: Database) -> None:
    add_call(cfg)
    assert work(cfg, Scripted([])) == ["done"]
    run_ = one(db, "SELECT status, full_text FROM transcripts")
    assert tuple(run_) == ("completed", "")
    assert query(db.owner, "SELECT 1 FROM transcript_segments") == []


# Failures and their limits

def test_one_failed_part_gives_a_partial_transcript(cfg: Settings, db: Database) -> None:
    add_call(cfg, TWO_PARTS)
    assert work(cfg, Scripted(HELLO, RejectedAudio())) == ["done"]
    run_ = one(db, "SELECT status, gaps, is_current FROM transcripts")
    assert run_.status == "partial" and run_.is_current
    [gap] = run_.gaps
    assert gap["startMs"] == pytest.approx(3500, abs=200) and gap["endMs"] > 6500
    assert call(db).status == "partial" and actions(db)[-1] == "transcription_partial"


def test_a_permanent_failure_is_never_sent_again(cfg: Settings, db: Database) -> None:
    add_call(cfg)
    transcriber = Scripted(RejectedAudio())
    assert work(cfg, transcriber) == ["failed"]
    assert tuple(call(db)) == ("failed", "transcription_failed")
    assert one(db, "SELECT error_code FROM transcripts").error_code == "rejected_audio"
    # a repeat upload moves the call back to queued
    query(db.owner, "UPDATE calls SET status='queued', failure_reason=NULL, failed_at=NULL")
    asyncio.run(FileJobQueue(cfg.state_path).put(str(one(db, "SELECT id FROM calls").id)))
    assert work(cfg, transcriber) == ["skipped"]
    assert transcriber.requests == 1 and call(db).status == "failed" and jobs(cfg) == 0


def test_transient_errors_back_off_and_stop_at_five(
        cfg: Settings, db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    add_call(cfg)
    transcriber = Scripted(TransientError())
    for attempt, seconds in enumerate((30, 60, 120, 240), 1):
        assert work(cfg, transcriber) == ["waiting"]
        [part] = parts(db)
        assert (part.status, part.attempts, part.error_code) == (
            "pending", attempt, "transient")
        assert seconds * 0.9 < float(part.wait) <= seconds * 1.2
        with monkeypatch.context() as m:  # nothing is converted or sent before its time
            m.setattr(Worker, "_convert", None)
            assert work(cfg, transcriber) == ["waiting"]
        assert transcriber.requests == attempt
        time_passes(db)
    assert work(cfg, transcriber) == ["failed"]
    time_passes(db)
    assert work(cfg, transcriber) == [] and transcriber.requests == 5
    assert parts(db)[0].sent == 5 and call(db).status == "failed"


def test_a_request_that_takes_too_long_counts(cfg: Settings, db: Database) -> None:
    add_call(cfg)
    quick = cfg.model_copy(update={"transcription_timeout_s": 0.05})
    assert work(quick, Scripted(HELLO, delay=1)) == ["waiting"]
    assert (parts(db)[0].error_code, parts(db)[0].attempts) == ("timeout", 1)


@pytest.mark.parametrize("answers,outcome,requests", [
    ((InvalidResponse(), HELLO), "done", 2),
    ((InvalidResponse(), InvalidResponse(), HELLO), "failed", 2),
    (([word("late", 9000, 9100)], [word("back", 500, 100)], HELLO), "failed", 2)])
def test_an_unusable_answer_is_tried_once_more(
        cfg: Settings, db: Database, answers: tuple[Any, ...], outcome: str,
        requests: int) -> None:
    add_call(cfg)
    transcriber = Scripted(*answers)
    assert work(cfg, transcriber) == ["waiting"]
    time_passes(db)
    assert work(cfg, transcriber) == [outcome] and transcriber.requests == requests


class Enough(Exception):
    """Ends a worker that otherwise goes on for ever."""


def waits_of(cfg: Settings, transcriber: Any, passes: int) -> list[float]:
    """How long the running worker sleeps after each pass, without sleeping."""
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) == passes:
            raise Enough

    with pytest.raises(Enough):
        with_worker(cfg, transcriber, lambda w: run(w, once=False, sleep=sleep))
    return waits


@pytest.mark.parametrize("code", ["auth:401", "auth:403", "model:404"])
def test_a_refused_service_never_ends_the_worker(cfg: Settings, db: Database, code: str) -> None:
    add_call(cfg)
    add_call(cfg, TWO_PARTS)
    transcriber = Scripted(ServiceUnavailable(code))
    waits = waits_of(cfg, transcriber, 8)
    # Four requests in all, further and further apart. Then none until it is started again.
    assert waits[:3] == list(REFUSAL_WAITS_S) and transcriber.requests == 4
    assert heartbeat._faults["upload"] == f"test_{code}"  # with its provider
    assert jobs(cfg) == 2
    assert [r.status for r in query(db.owner, "SELECT status FROM calls")] == ["queued"] * 2
    assert {p.attempts for p in parts(db)} == {0}  # the call is not to blame


def test_a_worker_goes_on_once_the_service_answers_again(cfg: Settings, db: Database) -> None:
    add_call(cfg)
    transcriber = Scripted(ServiceUnavailable("auth:401"), HELLO)
    waits_of(cfg, transcriber, 2)
    assert transcriber.requests == 2 and jobs(cfg) == 0
    assert "upload" not in heartbeat._faults


def test_a_single_pass_still_reports_a_refused_service(cfg: Settings, db: Database) -> None:
    add_call(cfg)
    refused = Scripted(ServiceUnavailable("auth:401"))
    assert with_worker(cfg, refused, lambda w: run(w, once=True)) == 1


def test_a_rate_limit_pauses_every_call(cfg: Settings, db: Database) -> None:
    add_call(cfg)
    add_call(cfg, TWO_PARTS)
    transcriber = Scripted(RateLimited(90))

    async def go(worker: Worker) -> tuple[list[Outcome], float]:
        return await worker.run_once(), worker.pause_s

    outcomes, pause = with_worker(cfg, transcriber, go)
    assert (outcomes, pause, transcriber.requests) == (["waiting"], 90, 1)
    assert 80 < float(parts(db)[0].wait) <= 90
    # Not billed: neither the attempt nor the minutes of audio are spent.
    assert (parts(db)[0].attempts, parts(db)[0].sent) == (0, 0)


def test_rate_limits_in_a_row_wait_longer_and_never_spend_a_call(
        cfg: Settings, db: Database) -> None:
    add_call(cfg)
    transcriber = Scripted(*[RateLimited(60)] * 8, HELLO)

    async def go(worker: Worker) -> list[float]:
        waits = []
        for _ in range(8):
            await worker.run_once()
            waits.append(worker.pause_s)
            await asyncio.to_thread(time_passes, db)
        assert await worker.run_once() == ["done"]
        return waits

    assert with_worker(cfg, transcriber, go) == [60, 120, 240, 480, 960, 1920, 3600, 3600]


def test_without_a_transcriber_the_worker_waits(cfg: Settings, db: Database) -> None:
    add_call(cfg)
    add_call(cfg, TWO_PARTS)
    waits_of(cfg, PendingTranscriber(), 2)
    assert heartbeat._faults["upload"] == "no_transcriber"
    assert query(db.owner, "SELECT 1 FROM transcripts") == [] and jobs(cfg) == 2
    assert [r.status for r in query(db.owner, "SELECT status FROM calls")] == ["queued"] * 2


def test_the_status_says_why_a_recording_waits(client: TestClient, cfg: Settings,
                                               db: Database) -> None:
    call_id = add_call(cfg)
    client.app.state.settings = cfg.model_copy(  # type: ignore[attr-defined]
        update={"gemini_file_enabled": True, "gemini_api_key": SecretStr("not-a-key")})

    def reason() -> Any:
        return client.get(url(call_id, "/status"), headers=DEV).json()["waitingReason"]

    async def while_a_worker_beats(cause: str | None = None) -> Any:
        async with beating(cfg.state_path, "upload", 1):
            if cause:
                heartbeat.fault("upload", cause)
                await asyncio.sleep(1.2)  # until the next beat
            return await asyncio.to_thread(reason)

    assert reason() == "worker_not_running"

    async def without_ffmpeg(worker: Worker) -> int:
        worker.cfg = worker.cfg.model_copy(update={"ffmpeg_path": "no-such-ffmpeg"})
        return await run(worker, once=True)

    assert with_worker(cfg, Scripted(HELLO), without_ffmpeg) == 1
    assert reason() == "ffmpeg_missing"
    waits_of(cfg, Scripted(ServiceUnavailable()), 1)  # it goes on, and says what is wrong
    assert reason() == "service_refused"
    assert asyncio.run(while_a_worker_beats("test_auth:401")) == "service_refused"
    assert asyncio.run(while_a_worker_beats()) is None  # started again: it has its turn
    assert with_worker(cfg, Scripted(HELLO), lambda w: run(w, once=True)) == 0
    assert reason() is None and call(db).status == "analysing"
    assert problem(cfg.state_path, "upload") is None


def test_the_status_says_why_a_recording_failed(client: TestClient, cfg: Settings) -> None:
    damaged = add_call(cfg, b"RIFF\x24\x00\x00\x00WAVE" + b"garbage" * 20)
    assert work(cfg, Scripted(HELLO)) == ["failed"]
    status = client.get(url(damaged, "/status"), headers=DEV).json()
    assert (status["callStatus"], status["failureReason"], status["waitingReason"]) == (
        "failed", "unreadable_audio", None)


def test_unexpected_errors_are_counted_and_end(
        cfg: Settings, db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    add_call(cfg)

    async def broken(*args: Any) -> None:
        raise RuntimeError("unexpected")

    monkeypatch.setattr(WorkerTranscripts, "add_parts", broken)
    transcriber = Scripted(HELLO)
    for attempt in range(1, 5):
        assert work(cfg, transcriber) == ["waiting"]
        assert work(cfg, transcriber) == ["waiting"]  # backing off: not counted again
        assert one(db, "SELECT failures FROM transcripts").failures == attempt
        time_passes(db)
    assert work(cfg, transcriber) == ["failed"] and transcriber.requests == 0
    assert one(db, "SELECT error_code FROM transcripts").error_code == "processing_error"
    assert call(db).status == "failed" and jobs(cfg) == 0


# The daily limit, leases and concurrency

def test_nothing_is_sent_over_the_daily_limit(cfg: Settings, db: Database) -> None:
    add_call(cfg, TWO_PARTS)
    none = cfg.model_copy(update={"daily_audio_minutes": 0})
    transcriber = Scripted(HELLO)
    assert work(none, transcriber) == ["waiting"] and transcriber.requests == 0
    some = cfg.model_copy(update={"daily_audio_minutes": 0.07})  # 4.2 s: the first part only
    assert work(some, transcriber) == ["waiting"] and transcriber.requests == 1
    assert work(some, transcriber) == ["waiting"] and transcriber.requests == 1
    query(db.owner, "UPDATE transcription_parts SET sent_at = "
          "ARRAY[now() - interval '25 hours'] WHERE cardinality(sent_at) > 0")
    assert work(some, transcriber) == ["done"] and transcriber.requests == 2


def test_an_old_holder_cannot_overwrite_and_a_spent_lease_fails(
        cfg: Settings, db: Database) -> None:
    add_call(cfg)
    [row] = query(db.owner, "SELECT id, prison_id FROM calls")

    async def go(worker: Worker) -> None:
        repo = worker.transcripts
        run_ = await repo.open_or_latest(row.id, row.prison_id, "test", "m")
        await repo.add_parts(run_.id, 2000, [(0, 2000)])
        first = await repo.claim(run_, 0)
        assert first and await repo.claim(run_, 0) is None  # held by the first
        await asyncio.to_thread(time_passes, db)
        second = await repo.claim(run_, 0)
        assert second and second.attempt == 2
        await repo.succeeded(run_.id, 0, first.attempt, Transcription(words=HELLO),
                             "late", "m")
        assert (await asyncio.to_thread(parts, db))[0].status == "sending"  # the old answer is ignored
        [named] = await asyncio.to_thread(query, db.owner, "SELECT provider FROM transcripts")
        assert named.provider == "test"  # nor does it say who transcribed the call
        await asyncio.to_thread(query, db.owner, "UPDATE transcription_parts SET attempts = 5")
        await asyncio.to_thread(time_passes, db)
        assert await repo.claim(run_, 0) is None
        await repo.fail_exhausted(run_.id)
        [part] = await asyncio.to_thread(parts, db)
        assert (part.status, part.error_code) == ("failed", "attempts_spent")
        assert await repo.finish(run_.id, row.id) == "failed"

    with_worker(cfg, Scripted(HELLO), go)


def test_two_workers_send_each_part_once(cfg: Settings, db: Database) -> None:
    add_call(cfg, TWO_PARTS)
    transcriber = Scripted(HELLO, delay=0.3)

    async def both(worker: Worker) -> None:
        await asyncio.gather(worker.run_once(), worker.run_once(), worker.run_once())
        await worker.run_once()

    with_worker(cfg, transcriber, both)
    assert transcriber.requests == 2 and [p.attempts for p in parts(db)] == [1, 1]
    assert one(db, "SELECT count(*) AS n FROM transcripts").n == 1
    assert one(db, "SELECT status FROM transcripts").status == "completed"
    indexes = [r.segment_index for r in query(
        db.owner, "SELECT segment_index FROM transcript_segments ORDER BY 1")]
    assert indexes == list(range(len(indexes)))


# A process killed at each step

CHILD = """
import asyncio, os, sys
sys.path[:0] = ["tests", "."]
from pathlib import Path
from test_transcripts import HELLO, Scripted, with_worker
from vigilvoice import audit, transcripts
from vigilvoice.config import Settings

point = sys.argv[1]
async def die(*args, **kwargs):
    os._exit(7)
transcriber = Scripted(HELLO)
if point == "before_answer":
    transcriber.transcribe = die
if point == "answer_not_saved":
    transcripts.WorkerTranscripts.succeeded = die
if point == "saved_not_assembled":
    transcripts.WorkerTranscripts.finish = die
if point == "during_assembly":
    real = audit.append
    async def append(session, actor, action, *rest):
        if action == "transcription_completed":
            os._exit(7)
        await real(session, actor, action, *rest)
    audit.append = append
cfg = Settings(_env_file=None, audio_storage_path=Path(sys.argv[2]),
               state_path=Path(sys.argv[3]), worker_database_url=sys.argv[4],
               disk_stop_percent=101)
with_worker(cfg, transcriber, lambda w: w.run_once())
"""


@pytest.mark.parametrize("point,sent", [
    ("before_answer", 2), ("answer_not_saved", 2), ("saved_not_assembled", 1),
    ("during_assembly", 1)])
def test_a_killed_worker_leaves_no_duplicates(
        cfg: Settings, db: Database, point: str, sent: int) -> None:
    add_call(cfg)
    child = subprocess.run(
        [sys.executable, "-c", CHILD, point, str(cfg.audio_storage_path), str(cfg.state_path),
         cfg.worker_database_url], cwd=ROOT, env=os.environ, capture_output=True, timeout=90)
    assert child.returncode == 7, child.stderr.decode()[-2000:]
    assert query(db.owner, "SELECT 1 FROM transcript_segments") == []
    time_passes(db)
    transcriber = Scripted(HELLO)
    assert work(cfg, transcriber) == ["done"]
    assert parts(db)[0].sent == sent  # requests that may have been billed
    assert one(db, "SELECT count(*) AS n FROM transcript_segments").n == 1
    assert call(db).status == "analysing"


# Database rules

def finished(cfg: Settings) -> str:
    call_id = add_call(cfg)
    assert work(cfg, Scripted(HELLO)) == ["done"]
    return call_id


@pytest.mark.parametrize("role,sql,error", [
    ("worker", "UPDATE transcripts SET full_text='x'", "permission denied|cannot be changed"),
    ("worker", "UPDATE transcripts SET error_code='x'", "cannot be changed"),
    ("owner", "UPDATE transcripts SET full_text='x'", "cannot be changed"),
    ("worker", "UPDATE transcript_segments SET text='x'", "permission denied"),
    ("worker", "DELETE FROM transcript_segments", "permission denied"),
    ("worker", "DELETE FROM transcripts", "permission denied"),
    ("worker", "DELETE FROM transcription_parts", "permission denied"),
    ("worker", "INSERT INTO transcript_segments(transcript_id,prison_id,segment_index,"
     "start_time_ms,end_time_ms,text,part_index,words) SELECT id,prison_id,9,0,1,'x',0,'[]' "
     "FROM transcripts", "only while processing"),
    ("api", "UPDATE transcripts SET is_current=false", "permission denied"),
    ("api", "DELETE FROM transcript_segments", "permission denied"),
    ("api", "SELECT * FROM transcription_parts", "permission denied")])
def test_finished_transcripts_and_permissions(
        cfg: Settings, db: Database, role: str, sql: str, error: str) -> None:
    finished(cfg)
    with pytest.raises(DBAPIError, match=error):
        query(getattr(db, role), sql)


def test_the_api_role_sees_only_its_prison(cfg: Settings, db: Database) -> None:
    finished(cfg)
    add_call(cfg, prison="prison-b")
    work(cfg, Scripted(HELLO))

    def seen(prison: str, table: str) -> int:
        async def go() -> int:
            from sqlalchemy import text

            from vigilvoice.db import transaction
            engine = make_engine(db.api)
            async with transaction(make_sessions(engine), prison) as s:
                n = (await s.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one()
            await engine.dispose()
            return int(n)

        return asyncio.run(go())

    for table in ("transcripts", "transcript_segments"):
        assert [seen(p, table) for p in ("prison-a", "prison-b", "prison-z", "")] == [1, 1, 0, 0]


def test_references_must_agree(db: Database) -> None:
    add = ("INSERT INTO calls(id,source,prison_id,monitored,authority_ref,started_at,status) "
           "VALUES (:i,'live','a',:m,'o',now(),'queued')")
    watched, private = uuid4(), uuid4()
    query(db.owner, add, i=watched, m=True)
    query(db.owner, add, i=private, m=False)
    run_ = ("INSERT INTO transcripts(call_id,prison_id,version,provider,model_name) "
            "VALUES (:c,:p,:v,'g','m')")
    with pytest.raises(IntegrityError):
        query(db.owner, run_, c=watched, p="b", v=1)
    with pytest.raises(DBAPIError, match="not monitored"):
        query(db.owner, run_, c=private, p="a", v=1)
    query(db.owner, run_, c=watched, p="a", v=1)
    with pytest.raises(IntegrityError):  # one run at a time
        query(db.owner, run_, c=watched, p="a", v=2)


# Migration 0003

def test_0003_keeps_existing_rows_and_downgrade_restores_0002() -> None:
    for db in make_database():
        command.upgrade(db.alembic(), "0002")
        query(db.owner, "INSERT INTO calls(source,prison_id,monitored,authority_ref,started_at,"
              "status) VALUES ('upload','a',true,'o',now(),'queued')")
        query(db.owner, "INSERT INTO audit_log(actor,action,object,prev_hash,hash) "
              "VALUES ('a','b','c','','h')")
        rows = [query(db.owner, "SELECT * FROM calls"), query(db.owner, "SELECT * FROM audit_log")]
        before = catalog(db)
        command.upgrade(db.alembic(), "0003")
        after = catalog(db)
        assert all(set(old) <= set(new) for old, new in zip(before, after))  # only adds
        command.downgrade(db.alembic(), "0002")
        assert catalog(db) == before
        assert [query(db.owner, "SELECT * FROM calls"),
                query(db.owner, "SELECT * FROM audit_log")] == rows
        command.upgrade(db.alembic(), "0003")
        assert catalog(db) == after


def test_0003_downgrade_refuses_to_destroy_transcripts() -> None:
    for db in make_database():
        command.upgrade(db.alembic(), "0003")
        query(db.owner, "INSERT INTO calls(source,prison_id,monitored,authority_ref,started_at,"
              "status) VALUES ('upload','a',true,'o',now(),'queued')")
        query(db.owner, "INSERT INTO transcripts(call_id,prison_id,version,provider,model_name) "
              "SELECT id,'a',1,'g','m' FROM calls")
        with pytest.raises(RuntimeError, match="Nothing was changed"):
            command.downgrade(db.alembic(), "0002")
        assert query(db.owner, "SELECT version_num FROM alembic_version")[0][0] == "0003"
        assert len(query(db.owner, "SELECT 1 FROM transcripts")) == 1


# Reading API

def url(call_id: str, end: str = "") -> str:
    return f"/v1/recordings/{call_id}/transcript{end}"


def many_words() -> list[Word]:
    """Ten segments: the speaker changes every word."""
    return [word(f"w{i}", i * 150, i * 150 + 100, f"spk:{i % 2}") for i in range(10)]


def test_reading_before_and_after(client: TestClient, cfg: Settings, db: Database) -> None:
    call_id = add_call(cfg)
    status = client.get(url(call_id, "/status"), headers=DEV).json()
    assert status == {"callId": call_id, "callStatus": "queued", "currentVersion": None,
                      "failureReason": None, "waitingReason": "transcription_off",
                      "transcription": None}
    early = client.get(url(call_id), headers=DEV)
    assert early.status_code == 404 and early.json()["code"] == "no_transcript"
    assert work(cfg, Scripted(HELLO)) == ["done"]
    body = client.get(url(call_id), headers=DEV)
    assert body.status_code == 200 and body.headers["cache-control"] == "no-store"
    data = body.json()
    assert data["status"] == "completed" and data["machineTranscript"] is True
    assert data["text"] == "ನಮಸ್ಕಾರ hello" and data["segmentCount"] == 1 and data["gaps"] == []
    assert data["modelName"] == "scripted" and data["durationMs"] == 2000
    status = client.get(url(call_id, "/status"), headers=DEV).json()
    assert status["callStatus"] == "analysing" and status["currentVersion"] == 1
    assert status["transcription"] == {"status": "completed", "version": 1, "errorCode": None,
                                       "waitingToRetry": False}
    [segment] = client.get(url(call_id, "/segments"), headers=DEV).json()["segments"]
    assert isinstance(segment["id"], str) and segment["speaker"] == "Speaker 1"
    assert (segment["startMs"], segment["endMs"], segment["language"]) == (100, 900, "kn-IN")
    opened = query(db.owner, "SELECT actor, object FROM audit_log WHERE action='transcript_open'")
    officer = one(db, "SELECT id FROM officers WHERE staff_no='MON-A'")
    assert [tuple(r) for r in opened] == [(str(officer.id), f"call:{call_id}")] * 2


def test_pages_stay_on_one_version(client: TestClient, cfg: Settings, db: Database) -> None:
    call_id = add_call(cfg)
    work(cfg, Scripted(many_words()))
    path = url(call_id, "/segments")
    first = client.get(path, headers=DEV, params={"limit": 4}).json()
    assert [s["index"] for s in first["segments"]] == [0, 1, 2, 3]
    # a second run replaces the current version
    query(db.owner, "INSERT INTO transcripts(call_id,prison_id,version,provider,model_name) "
          "SELECT id,prison_id,2,'test','scripted' FROM calls")
    query(db.owner, "UPDATE calls SET status='queued'")
    asyncio.run(FileJobQueue(cfg.state_path).put(call_id))
    assert work(cfg, Scripted(HELLO)) == ["done"]
    assert "transcript_replaced" in actions(db)
    seen, cursor = [], first["nextCursor"]
    while cursor:
        page = client.get(path, headers=DEV, params={"limit": 4, "cursor": cursor}).json()
        assert page["version"] == 1
        seen += [s["index"] for s in page["segments"]]
        cursor = page["nextCursor"]
    assert seen == [4, 5, 6, 7, 8, 9]
    assert client.get(url(call_id), headers=DEV).json()["version"] == 2
    old = client.get(url(call_id), headers=DEV, params={"version": 1}).json()
    assert old["version"] == 1 and old["segmentCount"] == 10
    assert client.get(url(call_id), headers=DEV, params={"version": 9}).status_code == 404


@pytest.mark.parametrize("params,expected", [
    ({"fromMs": 320, "toMs": 620}, [2, 3, 4]), ({"fromMs": 1380}, [9]),
    ({"toMs": 0}, [0]), ({"fromMs": 5000}, [])])
def test_time_ranges_return_overlapping_segments(
        client: TestClient, cfg: Settings, db: Database, params: dict[str, int],
        expected: list[int]) -> None:
    call_id = add_call(cfg)
    work(cfg, Scripted(many_words()))
    body = client.get(url(call_id, "/segments"), headers=DEV, params=params).json()
    assert [s["index"] for s in body["segments"]] == expected


@pytest.mark.parametrize("params", [
    {"limit": 0}, {"limit": 501}, {"cursor": "x"}, {"cursor": f"{uuid4()}:-1"},
    {"cursor": f"{uuid4()}:1", "version": 1}, {"fromMs": 5, "toMs": 1}, {"fromMs": -1},
    {"version": 0}, {"version": 2**40}])
def test_bad_queries(client: TestClient, cfg: Settings, params: dict[str, Any]) -> None:
    call_id = finished(cfg)
    response = client.get(url(call_id, "/segments"), headers=DEV, params=params)
    assert response.status_code == 422


def test_other_prisons_and_roles_get_nothing(
        client: TestClient, cfg: Settings, db: Database) -> None:
    call_id = finished(cfg)
    cursor = f"{one(db, 'SELECT id FROM transcripts').id}:0"
    other = add_call(cfg)
    for end in ("", "/segments", "/status"):
        theirs = client.get(url(call_id, end), headers={"x-dev-officer": "MON-B"})
        unknown = client.get(url(str(uuid4()), end), headers=DEV)
        assert theirs.status_code == unknown.status_code == 404
        assert theirs.json() == unknown.json() == {"detail": "Not found"}
        for staff, status in (("AUD-A", 403), ("ADM-A", 403), ("OFF-A", 401), ("", 401)):
            headers = {"x-dev-officer": staff}
            assert client.get(url(call_id, end), headers=headers).status_code == status
        assert client.get(url(call_id, end), headers={"x-dev-officer": "SUP-A"}).status_code == 200
    borrowed = client.get(url(other, "/segments"), headers=DEV, params={"cursor": cursor})
    assert borrowed.status_code == 404  # another call's transcript cannot be named


def test_nothing_is_shown_unless_the_reading_is_audited(
        client: TestClient, cfg: Settings, db: Database, monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="vigilvoice")
    call_id = finished(cfg)

    async def broken(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr("vigilvoice.audit.append", broken)
    for end in ("", "/segments"):
        response = client.get(url(call_id, end), headers=DEV)
        assert response.status_code == 503 and "ನಮಸ್ಕಾರ" not in response.text
    assert "ನಮಸ್ಕಾರ" not in caplog.text and "hello" not in caplog.text


# Assembly

def test_assembly_splits_on_pauses_length_and_speakers() -> None:
    words = [word("a", 0, 100), word("b", 1500, 1600), word("c", 1700, 1800, "spk:1")]
    words += [word("d", 2000 + i * 900, 2800 + i * 900, "spk:1") for i in range(20)]
    segments = assemble([PartResult(0, 0, 30_000, words)])
    assert [s.text for s in segments][:2] == ["a", "b"] and segments[2].text.startswith("c d")
    assert all(s.end_ms - s.start_ms <= 15_000 for s in segments) and len(segments) == 4


def test_two_speakers_never_become_one_and_gaps_are_merged() -> None:
    before = PartResult(0, 0, 5000, [word("x", 4600, 4800, "spk:0")])
    after = PartResult(1, 4500, 9000, [word("x", 100, 300, "a"), word("x", 120, 320, "b")])
    labels = [s.speaker_label for s in assemble([before, after])]
    assert None not in labels
    lost = [PartResult(0, 0, 5000, None), PartResult(1, 4500, 9000, None),
            PartResult(2, 8500, 12000, [])]
    assert gaps(lost) == [{"startMs": 0, "endMs": 8500}]
    with pytest.raises(InvalidResponse):
        check_words([word("a\x00", 0, 1)], 100)


def test_default_limits() -> None:
    assert limits(Settings(_env_file=None)) == Limits(5, 30, 900, 7_200_000)  # type: ignore[call-arg]
