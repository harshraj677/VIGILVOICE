"""Real calls to gemini-transcribe-1 for recorded files. Skipped unless asked for, as
they cost money and send audio to Google.

Run with VIGILVOICE_REAL_GEMINI=1 and GEMINI_API_KEY in backend/.env, and recordings
in var/test-speech/ (en, hi, kn: see test_gemini_real.py). GEMINI_FILE_ENABLED need not
be set: asking for these tests is the consent. Recordings must be synthetic or acted,
never real calls. Each test goes through the real worker: the stored original, ffmpeg,
the part plan, the request, the checks and the database. Timings go to
var/test-speech/file_results.json.
"""
from __future__ import annotations

import asyncio
import io
import json
import os
import wave
from pathlib import Path
from time import monotonic
from typing import Any

import pytest
from conftest import Database, query
from pydantic import SecretStr
from test_gemini_real import SPEECH, pcm16k, similarity, speech
from test_processing import FFMPEG
from test_transcripts import add_call

from vigilvoice.config import Settings
from vigilvoice.db import make_engine, make_sessions
from vigilvoice.gemini_file import GeminiFileTranscriber
from vigilvoice.live_pipeline import RATE
from vigilvoice.queue import FileJobQueue
from vigilvoice.records import WorkerCalls
from vigilvoice.storage import LocalAudioStore
from vigilvoice.transcripts import WorkerTranscripts
from vigilvoice.upload_worker import Outcome, Worker, limits

RESULTS: dict[str, Any] = {}


@pytest.fixture
def real(cfg: Settings) -> Settings:
    """The test database and folders, with only the key taken from backend/.env."""
    if os.environ.get("VIGILVOICE_REAL_GEMINI") != "1":
        pytest.skip("real Gemini calls not asked for (VIGILVOICE_REAL_GEMINI=1)")
    key = Settings().gemini_api_key
    if not key.get_secret_value():
        pytest.skip("GEMINI_API_KEY is not set in backend/.env")
    return cfg.model_copy(update={"gemini_api_key": key, "gemini_file_enabled": True,
                                  "ffmpeg_path": FFMPEG})


def wav_bytes(pcm: bytes) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)
    return out.getvalue()


def silence(seconds: float) -> bytes:
    return bytes(2 * int(RATE * seconds))


def run(cfg: Settings) -> tuple[list[Outcome], float]:
    async def go() -> list[Outcome]:
        engine = make_engine(cfg.worker_database_url)
        sessions = make_sessions(engine)
        worker = Worker(cfg, LocalAudioStore(cfg.audio_storage_path), WorkerCalls(sessions),
                        FileJobQueue(cfg.state_path), GeminiFileTranscriber(cfg),
                        WorkerTranscripts(sessions, limits(cfg)))
        try:
            return await worker.run_once()
        finally:
            await engine.dispose()

    started = monotonic()
    outcomes = asyncio.run(go())
    return outcomes, monotonic() - started


def stored(db: Database) -> tuple[list[Any], list[Any]]:
    parts = query(db.owner, "SELECT part_index, status, error_code, start_time_ms, end_time_ms "
                            "FROM transcription_parts ORDER BY part_index")
    segments = query(db.owner, "SELECT start_time_ms, end_time_ms, text, part_index, "
                               "provider_speaker FROM transcript_segments ORDER BY segment_index")
    return parts, segments


def record(name: str, result: dict[str, Any]) -> None:
    RESULTS[name] = result
    (SPEECH / "file_results.json").write_text(
        json.dumps(RESULTS, ensure_ascii=False, indent=2), "utf-8")


def check_times(segments: list[Any], length_ms: int) -> None:
    starts = [s[0] for s in segments]
    assert starts == sorted(starts)
    assert all(0 <= s[0] <= s[1] <= length_ms + 500 for s in segments), segments


@pytest.mark.parametrize("lang", ["en", "hi", "kn"])
def test_a_real_recording_is_transcribed_and_stored(lang: str, real: Settings,
                                                    db: Database) -> None:
    pcm, expected = speech(lang)
    add_call(real, wav_bytes(pcm))
    outcomes, seconds = run(real)
    parts, segments = stored(db)
    got = " ".join(s[2] for s in segments)
    length_ms = len(pcm) * 1000 // (2 * RATE)
    record(lang, {"audio_s": length_ms / 1000, "wall_s": round(seconds, 2), "got": got,
                  "expected": expected, "similarity": round(similarity(got, expected), 3),
                  "speakers": sorted({s[4] for s in segments if s[4]})})
    assert outcomes == ["done"]
    assert [p[1] for p in parts] == ["done"]
    assert similarity(got, expected) >= 0.6, (got, expected)
    check_times(segments, length_ms)
    [status] = query(db.owner, "SELECT status FROM transcripts")
    assert status[0] == "completed"


def test_a_long_real_recording_is_sent_in_default_sized_parts(real: Settings,
                                                              db: Database) -> None:
    """About 4.5 minutes, so two parts of the default size (G24): the size that is sent."""
    pieces = [speech(lang) for lang in ("en", "hi", "kn")]
    one_round = b"".join(pcm + silence(1.5) for pcm, _ in pieces)
    rounds = int(270 * 2 * RATE // len(one_round)) + 1
    pcm = one_round * rounds
    length_ms = len(pcm) * 1000 // (2 * RATE)
    assert real.split_seconds == 235 and length_ms > 235_000
    add_call(real, wav_bytes(pcm))
    outcomes, seconds = run(real)
    parts, segments = stored(db)
    record("long", {"audio_s": length_ms / 1000, "wall_s": round(seconds, 2),
                    "parts": [list(p) for p in parts], "segments": len(segments)})
    assert outcomes == ["done"]
    assert [p[1] for p in parts] == ["done", "done"]
    assert {s[3] for s in segments} == {0, 1}  # both parts gave words
    check_times(segments, length_ms)
    got = " ".join(s[2] for s in segments)
    expected = " ".join([" ".join(words for _, words in pieces)] * rounds)
    # The overlap must not repeat speech: the text is no longer than what was said.
    assert similarity(got, expected) >= 0.6
    assert len(got.split()) <= len(expected.split()) * 1.15


def test_a_real_invalid_key_stops_the_worker_without_failing_the_call(
        real: Settings, db: Database) -> None:
    bad = real.model_copy(update={"gemini_api_key": SecretStr("AIza" + "0" * 35)})
    pcm, _ = speech("en")
    add_call(bad, wav_bytes(pcm))
    outcomes, _ = run(bad)
    parts, segments = stored(db)
    assert outcomes == ["blocked"]
    assert segments == []
    assert all(p[1] == "pending" and p[2] is None for p in parts)  # released, not failed
    [status] = query(db.owner, "SELECT status FROM calls")
    assert status[0] != "failed"
