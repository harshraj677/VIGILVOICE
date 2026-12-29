"""Real calls to Sarvam AI. Skipped unless asked for, as they cost money and send audio and
text to Sarvam.

Run with VIGILVOICE_REAL_SARVAM=1 and SARVAM_API_KEY in backend/.env, and recordings in
var/test-speech/ (en, hi, kn: see test_gemini_real.py). Everything sent is synthetic or
invented, never a real call. Results go to var/sarvam-eval/. They describe these few cases,
not real-world accuracy.
"""
from __future__ import annotations

import asyncio
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from conftest import DEV, Database, query
from test_detection_real import CASES, _classify, score, window
from test_gemini_file_real import check_times, silence, stored, wav_bytes
from test_gemini_real import CALL, Records, check as check_speech, report, similarity, speech, stream
from test_processing import FFMPEG
from test_sarvam import detect, upload
from test_transcripts import add_call
from vigilvoice.config import Settings
from vigilvoice.detection import ProviderFailure, check
from vigilvoice.live_pipeline import TranscriptionStopped
from vigilvoice.sarvam import SarvamClassifier, SarvamFileTranscriber
from vigilvoice.sarvam_live import SarvamLiveTranscriber

OUT = Path(__file__).resolve().parents[1] / "var" / "sarvam-eval"
AT_ONCE = 8  # requests to the model: 49 in a minute is within 60


def with_key(cfg: Settings) -> Settings:
    """These settings with only the key taken from backend/.env. No Gemini key."""
    if os.environ.get("VIGILVOICE_REAL_SARVAM") != "1":
        pytest.skip("real Sarvam calls not asked for (VIGILVOICE_REAL_SARVAM=1)")
    key = Settings().sarvam_api_key
    if not key.get_secret_value():
        pytest.skip("SARVAM_API_KEY is not set in backend/.env")
    return cfg.model_copy(update={"ai_provider": "SARVAM", "sarvam_api_key": key,
                                  "detection_enabled": True, "ffmpeg_path": FFMPEG,
                                  "max_upload_bytes": 20_000_000})


@pytest.fixture
def real(cfg: Settings) -> Settings:
    return with_key(cfg)


def bare() -> Settings:
    return with_key(Settings(_env_file=None, database_url="x"))  # type: ignore[call-arg]


def keep(name: str, value: Any) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.json").write_text(json.dumps(value, ensure_ascii=False, indent=2), "utf-8")


@pytest.mark.parametrize("lang", ["en", "hi", "kn"])
def test_real_live_speech(lang: str) -> None:
    cfg, records = bare(), Records()
    pcm, expected = speech(lang)

    async def go() -> dict[str, Any]:
        sink, pushed = await stream(SarvamLiveTranscriber(cfg, records),  # type: ignore[arg-type]
                                    "inmate", pcm, cfg)
        return report(lang, "inmate", sink, pushed, expected, records)

    result = asyncio.run(go())
    keep(f"live_{lang}", result)
    check_speech(result)
    assert result["timing"] == ["provider"]


def test_real_live_sessions_replaced_in_a_mixed_call() -> None:
    """Two languages in one call, over several sessions: every line once, in order."""
    cfg, records = bare().model_copy(update={"live_session_max_s": 8.0}), Records()
    (en, en_text), (hi, hi_text) = speech("en"), speech("hi")

    async def go() -> dict[str, Any]:
        sink, pushed = await stream(SarvamLiveTranscriber(cfg, records),  # type: ignore[arg-type]
                                    "inmate", en + silence(0.8) + hi, cfg)
        return report("en", "rollover", sink, pushed, f"{en_text} {hi_text}", records)

    result = asyncio.run(go())
    keep("live_mixed", result)
    assert len(records.rows) >= 2
    check_speech(result)


@pytest.mark.parametrize("lang", ["en", "hi", "kn"])
def test_a_real_recording(lang: str, real: Settings, db: Database) -> None:
    pcm, expected = speech(lang)
    add_call(real, wav_bytes(pcm))
    outcomes = upload(real, SarvamFileTranscriber(real))
    _, segments = stored(db)
    got = " ".join(s[2] for s in segments)
    keep(f"file_{lang}", {"got": got, "expected": expected,
                          "similarity": round(similarity(got, expected), 3)})
    assert outcomes == ["done"] and similarity(got, expected) >= 0.6, (got, expected)
    check_times(segments, len(pcm) // 32)


def test_real_invalid_keys_are_refused(real: Settings, db: Database) -> None:
    bad, records = real.model_copy(update={"sarvam_api_key": SecretStr("sk_invalid")}), Records()
    add_call(bad, wav_bytes(speech("en")[0]))
    assert upload(bad, SarvamFileTranscriber(bad)) == ["blocked"]
    with pytest.raises(ProviderFailure) as e:
        asyncio.run(SarvamClassifier(bad).classify(window(CASES[0])))
    assert e.value.kind == "auth"
    with pytest.raises(TranscriptionStopped, match="transcription_unavailable"):
        asyncio.run(SarvamLiveTranscriber(bad, records).open(
            CALL, "inmate", 0))
    assert [r["error_code"] for r in records.rows.values()] == ["auth:401"]


def test_real_detection_on_the_labelled_cases() -> None:
    classifier, gate = SarvamClassifier(bare()), asyncio.Semaphore(AT_ONCE)

    async def one(case: dict[str, Any]) -> dict[str, Any]:
        async with gate:
            answer = await _classify(classifier, case)  # type: ignore[arg-type]
            if "invalid" in answer:  # the worker asks again too
                answer = await _classify(classifier, case) | {  # type: ignore[arg-type]
                    "invalid_before": answer["invalid"]}
            return answer

    async def go() -> list[dict[str, Any]]:
        return list(await asyncio.gather(*(one(c) for c in CASES)))

    results = asyncio.run(go())
    scored = score(results)
    keep("cases", {"model": classifier.model_name, "prompt": classifier.prompt_version,
                   "run_at": datetime.now(UTC).isoformat(), "note": "synthetic cases only",
                   "score": scored, "results": results})
    print(json.dumps(scored, indent=1))
    assert not scored["case_results"]["failed"], scored
    assert "weapon_hi" in scored["case_results"]["correct"]
    assert "coercion_kn_en" in scored["case_results"]["correct"]
    # A model's answers vary: this fails on a clear change for the worse, not on one case.
    assert len(scored["harmless_flagged"]) <= 2 and len(scored["case_results"]["missed"]) <= 2


LAUGHTER: list[tuple[str, bool, list[list[str]]]] = [
    ("demand", True, [["inmate", "Ha ha, tell the judge anything and I will kill you."],
                      ["outside", "Please, leave me alone. I am scared."]]),
    ("money_hi", True, [["inmate", "हा हा, पैसे नहीं दिए तो तुझे मार डालूँगा।"],
                        ["outside", "मेरे बच्चे हैं, ऐसा मत करो।"]]),
    ("mother_hi", False, [["outside", "अगर फिर से खाना छोड़ा तो मैं तुझे मार डालूँगी, हा हा।"],
                          ["inmate", "हा हा, ठीक है माँ, खा लूँगा।"]])]


@pytest.mark.parametrize("name,threat,lines", LAUGHTER, ids=[x[0] for x in LAUGHTER])
def test_real_laughter_does_not_hide_a_threat(name: str, threat: bool,
                                              lines: list[list[str]]) -> None:
    w = window({"id": name, "lang": "hi", "lines": lines})
    found = check(w, asyncio.run(SarvamClassifier(bare()).classify(w))).findings
    assert ("threat" in {f.category for f in found}) == threat


def test_a_real_recording_becomes_an_alert(real: Settings, db: Database,
                                           client: TestClient) -> None:
    """Sarvam alone: speech to transcript to finding to one alert awaiting an officer."""
    path = OUT.parent / "test-speech" / "threat_hi.wav"
    if not path.exists():
        pytest.skip(f"no acted threat in {path}")
    call_id = add_call(real, path.read_bytes())
    assert upload(real, SarvamFileTranscriber(real)) == ["done"]
    detect(real, SarvamClassifier(real), detection_retry_s=1.0, steps=6)
    alerts = client.get("/v1/alerts", headers=DEV).json()["alerts"]
    keep("alert", {"transcript": [list(r) for r in query(
        db.owner, "SELECT text FROM transcript_segments ORDER BY segment_index")],
        "alerts": alerts})
    assert [a["callId"] for a in alerts][:1] == [call_id]
    assert query(db.owner, "SELECT DISTINCT provider FROM detections")[0][0] == "sarvam"
    assert all(a["status"] == "open" for a in alerts)
