"""Real calls to Google's Live API. Skipped unless asked for, as they cost money and
send audio to Google.

Run with VIGILVOICE_REAL_GEMINI=1, GEMINI_API_KEY and GEMINI_LIVE_ENABLED=true in
backend/.env, and recordings in var/test-speech/: en.wav, hi.wav, kn.wav, each with
the words spoken in en.txt, hi.txt, kn.txt. Recordings must be synthetic or acted,
never real calls, and on a free-tier key Google may use them to improve its products.
Any WAV works: it is converted to 16 kHz mono here. Results, with latencies, go to
var/test-speech/results.json.
"""
from __future__ import annotations

import asyncio
import itertools
import json
import os
import re
import unicodedata
import wave
from difflib import SequenceMatcher
from pathlib import Path
from time import monotonic
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from conftest import DEV, LOCAL, Database, query
from test_live import person, work
from test_livekit_integration import primed, real, until  # noqa: F401
from vigilvoice.api import create_app
from vigilvoice.dev_publish import publish, wav_frames
from vigilvoice.live import WorkerLive
from vigilvoice.live_worker import Supervisor
from vigilvoice.livekit_service import LiveKitRooms

from vigilvoice.config import Settings
from vigilvoice.gemini_live import GeminiLiveTranscriber, classify, gemini_configured
from vigilvoice.live_pipeline import RATE, Health, LiveResult, SidePipeline, TranscriptionStopped

SPEECH = Path(__file__).resolve().parents[1] / "var" / "test-speech"
FRAME_MS = 20
CALL = "00000000-0000-0000-0000-00000000aaaa"
LANGUAGES = {"en": "English", "hi": "Hindi", "kn": "Kannada"}
RESULTS: dict[str, Any] = {}


def real_settings() -> Settings:
    if os.environ.get("VIGILVOICE_REAL_GEMINI") != "1":
        pytest.skip("real Gemini calls not asked for (VIGILVOICE_REAL_GEMINI=1)")
    cfg = Settings()
    if not gemini_configured(cfg):
        pytest.skip("GEMINI_API_KEY and GEMINI_LIVE_ENABLED=true are not set")
    return cfg


def speech(lang: str) -> tuple[bytes, str]:
    audio, words = SPEECH / f"{lang}.wav", SPEECH / f"{lang}.txt"
    if not audio.exists() or not words.exists():
        pytest.skip(f"no {LANGUAGES[lang]} recording in {SPEECH}")
    return pcm16k(audio), words.read_text("utf-8").strip()


def pcm16k(path: Path) -> bytes:
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            pytest.skip(f"{path.name}: 16-bit WAV needed")
        channels, rate = w.getnchannels(), w.getframerate()
        raw = w.readframes(w.getnframes())
    samples = memoryview(raw).cast("h")
    mono = [sum(samples[i:i + channels]) // channels for i in range(0, len(samples), channels)]
    if rate != RATE:  # linear interpolation is enough for speech
        step, out = rate / RATE, []
        for n in range(int(len(mono) / step) - 1):
            x = n * step
            i = int(x)
            out.append(int(mono[i] + (mono[i + 1] - mono[i]) * (x - i)))
        mono = out
    return b"".join(int(s).to_bytes(2, "little", signed=True) for s in mono)


def normal(text: str) -> str:
    text = unicodedata.normalize("NFC", text).lower()
    return " ".join(re.sub(r"[^\w\s]", " ", text).split())


def similarity(got: str, expected: str) -> float:
    return SequenceMatcher(None, normal(got), normal(expected)).ratio()


class Records:
    """Stands in for the database: what the worker would record about each session."""

    def __init__(self) -> None:
        self.rows: dict[int, dict[str, Any]] = {}

    async def open_stream(self, call_id: UUID, channel: str, provider: str, model: str,
                          first_ms: int, budget_ms: int) -> int:
        stream_id = len(self.rows) + 1
        self.rows[stream_id] = {"channel": channel, "model": model, "reserved_ms": 0}
        return stream_id

    async def extend_stream(self, stream_id: int, audio_ms: int, budget_ms: int) -> int:
        self.rows[stream_id]["reserved_ms"] = audio_ms + 60_000
        return audio_ms + 60_000

    async def stream_started(self, stream_id: int, provider_session_id: str | None) -> None:
        self.rows[stream_id]["provider_session_id"] = provider_session_id

    async def close_stream(self, stream_id: int, audio_ms: int, error_code: str | None,
                           input_tokens: int | None, output_tokens: int | None) -> None:
        self.rows[stream_id].update(audio_ms=audio_ms, error_code=error_code,
                                    input_tokens=input_tokens, output_tokens=output_tokens)


class Timed:
    def __init__(self) -> None:
        self.partials: list[tuple[float, LiveResult]] = []
        self.finals: list[tuple[float, LiveResult]] = []
        self.gaps: list[tuple[int, int, str]] = []

    async def partial(self, side: str, result: LiveResult) -> None:
        self.partials.append((monotonic(), result))

    async def final(self, side: str, result: LiveResult) -> None:
        self.finals.append((monotonic(), result))

    async def gap(self, side: str, start_ms: int, end_ms: int, reason: str) -> None:
        self.gaps.append((start_ms, end_ms, reason))

    async def health(self, side: str, state: Health) -> None:
        pass


async def stream(transcriber: GeminiLiveTranscriber, side: str, pcm: bytes,
                 cfg: Settings) -> tuple[Timed, dict[int, float]]:
    """Feed the audio at the speed it was spoken, as LiveKit would."""
    sink = Timed()
    pipeline = SidePipeline(CALL, side, transcriber, sink, chunk_ms=cfg.live_chunk_ms,
                            timeout_s=15, replay_ms=cfg.live_replay_ms)
    sender = asyncio.create_task(pipeline.run())
    pushed: dict[int, float] = {}  # call time (ms) -> when it was handed over
    frame = FRAME_MS * RATE // 1000 * 2
    begun = monotonic()
    for n, at in enumerate(range(0, len(pcm), frame)):
        await asyncio.sleep(max(0.0, begun + n * FRAME_MS / 1000 - monotonic()))
        pipeline.push(pcm[at:at + frame], (n + 1) * FRAME_MS)
        pushed[(n + 1) * FRAME_MS] = monotonic()
    pipeline.finish()
    await asyncio.wait_for(sender, 60)
    return sink, pushed


def report(lang: str, side: str, sink: Timed, pushed: dict[int, float],
           expected: str, records: Records) -> dict[str, Any]:
    text = " ".join(r.text for _, r in sink.finals)
    times = sorted(pushed)
    audio_end = pushed[times[-1]]
    latency = []
    for got_at, line in sink.finals:
        # When the audio up to this line's end had been handed over.
        sent = next((pushed[t] for t in times if t >= line.end_ms), audio_end)
        latency.append(round(got_at - sent, 3))
    first_partial = sink.partials[0][0] - pushed[times[0]] if sink.partials else None
    result = {
        "language": LANGUAGES[lang], "side": side, "expected": expected, "got": text,
        "similarity": round(similarity(text, expected), 3),
        "languages_reported": sorted({r.language or "-" for _, r in sink.finals}),
        "timing": sorted({r.timing for _, r in sink.finals}),
        "lines": [(r.start_ms, r.end_ms, r.text) for _, r in sink.finals],
        "partials": len(sink.partials), "gaps": sink.gaps,
        "seconds_from_audio_to_final_line": latency,
        "seconds_from_start_to_first_partial": first_partial and round(first_partial, 3),
        "sessions": [row for row in records.rows.values()
                     if row["channel"] == (side if side != "rollover" else "inmate")],
    }
    RESULTS[f"{lang}:{side}"] = result
    SPEECH.mkdir(parents=True, exist_ok=True)
    (SPEECH / "results.json").write_text(json.dumps(RESULTS, ensure_ascii=False, indent=2),
                                         "utf-8")
    return result


def check(result: dict[str, Any]) -> None:
    assert result["got"], "Google returned no final text"
    assert not result["gaps"], result["gaps"]
    assert result["similarity"] >= 0.6, (result["got"], result["expected"])
    starts = [line[0] for line in result["lines"]]
    assert starts == sorted(starts)


@pytest.mark.parametrize("lang", ["en", "hi", "kn"])
def test_real_speech_is_transcribed(lang: str) -> None:
    cfg = real_settings()
    pcm, expected = speech(lang)
    records = Records()

    async def go() -> dict[str, Any]:
        transcriber = GeminiLiveTranscriber(cfg, records)
        sink, pushed = await stream(transcriber, "inmate", pcm, cfg)
        return report(lang, "inmate", sink, pushed, expected, records)

    check(asyncio.run(go()))


def test_real_two_sides_are_kept_apart() -> None:
    cfg = real_settings()
    available = [lang for lang in LANGUAGES if (SPEECH / f"{lang}.wav").exists()]
    if len(available) < 2:
        pytest.skip("two recordings in different languages are needed")
    inmate, outside = available[:2]
    (pcm_a, text_a), (pcm_b, text_b) = speech(inmate), speech(outside)
    records = Records()

    async def go() -> tuple[dict[str, Any], dict[str, Any]]:
        transcriber = GeminiLiveTranscriber(cfg, records)
        (sink_a, at_a), (sink_b, at_b) = await asyncio.gather(
            stream(transcriber, "inmate", pcm_a, cfg), stream(transcriber, "outside", pcm_b, cfg))
        return (report(inmate, "inmate", sink_a, at_a, text_a, records),
                report(outside, "outside", sink_b, at_b, text_b, records))

    a, b = asyncio.run(go())
    check(a)
    check(b)
    assert similarity(a["got"], text_b) < a["similarity"]  # each side heard its own words


def test_a_real_invalid_key_is_refused() -> None:
    cfg = real_settings().model_copy(update={"gemini_api_key": SecretStr("invalid-key-0000")})
    records = Records()

    async def go() -> None:
        transcriber = GeminiLiveTranscriber(cfg, records)
        with pytest.raises(TranscriptionStopped, match="transcription_unavailable"):
            await transcriber.open(CALL, "inmate", 0)

    asyncio.run(go())
    [row] = records.rows.values()
    RESULTS["invalid_key"] = {"error_code": row["error_code"]}
    (SPEECH / "results.json").write_text(json.dumps(RESULTS, ensure_ascii=False, indent=2),
                                         "utf-8")
    assert row["error_code"].split(":")[0] in ("auth", "refused")
    assert classify(RuntimeError()) == ("transient", "transient:RuntimeError")


def test_real_session_rollover_loses_and_repeats_nothing() -> None:
    """Sessions replaced every few seconds: each line comes once, in order."""
    cfg = real_settings().model_copy(update={"live_session_max_s": 11.0})
    pcm, expected = speech("en")
    pcm = pcm + pcm  # two readings, so that the call outlasts one session
    records = Records()

    async def go() -> dict[str, Any]:
        transcriber = GeminiLiveTranscriber(cfg, records)
        sink, pushed = await stream(transcriber, "inmate", pcm, cfg)
        return report("en", "rollover", sink, pushed, expected + " " + expected, records)

    result = asyncio.run(go())
    rows = list(records.rows.values())
    assert len(rows) >= 2 and all(r["error_code"] is None for r in rows), rows
    # Audio sent again to a new session is at most the replay window each time.
    sent = sum(r["audio_ms"] for r in rows)
    assert sent <= len(pcm) // 32 + (len(rows) - 1) * cfg.live_replay_ms
    check(result)


# Through everything: LiveKit, the worker, Gemini and PostgreSQL

def livekit_and_gemini(real: Settings) -> Settings:
    google = real_settings()
    return real.model_copy(update={"gemini_api_key": google.gemini_api_key,
                                   "gemini_live_enabled": True, "live_chunk_ms": 250})


def test_real_call_through_livekit_and_gemini_is_stored(real: Settings, db: Database) -> None:
    cfg = livekit_and_gemini(real)
    (_, en_text), (_, hi_text) = speech("en"), speech("hi")
    primed(cfg)
    with TestClient(create_app(cfg), base_url=LOCAL, client=("127.0.0.1", 5000)) as api:
        sid = api.post("/v1/live-sessions", json=person(db), headers=DEV).json()["sessionId"]
        tokens = {side: api.post(f"/v1/live-sessions/{sid}/tokens", json={"role": side},
                                 headers=DEV).json() for side in ("inmate", "outside")}
        for side in ("inmate", "outside"):
            api.post(f"/v1/live-sessions/{sid}/notice", json={"side": side}, headers=DEV)

        async def call(repo: WorkerLive) -> None:
            rooms = LiveKitRooms(cfg)
            supervisor = Supervisor(cfg, repo, rooms, GeminiLiveTranscriber(cfg, repo))
            talking = []
            for side, lang in (("inmate", "en"), ("outside", "hi")):
                rate, frames = wav_frames(str(SPEECH / f"{lang}.wav"))
                silence = (bytes(rate // 100 * 2) for _ in range(300))  # 3 s, then speech
                talking.append(asyncio.create_task(publish(
                    tokens[side]["url"], tokens[side]["token"],
                    itertools.chain(silence, frames, (bytes(rate // 100 * 2) for _ in range(200))),
                    rate)))
            try:
                async def spoken() -> bool:
                    return all(t.done() for t in talking)

                await until(spoken, supervisor.tick, 90)
                for task in talking:
                    task.result()

                async def heard() -> bool:
                    rows = await asyncio.to_thread(
                        query, db.owner, "SELECT DISTINCT channel FROM transcript_segments")
                    return len(rows) == 2

                try:
                    await until(heard, supervisor.tick, 30)
                except TimeoutError:
                    for sql in ("SELECT channel, status, error_code, audio_ms, first_ms "
                                "FROM transcription_streams",
                                "SELECT type, payload::text FROM live_events ORDER BY seq",
                                "SELECT channel, text FROM transcript_segments"):
                        print(sql.split()[-1], await asyncio.to_thread(query, db.owner, sql))
                    raise
                await asyncio.to_thread(api.post, f"/v1/live-sessions/{sid}/end", headers=DEV)

                async def ended() -> bool:
                    return not supervisor.running and not await repo.open_sessions()

                await until(ended, supervisor.tick, 30)
            finally:
                for task in talking:
                    task.cancel()
                await asyncio.gather(*talking, return_exceptions=True)
                await rooms.close()

        work(cfg, call)
        transcript = api.get(f"/v1/live-sessions/{sid}/transcript", headers=DEV).json()

    got = {side: " ".join(r[0] for r in query(
        db.owner, "SELECT text FROM transcript_segments WHERE channel=:c "
        "ORDER BY start_time_ms", c=side)) for side in ("inmate", "outside")}
    rows = query(db.owner, "SELECT channel, status, error_code, audio_ms, model_name "
                 "FROM transcription_streams ORDER BY channel")
    RESULTS["livekit_end_to_end"] = {
        "inmate_en": {"got": got["inmate"], "similarity": round(similarity(got["inmate"], en_text), 3)},
        "outside_hi": {"got": got["outside"], "similarity": round(similarity(got["outside"], hi_text), 3)},
        "streams": [list(r) for r in rows], "gaps": transcript.get("gaps")}
    (SPEECH / "results.json").write_text(json.dumps(RESULTS, ensure_ascii=False, indent=2), "utf-8")
    assert similarity(got["inmate"], en_text) >= 0.6, got
    assert similarity(got["outside"], hi_text) >= 0.6, got
    assert similarity(got["inmate"], hi_text) < 0.3  # nothing crossed over
    assert {r[0] for r in rows} == {"inmate", "outside"}
    assert all(r[1] == "closed" and r[2] is None for r in rows), rows
    langs = {r[0] for r in query(db.owner, "SELECT DISTINCT lang FROM transcript_segments")}
    assert {"en", "hi"} <= langs


def test_a_private_call_never_reaches_gemini(real: Settings, db: Database) -> None:
    cfg = livekit_and_gemini(real)
    with TestClient(create_app(cfg), base_url=LOCAL, client=("127.0.0.1", 5000)) as api:
        sid = api.post("/v1/live-sessions", json=person(db, privileged=True),
                       headers=DEV).json()["sessionId"]
        token = api.post(f"/v1/live-sessions/{sid}/tokens", json={"role": "inmate"},
                         headers=DEV).json()

        async def call(repo: WorkerLive) -> int:
            rooms = LiveKitRooms(cfg)
            transcriber = GeminiLiveTranscriber(cfg, repo)
            supervisor = Supervisor(cfg, repo, rooms, transcriber)
            rate, frames = wav_frames(str(SPEECH / "en.wav"))
            talking = asyncio.create_task(publish(token["url"], token["token"], frames, rate))
            try:
                while not talking.done():
                    await supervisor.tick()
                    assert not supervisor.running
                    await asyncio.sleep(0.3)
                talking.result()
            finally:
                await rooms.close()
            return transcriber.connects

        assert work(cfg, call) == 0
    assert query(db.owner, "SELECT count(*) FROM transcription_streams") == [(0,)]
    assert query(db.owner, "SELECT count(*) FROM transcript_segments") == [(0,)]
