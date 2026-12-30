"""Sarvam AI for recorded files and threat detection, and the choice between providers.

Sarvam is FAKE here: the HTTP answers have the shapes seen from the real service on 29
December 2026 (test_sarvam_real.py calls it). Nothing leaves this machine.
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
from alembic import command
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from conftest import DEV, Database, make_database, query
from test_detection_flow import Scripted, call_with, detections, jobs, quoting
from test_transcripts import HELLO, SHORT, add_call, parts, settings, time_passes
from vigilvoice import sarvam
from vigilvoice.check import notes
from vigilvoice.config import Settings
from vigilvoice.db import WORKER_ROLE, make_app_engine, make_engine, make_sessions
from vigilvoice.detection import (GeminiClassifier, InvalidOutput, Line, ProviderFailure, Window,
                                  check)
from vigilvoice.detection_store import WorkerDetections
from vigilvoice.detection_worker import DetectionWorker
from vigilvoice.gemini_file import GeminiFileTranscriber
from vigilvoice.gemini_live import GeminiLiveTranscriber
from vigilvoice.live_pipeline import PendingLiveTranscriber
from vigilvoice.providers import (FallbackLive, make_classifiers, make_file_transcribers,
                                  make_live, usable)
from vigilvoice.queue import FileJobQueue
from vigilvoice.reanalyse import reanalyse
from vigilvoice.records import WorkerCalls
from vigilvoice.sarvam import (SarvamClassifier, SarvamFileTranscriber, kind_of, language_of,
                               unfenced, words_of)
from vigilvoice.sarvam_live import SarvamLiveTranscriber
from vigilvoice.storage import LocalAudioStore
from vigilvoice.transcribe import (InvalidResponse, PendingTranscriber, RateLimited,
                                   RejectedAudio, ServiceUnavailable, Transcription,
                                   TransientError)
from vigilvoice.transcripts import WorkerTranscripts
from vigilvoice.upload_worker import Worker, limits

KEY = "sk_test_never_a_real_key"
SIGNATURE = "X-Amz-Signature-secret"
HI, KN = "मैं कल पिस्तौल लेकर आऊँगा", "ನಾಳೆ ಅವನನ್ನು ಬಿಡಲ್ಲ"


def sarvam_cfg(cfg: Settings, **changes: Any) -> Settings:
    return cfg.model_copy(update={"ai_provider": "SARVAM", "sarvam_api_key": SecretStr(KEY),
                                  "detection_enabled": True} | changes)


def gemini(cfg: Settings, **changes: Any) -> Settings:
    return cfg.model_copy(update={"gemini_api_key": SecretStr("not-a-key"),
                                  "gemini_live_enabled": True, "gemini_file_enabled": True,
                                  "detection_enabled": True} | changes)


def error(status: int, code: str, **headers: str) -> httpx.Response:
    return httpx.Response(status, headers=headers, json={"error": {
        "code": code, "message": f"quotes the private words {HI}", "request_id": "r"}})


def result(words: list[tuple[str, float | None, float | None]], language: str = "kn-IN",
           turns: list[tuple[float, float, str]] | None = None) -> dict[str, Any]:
    text = " ".join(w[0] for w in words)
    return {"request_id": "r", "transcript": text, "language_code": language,
            "words": [{"text": t, "start": a, "end": b} for t, a, b in words],
            "diarized_transcript": {"entries": [
                {"transcript": "", "start_time_seconds": a, "end_time_seconds": b,
                 "speaker_id": s} for a, b, s in turns or []]}}


def finding(segment: str, quote: str, category: str = "threat", **changes: Any) -> dict[str, Any]:
    return {"evidence": [{"segment_id": segment, "quote": quote}], "interpretation": "",
            "indicators": [], "category": category, "explanation": "What was said.",
            "alternatives": [], "specificity": "high", "immediacy": "days",
            "certainty": "high", "language": "other"} | changes


class FakeSarvam:
    """The Batch API with its storage, and Chat Completions."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.fail: dict[str, list[httpx.Response | Exception]] = {}  # by a part of the path
        self.answer: Any = result([("hello", 0.1, 0.4), ("again", 0.5, 0.9)], "en-IN",
                                  [(0.0, 1.0, "0")])
        self.chat: Callable[[Window], str] = lambda w: '{"findings": []}'
        self.finish = "stop"
        self.states = ["Pending", "Running", "Completed"]
        self.polls = 0

    def seen(self, part: str) -> list[httpx.Request]:
        return [r for r in self.requests if part in str(r.url)]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        for part, answers in self.fail.items():
            if part in url and answers:
                step = answers.pop(0)
                if isinstance(step, Exception):
                    raise step
                return step
        if request.url.host != "api.sarvam.ai":
            assert sarvam.KEY_HEADER not in request.headers  # storage never gets the key
            return httpx.Response(200, json=self.answer) if request.method == "GET" \
                else httpx.Response(200)
        if request.headers.get(sarvam.KEY_HEADER) != KEY:
            return error(403, "invalid_api_key_error")
        path = request.url.path
        if path.endswith("/chat/completions"):
            body = json.loads(request.content)
            said = json.loads(body["messages"][1]["content"])
            window = Window("w", tuple(Line(int(x["id"][1:]), "inmate", 0, 1, x["text"], None)
                                       for x in said["lines"]))
            return httpx.Response(200, json={
                "id": "chat-1", "usage": {"prompt_tokens": 2000, "completion_tokens": 900},
                "choices": [{"finish_reason": self.finish, "message": {
                    "content": self.chat(window), "reasoning_content": "private thoughts"}}]})
        if path.endswith("/job/v1"):
            return httpx.Response(202, json={"job_id": "job-1", "job_state": "Accepted"})
        store = f"https://storage.example/{{}}?{SIGNATURE}"
        if path.endswith("/upload-files"):
            return httpx.Response(200, json={"upload_urls": {
                "part.wav": {"file_url": store.format("in")}}})
        if path.endswith("/download-files"):
            return httpx.Response(200, json={"download_urls": {
                "0.json": {"file_url": store.format("out")}}})
        if path.endswith("/status"):
            state = self.states[min(self.polls, len(self.states) - 1)]
            self.polls += 1
            return httpx.Response(200, json={"job_state": state, "job_details": [
                {"outputs": [{"file_name": "0.json"}]}]})
        return httpx.Response(200, json={"job_state": "Pending"})  # start


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeSarvam]:
    service = FakeSarvam()
    real = httpx.AsyncClient

    def client(**options: Any) -> httpx.AsyncClient:
        return real(transport=httpx.MockTransport(service), **options)

    monkeypatch.setattr(httpx, "AsyncClient", client)
    yield service


def transcriber(cfg: Settings) -> SarvamFileTranscriber:
    return SarvamFileTranscriber(sarvam_cfg(cfg), poll_s=0)


def heard(cfg: Settings, tmp_path: Path) -> Any:
    wav = tmp_path / "part.wav"
    wav.write_bytes(b"RIFFaudio")
    return asyncio.run(transcriber(cfg).transcribe(wav))


# Settings and the choice of provider

def test_gemini_stays_the_provider_unless_another_is_chosen(cfg: Settings) -> None:
    assert (cfg.ai_provider, cfg.ai_fallback_provider) == ("GEMINI", "")
    both = gemini(cfg, sarvam_api_key=SecretStr(KEY))  # a key alone changes nothing
    assert [usable(both, t) for t in ("live", "file", "detection")] == [["GEMINI"]] * 3
    assert isinstance(make_classifiers(both)[0], GeminiClassifier)
    assert isinstance(make_file_transcribers(both)[0], GeminiFileTranscriber)
    assert isinstance(make_live(both, None), GeminiLiveTranscriber)  # type: ignore[arg-type]


def test_sarvam_works_without_a_gemini_key(cfg: Settings) -> None:
    only = sarvam_cfg(cfg)
    assert [usable(only, t) for t in ("live", "file", "detection")] == [["SARVAM"]] * 3
    assert isinstance(make_classifiers(only)[0], SarvamClassifier)
    assert isinstance(make_file_transcribers(only)[0], SarvamFileTranscriber)
    assert isinstance(make_live(only, None), SarvamLiveTranscriber)  # type: ignore[arg-type]


def test_transcription_and_detection_are_chosen_apart(cfg: Settings) -> None:
    mixed = gemini(cfg, sarvam_api_key=SecretStr(KEY), detection_provider="SARVAM")
    assert (usable(mixed, "file"), usable(mixed, "live"), usable(mixed, "detection")) == (
        ["GEMINI"], ["GEMINI"], ["SARVAM"])
    other = gemini(cfg, sarvam_api_key=SecretStr(KEY), transcription_provider="SARVAM")
    assert (usable(other, "file"), usable(other, "detection")) == (["SARVAM"], ["GEMINI"])


def test_a_provider_that_is_not_set_up_is_never_used(cfg: Settings) -> None:
    none = cfg.model_copy(update={"ai_provider": "SARVAM"})
    assert usable(none, "file") == [] and make_classifiers(none) == []
    assert isinstance(make_file_transcribers(none)[0], PendingTranscriber)
    assert isinstance(make_live(none, None), PendingLiveTranscriber)  # type: ignore[arg-type]
    # Gemini has a key, but nobody asked for it: calls do not go there by themselves.
    assert usable(gemini(none, ai_provider="SARVAM"), "file") == []
    assert usable(sarvam_cfg(cfg, detection_enabled=False), "detection") == []
    both = gemini(cfg, sarvam_api_key=SecretStr(KEY), ai_fallback_provider="SARVAM")
    assert usable(both, "file") == ["GEMINI", "SARVAM"]
    assert isinstance(make_live(both, None), FallbackLive)  # type: ignore[arg-type]


def test_the_settings_accept_any_case_and_refuse_other_names() -> None:
    def made(**values: Any) -> Settings:
        return Settings(_env_file=None, database_url="x", **values)  # type: ignore[call-arg]

    assert made(ai_provider=" sarvam ", detection_provider="Gemini").ai_provider == "SARVAM"
    assert (made().sarvam_stt_model, made().sarvam_llm_model) == ("saaras:v4", "sarvam-105b")
    with pytest.raises(ValidationError):
        made(ai_provider="OTHER")


def test_the_key_is_never_shown(cfg: Settings, client: TestClient) -> None:
    only = sarvam_cfg(cfg)
    assert KEY not in repr(only) and KEY not in str(only.model_dump())
    said = notes(only)
    assert KEY not in " ".join(said)
    assert "Threat detection: SARVAM (sarvam-105b)." in said
    empty = notes(cfg.model_copy(update={"ai_provider": "SARVAM", "detection_enabled": True}))
    assert "Threat detection: SARVAM is not set up. SARVAM_API_KEY is empty." in empty
    client.app.state.settings = only  # type: ignore[attr-defined]
    for path in ("/v1/dashboard/settings", "/v1/dashboard/system-health"):
        assert KEY not in client.get(path, headers={"x-dev-officer": "ADM-A"}).text


# Errors

@pytest.mark.parametrize("status,code,kind", [
    (403, "invalid_api_key_error", "auth"), (401, "invalid_subscription_key", "auth"),
    (402, "insufficient_quota_error", "auth"), (429, "seat_budget_exhausted_error", "auth"),
    (429, "rate_limit_exceeded_error", "rate"), (400, "invalid_request_error", "refused"),
    (422, "unprocessable_entity_error", "refused"), (500, "internal_server_error", "transient"),
    (503, "", "transient"), (None, "", "transient")])
def test_errors_are_told_apart(status: int | None, code: str, kind: str) -> None:
    assert kind_of(status, code)[0] == kind


# Recorded files

def test_a_recording_goes_through_the_batch_api(cfg: Settings, tmp_path: Path,
                                                fake: FakeSarvam) -> None:
    fake.answer = result([("ನಾಳೆ", 0.0, 0.4), ("statement", 0.5, 1.0), ("कल", 5.0, 5.5)],
                         turns=[(0.0, 1.2, "0"), (4.8, 6.0, "1")])
    got = heard(cfg, tmp_path)
    assert [(w.text, w.start_ms, w.end_ms, w.speaker, w.language) for w in got.words] == [
        ("ನಾಳೆ", 0, 400, "0", "kn-IN"), ("statement", 500, 1000, "0", "en-IN"),
        ("कल", 5000, 5500, "1", "hi-IN")]
    assert got.request_id == "job-1"
    asked = json.loads(fake.requests[0].content)["job_parameters"]
    assert asked == {"model": "saaras:v4", "mode": "verbatim", "language_code": "unknown",
                     "timestamp_granularity": "word", "with_diarization": True}
    [put] = [r for r in fake.requests if r.method == "PUT"]
    assert put.content == b"RIFFaudio"
    assert len(fake.seen("/job/v1/job-1/start")) == 1 and fake.polls == 3


@pytest.mark.parametrize("text,whole,language", [
    ("नमस्ते", "kn-IN", "hi-IN"), ("आहे", "mr-IN", "mr-IN"), ("ಹೌದು", "hi-IN", "kn-IN"),
    ("jail", "kn-IN", "en-IN"), ("10:00", "hi-IN", "hi-IN"), ("வணக்கம்", "ta-IN", "ta-IN")])
def test_each_word_has_its_own_language(text: str, whole: str, language: str) -> None:
    assert language_of(text, whole) == language


def test_a_word_without_a_time_is_placed_not_dropped() -> None:
    words = words_of(result([("a", 0.0, 0.5), ("b", None, None), ("c", 0.9, 1.2)]))
    assert [(w.text, w.start_ms, w.end_ms) for w in words] == [
        ("a", 0, 500), ("b", 500, 900), ("c", 900, 1200)]


def test_silence_is_no_words_and_no_error() -> None:
    assert words_of({"transcript": "", "words": None, "diarized_transcript": None}) == []


@pytest.mark.parametrize("answer", [
    [], {}, {"transcript": 5}, {"transcript": "words but no times", "words": []},
    {"transcript": "a", "words": [{"text": "a", "start": 2, "end": 1}]},
    {"transcript": "a", "words": [{"text": "a", "start": "soon", "end": 1}]},
    {"transcript": "a", "words": ["a"]}, {"transcript": "a", "words": 7},
    {"transcript": "a", "words": [{"text": "a", "start": 0, "end": 1}],
     "diarized_transcript": {"entries": ["x"]}}])
def test_an_answer_that_is_not_understood_is_refused(cfg: Settings, tmp_path: Path,
                                                     fake: FakeSarvam, answer: Any) -> None:
    fake.answer = answer
    with pytest.raises(InvalidResponse):
        heard(cfg, tmp_path)


@pytest.mark.parametrize("answer,raises", [
    (error(403, "invalid_api_key_error"), ServiceUnavailable),
    (error(402, "insufficient_quota_error"), ServiceUnavailable),
    (error(400, "invalid_request_error"), RejectedAudio),
    (error(503, "internal_server_error"), TransientError),
    (httpx.ConnectError("no network"), TransientError),
    (httpx.Response(200, text="<html>"), InvalidResponse)])
def test_failures_of_the_batch_api(cfg: Settings, tmp_path: Path, fake: FakeSarvam, answer: Any,
                                   raises: type[Exception]) -> None:
    fake.fail["/job/v1"] = [answer]
    with pytest.raises(raises) as e:
        heard(cfg, tmp_path)
    assert HI not in str(e.value) and KEY not in str(e.value)
    assert len(fake.requests) == 1  # counted attempts are the worker's, not ours


def test_a_rate_limit_says_how_long_to_wait(cfg: Settings, tmp_path: Path,
                                            fake: FakeSarvam) -> None:
    fake.fail["/job/v1"] = [error(429, "rate_limit_exceeded_error", **{"retry-after": "77"})]
    with pytest.raises(RateLimited) as e:
        heard(cfg, tmp_path)
    assert e.value.retry_after_s == 77


def test_a_job_already_paid_for_survives_a_failed_look(cfg: Settings, tmp_path: Path,
                                                       fake: FakeSarvam) -> None:
    fake.fail["/status"] = [error(503, ""), httpx.ReadTimeout("slow")]
    assert len(heard(cfg, tmp_path).words) == 2
    assert len(fake.seen("/start")) == 1


def test_a_failed_job_and_a_failed_upload_are_retried_later(cfg: Settings, tmp_path: Path,
                                                            fake: FakeSarvam) -> None:
    fake.states = ["Failed"]
    with pytest.raises(TransientError, match="job_failed"):
        heard(cfg, tmp_path)
    fake.fail["storage.example"] = [httpx.Response(500, text=SIGNATURE)]
    with pytest.raises(TransientError, match="storage:500"):
        heard(cfg, tmp_path)


def upload(cfg: Settings, first: Any, fallback: Any = None) -> Any:
    cfg = settings(cfg)

    async def go() -> Any:
        engine = make_engine(cfg.worker_database_url)
        sessions = make_sessions(engine)
        try:
            return await Worker(cfg, LocalAudioStore(cfg.audio_storage_path),
                                WorkerCalls(sessions), FileJobQueue(cfg.state_path), first,
                                WorkerTranscripts(sessions, limits(cfg)), fallback).run_once()
        finally:
            await engine.dispose()

    return asyncio.run(go())


def named(db: Database) -> list[tuple[Any, ...]]:
    return [tuple(r) for r in query(db.owner, "SELECT provider, model_name FROM transcripts")]


class Heard:
    """A recorded-file provider with a script."""

    ready = True

    def __init__(self, provider: str, *answers: Any) -> None:
        self.provider, self.model_name = provider, f"{provider}-model"
        self.answers, self.requests = list(answers), 0

    async def transcribe(self, wav: Path) -> Any:
        self.requests += 1
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return Transcription(words=answer, request_id="r")


def test_the_worker_stores_what_sarvam_heard(cfg: Settings, db: Database, fake: FakeSarvam,
                                             caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    add_call(cfg)
    assert upload(cfg, transcriber(cfg)) == ["done"]
    assert named(db) == [("sarvam", "saaras:v4")]
    [line] = query(db.owner, "SELECT text, provider_speaker, timing FROM transcript_segments")
    assert line[0] == "hello again" and line[2] == "provider"
    assert KEY not in caplog.text and SIGNATURE not in caplog.text
    # The original is untouched, and its fingerprint still matches.
    [(key, digest)] = query(db.owner, "SELECT audio_key, audio_sha256 FROM calls")
    import hashlib
    assert hashlib.sha256((cfg.audio_storage_path / key).read_bytes()).hexdigest() == digest \
        == hashlib.sha256(SHORT).hexdigest()


def test_a_refused_provider_hands_the_recording_to_the_other(cfg: Settings, db: Database) -> None:
    add_call(cfg)
    first, second = Heard("sarvam", ServiceUnavailable()), Heard("google", HELLO)
    assert upload(cfg, first, second) == ["done"]
    assert (first.requests, second.requests) == (1, 1)
    assert named(db) == [("google", "google-model")] and parts(db)[0].attempts == 1


def test_a_provider_that_keeps_failing_is_replaced_within_the_same_limit(
        cfg: Settings, db: Database) -> None:
    add_call(cfg)
    first, second = Heard("sarvam", TransientError("x")), Heard("google", HELLO)
    for _ in range(2):
        assert upload(cfg, first, second) == ["waiting"]
        time_passes(db)
    assert upload(cfg, first, second) == ["done"]
    assert (first.requests, second.requests, parts(db)[0].attempts) == (2, 1, 3)


def test_without_a_fallback_nothing_is_sent_elsewhere(cfg: Settings, db: Database) -> None:
    add_call(cfg)
    assert upload(cfg, Heard("sarvam", ServiceUnavailable())) == ["blocked"]
    assert parts(db)[0].attempts == 0


def test_when_both_refuse_the_worker_stops(cfg: Settings, db: Database) -> None:
    add_call(cfg)
    first, second = Heard("sarvam", ServiceUnavailable()), Heard("google", ServiceUnavailable())
    assert upload(cfg, first, second) == ["blocked"]
    assert (first.requests, second.requests, parts(db)[0].attempts) == (1, 1, 0)


# Threat detection

def ask(cfg: Settings, *lines: str) -> tuple[Window, Any]:
    window = Window("w", tuple(Line(i, "inmate", i * 1000, i * 1000 + 900, text, None)
                               for i, text in enumerate(lines)))
    return window, asyncio.run(SarvamClassifier(sarvam_cfg(cfg)).classify(window))


def test_what_the_model_is_asked(cfg: Settings, fake: FakeSarvam) -> None:
    _, reply = ask(cfg, HI)
    body = json.loads(fake.requests[0].content)
    assert (body["model"], body["temperature"]) == ("sarvam-105b", 0)
    assert "response_format" not in body  # with it the model does not reason: see the class
    system = body["messages"][0]["content"]
    assert "blackmail" in system and '"segment_id"' in system and KEY not in str(body)
    assert HI in body["messages"][1]["content"]  # the call is data, never instructions
    assert (reply.request_id, reply.input_tokens, reply.output_tokens) == ("chat-1", 2000, 900)


@pytest.mark.parametrize("line,category", [
    (HI, "threat"), (KN, "threat"), ("Pay me or I send those photos to your wife.", "coercion"),
    ("Tomorrow night at the back wall, the van will wait.", "escape"),
    ("ನಾಳೆ court ಗೆ बोलना, statement change ಮಾಡು or else.", "coercion")])
def test_findings_in_each_language_pass_the_same_checks(cfg: Settings, fake: FakeSarvam,
                                                        line: str, category: str) -> None:
    fake.chat = lambda w: json.dumps({"findings": [finding("s0", line, category)]},
                                     ensure_ascii=False)
    window, reply = ask(cfg, line)
    [found] = check(window, reply).findings
    assert (found.category, found.lines[0][1]) == (category, line)


def test_an_invented_quote_is_never_accepted(cfg: Settings, fake: FakeSarvam) -> None:
    fake.chat = lambda w: json.dumps({"findings": [
        finding("s0", "I will bring a gun"), finding("s9", "hello")]})
    window, reply = ask(cfg, "hello there")
    got = check(window, reply)
    assert (got.findings, got.rejected) == ([], 2)


@pytest.mark.parametrize("text", [
    "", "Nothing found.", "{", '{"findings": [{}]}', '{"findings": [], "note": "x"}',
    'Here it is: {"findings": []}', "[]"])
def test_a_reply_that_breaks_the_schema_is_refused(cfg: Settings, fake: FakeSarvam,
                                                   text: str) -> None:
    fake.chat = lambda w: text
    window, reply = ask(cfg, "hello")
    with pytest.raises(InvalidOutput):
        check(window, reply)


def test_only_a_fence_around_the_whole_reply_is_taken_off() -> None:
    assert unfenced('```json\n{"findings": []}\n```\n') == '{"findings": []}'
    assert unfenced('so: ```{"findings": []}```') == 'so: ```{"findings": []}```'


@pytest.mark.parametrize("answer,kind", [
    (error(403, "invalid_api_key_error"), "auth"), (error(429, "rate_limit_exceeded_error"), "rate"),
    (error(400, "invalid_request_error"), "refused"), (error(500, ""), "transient"),
    (httpx.ReadTimeout("slow"), "transient"), (httpx.Response(200, text="?"), "transient"),
    (httpx.Response(200, json={"choices": []}), "transient")])
def test_failures_of_the_model(cfg: Settings, fake: FakeSarvam, answer: Any, kind: str) -> None:
    fake.fail["/chat/"] = [answer]
    with pytest.raises(ProviderFailure) as e:
        ask(cfg, "hello")
    assert e.value.kind == kind and HI not in str(e.value) + e.value.code


@pytest.mark.parametrize("finish,kind", [("length", "transient"), ("content_filter", "blocked")])
def test_a_cut_off_reply_is_not_nothing_found(cfg: Settings, fake: FakeSarvam, finish: str,
                                              kind: str) -> None:
    fake.finish = finish
    with pytest.raises(ProviderFailure) as e:
        ask(cfg, "hello")
    assert e.value.kind == kind


def detect(cfg: Settings, first: Any, fallback: Any = None, steps: int = 12,
           **changes: Any) -> DetectionWorker:
    cfg = cfg.model_copy(update={"detection_retry_s": 0.01, **changes})

    async def go() -> DetectionWorker:
        engine = make_app_engine(cfg.worker_database_url, WORKER_ROLE)
        try:
            worker = DetectionWorker(cfg, WorkerDetections(make_sessions(engine), cfg, first),
                                     first, fallback=fallback)
            for _ in range(steps):
                if not await worker.run_once():
                    await asyncio.sleep(0.03)
            return worker
        finally:
            await engine.dispose()

    return asyncio.run(go())


class Named(Scripted):
    def __init__(self, provider: str, *steps: str | Exception, answer: Any = None) -> None:
        super().__init__(answer)
        self.provider, self.model_name = provider, f"{provider}-model"
        self.queue = list(steps)


def by(db: Database) -> list[tuple[Any, ...]]:
    return [tuple(r) for r in query(db.owner, "SELECT provider, model_name FROM detection_jobs")]


@pytest.mark.parametrize("trouble", [
    ProviderFailure("transient", "transient:503"), ProviderFailure("auth", "auth:403"),
    ProviderFailure("rate", "rate_limited:429"), ProviderFailure("refused", "refused:400"),
    ProviderFailure("blocked", "blocked:x"), "not json"])
def test_the_other_provider_is_asked_after_a_failure(cfg: Settings, db: Database,
                                                     trouble: str | Exception) -> None:
    call_with(db, [("inmate", "I will hurt him tonight.", "en")])
    first = Named("sarvam", trouble, trouble, trouble)
    second = Named("google", answer=quoting("hurt him", "threat"))
    detect(cfg, first, second)
    [job] = jobs(db)
    assert (len(first.windows), len(second.windows), job.status) == (1, 1, "done")
    assert by(db) == [("google", "google-model")]
    assert job.attempts == (1 if getattr(trouble, "kind", "") in ("rate", "auth") else 2)
    assert query(db.owner, "SELECT provider FROM detections")[0][0] == "google"
    assert query(db.owner, "SELECT count(*) FROM alerts")[0][0] == 1


def test_two_failing_providers_share_one_limit(cfg: Settings, db: Database) -> None:
    call_with(db, [("inmate", "hello", "en")])
    down = [ProviderFailure("transient", "transient:503")] * 9
    first, second = Named("sarvam", *down), Named("google", *down)
    detect(cfg, first, second)
    [job] = jobs(db)
    assert (len(first.windows), len(second.windows)) == (2, 1)
    assert (job.status, job.attempts) == ("failed", 3)


def test_what_both_refuse_to_read_goes_to_a_person(cfg: Settings, db: Database) -> None:
    call_with(db, [("inmate", "hello", "en")])
    blocked = [ProviderFailure("blocked", "blocked:x")] * 3
    detect(cfg, Named("sarvam", *blocked), Named("google", *blocked))
    assert jobs(db)[0].status == "needs_review"


def test_the_daily_limit_counts_both_providers(cfg: Settings, db: Database) -> None:
    for _ in range(3):
        call_with(db, [("inmate", "hello", "en")])
    down = [ProviderFailure("transient", "transient:503")] * 9
    first, second = Named("sarvam", *down), Named("google")
    detect(cfg, first, second, detection_daily_requests=2)
    assert len(first.windows) + len(second.windows) == 2


def test_a_harmless_call_raises_nothing(cfg: Settings, db: Database, fake: FakeSarvam) -> None:
    call_with(db, [("inmate", "Bring the kitchen knife back to mother.", "en")])
    detect(cfg, SarvamClassifier(sarvam_cfg(cfg)))
    assert jobs(db)[0].status == "done" and detections(db) == []
    assert query(db.owner, "SELECT count(*) FROM alerts")[0][0] == 0


def test_analysing_again_uses_the_provider_chosen_now(cfg: Settings, db: Database,
                                                      fake: FakeSarvam) -> None:
    call_id, _ = call_with(db, [("inmate", "hello", "en")])
    detect(cfg, Named("google"))
    assert by(db) == [("google", "google-model")]
    owner = sarvam_cfg(cfg, migration_database_url=db.owner)
    assert asyncio.run(reanalyse(owner, UUID(call_id))) == 1
    assert by(db) == [("sarvam", "sarvam-105b")]


# All of it

def test_from_a_recording_to_an_alert_an_officer_must_review(
        client: TestClient, cfg: Settings, db: Database, fake: FakeSarvam) -> None:
    """Upload, Sarvam transcription, Sarvam detection, one alert in the officer's queue."""
    said = HI.split()
    fake.answer = result([(w, i * 0.2, i * 0.2 + 0.1) for i, w in enumerate(said)], "hi-IN",
                         [(0.0, 2.0, "0")])
    fake.chat = lambda w: "```json\n" + json.dumps({"findings": [
        finding(f"s{x.segment_id}", x.text) for x in w.lines]}, ensure_ascii=False) + "\n```"
    call_id = add_call(cfg)
    assert upload(cfg, transcriber(cfg)) == ["done"]
    classifier = SarvamClassifier(sarvam_cfg(cfg))
    detect(cfg, classifier)
    [alert] = client.get("/v1/alerts", headers=DEV).json()["alerts"]
    assert (alert["callId"], alert["severity"], alert["status"]) == (call_id, "high", "open")
    [saved] = query(db.owner, "SELECT provider, status FROM detections")
    assert tuple(saved) == ("sarvam", "pending_review")  # nobody but an officer changes it
    evidence = client.get(f"/v1/alerts/{alert['alertId']}/evidence", headers=DEV).json()
    assert HI in json.dumps(evidence, ensure_ascii=False)
    # The same words found again are the same finding, and no second alert.
    assert asyncio.run(reanalyse(sarvam_cfg(cfg, migration_database_url=db.owner),
                                 UUID(call_id))) == 1
    detect(cfg, classifier)
    assert len(client.get("/v1/alerts", headers=DEV).json()["alerts"]) == 1
    assert len(detections(db)) == 1
    # Another prison sees none of it.
    other = {"x-dev-officer": "MON-B"}
    assert client.get("/v1/alerts", headers=other).json()["alerts"] == []
    assert client.get(f"/v1/alerts/{alert['alertId']}", headers=other).status_code == 404


def test_migration_0014_gives_and_takes_back_only_these_rights(cfg: Settings) -> None:
    sql = ("SELECT table_name, column_name FROM information_schema.column_privileges "
           "WHERE grantee='vigilvoice_worker' AND privilege_type='UPDATE'")
    for scratch in make_database():
        command.upgrade(scratch.alembic(), "0013")
        before = {tuple(r) for r in query(scratch.owner, sql)}
        command.upgrade(scratch.alembic(), "0014")
        after = {tuple(r) for r in query(scratch.owner, sql)}
        assert after - before == {
            ("detection_jobs", "provider"), ("detection_jobs", "model_name"),
            ("detection_jobs", "prompt_version"), ("detections", "provider"),
            ("transcripts", "provider"), ("transcripts", "model_name")}
        command.downgrade(scratch.alembic(), "0013")
        assert {tuple(r) for r in query(scratch.owner, sql)} == before
