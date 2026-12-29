"""Gemini transcription of recorded files, against a fake Google server.

The real SDK sends real HTTP requests to a server on this machine. Nothing reaches
Google. The real-provider test is in test_gemini_real.py.
"""

import base64
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import asyncio
import pytest
from conftest import Database, query
from google import genai
from google.genai import types
from pydantic import SecretStr
from test_transcripts import SHORT, add_call, work

from vigilvoice.config import Settings
from vigilvoice.gemini_file import GeminiFileTranscriber, file_configured, offset_ms
from vigilvoice.transcribe import (InvalidResponse, RateLimited, RejectedAudio,
                                   ServiceUnavailable, TransientError)

SECRET_IN_ERROR = "the caller said something private"


def word(text: str, start: str, end: str, speaker: str | None = "spk:0") -> dict[str, Any]:
    note = {"type": "word_info", "text": text, "start_offset": start, "end_offset": end}
    return note | ({"speaker": speaker} if speaker else {})


def answer(*notes: dict[str, Any], text: str = "words") -> dict[str, Any]:
    return {"id": "v1_test", "status": "completed", "model": "gemini-transcribe-1",
            "steps": [{"type": "user_input", "content": [{"type": "text", "text": "x"}]},
                      {"type": "model_output", "content": [
                          {"type": "text", "text": text, "annotations": list(notes)}]}]}


class FakeGoogle:
    def __init__(self) -> None:
        self.status = 200
        self.reply: dict[str, Any] = answer(word("hello", "0.100s", "0.600s"))
        self.requests: list[dict[str, Any]] = []


@pytest.fixture
def google() -> Iterator[tuple[FakeGoogle, int]]:
    fake = FakeGoogle()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            fake.requests.append({"path": self.path, "headers": dict(self.headers),
                                  "body": json.loads(self.rfile.read(
                                      int(self.headers["content-length"])))})
            body = (fake.reply if fake.status == 200 else
                    {"error": {"code": fake.status, "message": SECRET_IN_ERROR}})
            out = json.dumps(body).encode()
            self.send_response(fake.status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield fake, server.server_port
    server.shutdown()


def configured(cfg: Settings, **changes: Any) -> Settings:
    return cfg.model_copy(update={"gemini_api_key": SecretStr("not-a-real-key"),
                                  "gemini_file_enabled": True} | changes)


def transcriber(cfg: Settings, port: int) -> GeminiFileTranscriber:
    client = genai.Client(api_key="not-a-real-key", http_options=types.HttpOptions(
        base_url=f"http://127.0.0.1:{port}", api_version="v1beta", timeout=10_000,
        retry_options=types.HttpRetryOptions(attempts=1)))
    return GeminiFileTranscriber(configured(cfg), client)


def wav(tmp_path: Path) -> Path:
    path = tmp_path / "part.wav"
    path.write_bytes(SHORT)
    return path


def test_off_unless_enabled_and_given_a_key(cfg: Settings) -> None:
    assert not file_configured(cfg)
    assert not file_configured(cfg.model_copy(update={"gemini_file_enabled": True}))
    assert not file_configured(cfg.model_copy(update={"gemini_api_key": SecretStr("k")}))
    assert file_configured(configured(cfg))


def test_the_request_sends_the_audio_inline_and_asks_for_word_times_and_speakers(
        cfg: Settings, google: tuple[FakeGoogle, int], tmp_path: Path) -> None:
    fake, port = google
    t = transcriber(cfg.model_copy(update={"file_language_codes": "kn-IN, en-IN"}), port)
    asyncio.run(t.transcribe(wav(tmp_path)))
    [request] = fake.requests
    body = request["body"]
    assert request["path"].endswith("/interactions")
    assert body["model"] == "gemini-transcribe-1"
    [step] = body["input"]
    assert step["type"] == "user_input"
    [audio] = step["content"]
    assert audio["type"] == "audio" and audio["mime_type"] == "audio/wav"
    assert base64.b64decode(audio["data"]) == SHORT
    assert body["generation_config"]["transcription_config"] == {
        "timestamp_granularities": ["word"], "diarization_mode": "speaker",
        "language_codes": ["kn-IN", "en-IN"]}
    # The key travels in a header, never in the address.
    assert "not-a-real-key" not in request["path"]
    assert request["headers"].get("x-goog-api-key") == "not-a-real-key"


def test_words_times_and_speakers_are_read_from_the_annotations(
        cfg: Settings, google: tuple[FakeGoogle, int], tmp_path: Path) -> None:
    fake, port = google
    fake.reply = answer(word("ನಮಸ್ಕಾರ,", "0.080s", "0.920s", None),
                        word("hello", "1s", "1.5s", "spk:1"),
                        {"type": "url_citation", "url": "ignored"},
                        word("  ", "2s", "2.1s"))
    result = asyncio.run(transcriber(cfg, port).transcribe(wav(tmp_path)))
    assert [(w.text, w.start_ms, w.end_ms, w.speaker) for w in result.words] == [
        ("ನಮಸ್ಕಾರ,", 80, 920, None), ("hello", 1000, 1500, "spk:1")]
    assert result.request_id == "v1_test"


def test_silence_gives_no_words(cfg: Settings, google: tuple[FakeGoogle, int],
                                tmp_path: Path) -> None:
    fake, port = google
    fake.reply = answer(text="")
    assert asyncio.run(transcriber(cfg, port).transcribe(wav(tmp_path))).words == []


@pytest.mark.parametrize("bad", [None, "1.5", "-1s", "soon"])
def test_a_time_that_cannot_be_read_is_an_invalid_answer(
        bad: str | None, cfg: Settings, google: tuple[FakeGoogle, int], tmp_path: Path) -> None:
    fake, port = google
    note = word("hello", "0s", "1s")
    note["end_offset"] = bad
    fake.reply = answer(note)
    with pytest.raises(InvalidResponse):
        asyncio.run(transcriber(cfg, port).transcribe(wav(tmp_path)))


def test_a_word_that_ends_before_it_starts_is_an_invalid_answer(
        cfg: Settings, google: tuple[FakeGoogle, int], tmp_path: Path) -> None:
    fake, port = google
    fake.reply = answer(word("hello", "2s", "1s"))
    with pytest.raises(InvalidResponse):
        asyncio.run(transcriber(cfg, port).transcribe(wav(tmp_path)))


@pytest.mark.parametrize(("status", "error"), [
    (429, RateLimited), (401, ServiceUnavailable), (403, ServiceUnavailable),
    (404, ServiceUnavailable), (400, RejectedAudio), (413, RejectedAudio),
    (500, TransientError), (503, TransientError)])
def test_each_provider_error_becomes_the_workers_error_without_its_message(
        status: int, error: type[Exception], cfg: Settings, google: tuple[FakeGoogle, int],
        tmp_path: Path) -> None:
    fake, port = google
    fake.status = status
    with pytest.raises(error) as raised:
        asyncio.run(transcriber(cfg, port).transcribe(wav(tmp_path)))
    assert SECRET_IN_ERROR not in str(raised.value)
    assert raised.value.__cause__ is None and raised.value.__suppress_context__


def test_a_rate_limit_waits_the_configured_time(cfg: Settings, google: tuple[FakeGoogle, int],
                                                tmp_path: Path) -> None:
    fake, port = google
    fake.status = 429
    t = transcriber(cfg.model_copy(update={"transcription_retry_s": 42.0}), port)
    with pytest.raises(RateLimited) as raised:
        asyncio.run(t.transcribe(wav(tmp_path)))
    assert raised.value.retry_after_s == 42.0


def test_offsets() -> None:
    assert offset_ms("0.080s") == 80 and offset_ms("12s") == 12_000
    with pytest.raises(InvalidResponse):
        offset_ms("1m")


def test_the_worker_stores_googles_words_as_segments(
        cfg: Settings, db: Database, google: tuple[FakeGoogle, int]) -> None:
    """Upload record, conversion, the real SDK, assembly and PostgreSQL together."""
    fake, port = google
    fake.reply = answer(word("hello", "0.100s", "0.600s"), word("there", "0.700s", "1.100s"))
    call_id = add_call(cfg)
    assert work(cfg, transcriber(cfg, port)) == ["done"]
    [run] = query(db.owner, "SELECT status, provider, model_name FROM transcripts")
    assert tuple(run) == ("completed", "google", "gemini-transcribe-1")
    lines = query(db.owner, "SELECT text, start_time_ms, end_time_ms FROM transcript_segments")
    assert [tuple(r) for r in lines] == [("hello there", 100, 1100)]
    [status] = query(db.owner, "SELECT status FROM calls WHERE id = :c", c=call_id)
    assert status[0] in ("analysing", "complete")
    assert len(fake.requests) == 1


def test_the_worker_retries_a_503_later_and_does_not_store_a_failure_as_silence(
        cfg: Settings, db: Database, google: tuple[FakeGoogle, int]) -> None:
    fake, port = google
    fake.status = 503
    add_call(cfg)
    assert work(cfg, transcriber(cfg, port)) == ["waiting"]
    [part] = query(db.owner, "SELECT status, error_code FROM transcription_parts")
    assert tuple(part) == ("pending", "transient")
    assert query(db.owner, "SELECT count(*) FROM transcript_segments")[0][0] == 0
