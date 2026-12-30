"""How the voices sound: the rules, the worker, who may see it, and that no severity depends on it.

A real PostgreSQL, real encrypted-or-plain storage and real ffmpeg with a FAKE listener that knows an
emotion by the pitch of a tone. So nothing here says how well the model hears: docs/VOICE_EMOTION.md does.
The last test runs the real model when it has been made on this computer.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import UUID

import numpy as np
import pytest
from alembic import command
from fastapi.testclient import TestClient

from conftest import ROOT, Database, make_database, query
from test_detection_flow import OTHER_PRISON, SUP, THREAT, Scripted, call_with, quoting, run
from test_live import CATALOG
from vigilvoice.config import Settings
from vigilvoice.db import API_ROLE, WORKER_ROLE, make_app_engine, make_sessions
from vigilvoice.emotion import (CALIBRATION, CLASSES, RATE, Emotion, Heard, ModelProblem, Scores, Sound,
                                calibrated, hear, is_english, judge, load)
from vigilvoice.emotion_worker import EmotionWorker, Line, WorkerVoices, cut
from vigilvoice.storage import audio_store
from vigilvoice.voice_report import EXPECTED, fit_of

PITCH = {300: "anger", 500: "calm", 700: "fear", 900: "happiness"}
MODEL = ROOT / "var/models/emotion2vec_plus_large"


def scores(**p: float) -> Any:
    rest = (1 - sum(p.values())) / (len(CLASSES) - len(p))
    return np.array([p.get(c, rest) for c in CLASSES])


def tone(pitch: int, seconds: float = 3.5, loud: float = 0.3) -> Sound:
    at = np.arange(int(seconds * RATE)) / RATE
    return (loud * np.sin(2 * np.pi * pitch * at)).astype(np.float32)


class Ear:
    """FAKE listener."""

    name = "fake-ear"

    def __init__(self, fails: Exception | None = None, times: int = 0) -> None:
        self.fails, self.times, self.heard = fails, times, 0

    def listen(self, sound: Sound) -> Scores:
        self.heard += 1
        if self.fails and self.heard <= self.times:
            raise self.fails
        pitch = int(np.abs(np.fft.rfft(sound)).argmax() * RATE / len(sound))
        near = min(PITCH, key=lambda p: abs(p - pitch))
        p = scores(**{PITCH[near]: 0.99})
        return np.stack([p, p])


def recording(*sides: list[int]) -> bytes:
    """A WAV with one tone for each line of call_with: 3.5 seconds, then half a second of silence."""
    pause = np.zeros(RATE // 2, dtype=np.float32)
    data = np.stack([np.concatenate([x for p in side for x in (
        tone(p) if p else np.zeros(int(3.5 * RATE), np.float32), pause)]) for side in sides], axis=1)
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(len(sides))
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes((data * 32767).astype("<i2").tobytes())
    return out.getvalue()


def keep(cfg: Settings, db: Database, call_id: str, audio: bytes) -> str:
    key, digest = asyncio.run(audio_store(cfg).save_original(UUID(call_id), io.BytesIO(audio), len(audio)))
    query(db.owner, "ALTER TABLE calls DISABLE TRIGGER USER")  # an upload has its recording from the start
    query(db.owner, "UPDATE calls SET audio_key=:k, audio_sha256=:d WHERE id=:c", k=key, d=digest, c=call_id)
    query(db.owner, "ALTER TABLE calls ENABLE TRIGGER USER")
    return key


def listen(cfg: Settings, ear: Any, steps: int = 6, now: bool = True, **settings: Any) -> EmotionWorker:
    cfg = cfg.model_copy(update=settings)

    async def go() -> EmotionWorker:
        engine = make_app_engine(cfg.worker_database_url, WORKER_ROLE)
        try:
            worker = EmotionWorker(cfg, audio_store(cfg), WorkerVoices(make_sessions(engine), cfg), ear)
            for _ in range(steps):
                if not await worker.run_once():
                    break
            return worker
        finally:
            await engine.dispose()

    return asyncio.run(go())


def row(db: Database) -> Any:
    [found] = query(db.owner, "SELECT status, error_code, attempts, model_name, lines, lease_owner "
                    "FROM voice_emotions")
    return found


# What is said about a sound

@pytest.mark.parametrize("p,english,emotion,unsure", [
    (scores(anger=0.61), False, "anger", None),
    (scores(happiness=0.79), True, None, "mixed"),  # the published scores must be surer
    (scores(anger=0.85), True, "anger", None),
    (scores(anger=0.4, sadness=0.38), False, "distress", None),
    (scores(anger=0.3, sadness=0.2, happiness=0.4), False, None, "mixed"),
    (scores(happiness=0.5, anger=0.2), False, None, "mixed"),
])
def test_an_emotion_is_named_only_when_the_model_is_sure(
        p: Any, english: bool, emotion: str | None, unsure: str | None) -> None:
    heard = judge(np.stack([p, p]), english)
    assert (heard.emotion, heard.unsure) == (emotion, unsure)
    assert Heard.read(json.loads(json.dumps(heard.stored()))) == heard


def test_calm_needs_both_the_published_and_the_calibrated_scores() -> None:
    sure, leaning, against = scores(calm=0.99), scores(calm=0.4, sadness=0.3), scores(calm=0.2)
    assert judge(np.stack([sure, leaning]), False).emotion == "calm"
    assert judge(np.stack([sure, against]), False).emotion is None
    assert judge(np.stack([scores(calm=0.9), leaning]), False).emotion is None
    # The calibrated scores win when they are sure of strain.
    assert judge(np.stack([sure, scores(fear=0.9)]), False).emotion == "fear"


def test_a_short_or_silent_line_is_not_judged_and_a_long_one_is_heard_in_parts() -> None:
    ear = Ear()
    assert hear(ear, tone(300, 0.7), "kn").unsure == "short"
    assert hear(ear, np.zeros(0, np.float32), None).unsure == "short"
    assert hear(ear, tone(300, 3, loud=0.001), "kn").unsure == "quiet"
    assert ear.heard == 0
    assert hear(ear, tone(300, 25), "kn").emotion == "anger" and ear.heard == 3
    # Pauses around a voice do not make it quiet.
    assert hear(ear, np.concatenate([np.zeros(RATE * 2, np.float32), tone(700, 1.5)]), "hi").emotion == "fear"


def test_only_english_uses_the_published_scores() -> None:
    assert [is_english(x) for x in ("en", "en-IN", "EN", "kn", "hi", None, "", "enx")] == [
        True, True, True, False, False, False, False, False]


def test_every_line_is_cut_from_its_own_side(tmp_path: Path) -> None:
    path = tmp_path / "v.wav"
    path.write_bytes(recording([300, 0], [0, 700]))
    ear = Ear()
    assert hear(ear, cut(path, Line(1, 0, 3500, "inmate", "kn")), "kn").emotion == "anger"
    assert hear(ear, cut(path, Line(2, 0, 3500, "outside", "kn")), "kn").unsure == "quiet"
    assert hear(ear, cut(path, Line(3, 4000, 7500, "outside", "kn")), "kn").emotion == "fear"
    assert len(cut(path, Line(4, 90_000, 95_000, "inmate", "kn"))) == 0  # after the end


def test_the_words_and_the_voice_are_compared_for_every_category() -> None:
    from vigilvoice.detection import CATEGORIES
    assert set(EXPECTED) == set(CATEGORIES)

    def fit(category: str, heard: list[Emotion | None]) -> str | None:
        found = fit_of(category, heard)
        return found.fit if found else None

    assert fit("code_word", ["anger"]) is None  # said, and nothing more is claimed
    assert fit("threat", ["calm", "anger"]) == "fits"
    assert fit("threat", ["happiness"]) == "other_emotion"
    assert fit("threat", ["calm", None]) == "calm"
    assert fit("threat", [None]) == fit("threat", []) == "unclear"
    assert fit("distress", ["sadness"]) == "fits"


# The worker, and what an officer sees

THREATENS = quoting("break", "threat", "high", "days")


def reported(client: TestClient, call: str, headers: dict[str, str] = SUP) -> Any:
    return client.get(f"/v1/calls/{call}/report", headers=headers)


@pytest.fixture
def cfg(cfg: Settings) -> Settings:
    return cfg.model_copy(update={"emotion_enabled": True, "max_upload_bytes": 5_000_000})


def test_the_report_says_how_each_line_sounded_and_no_severity_changes(
        cfg: Settings, db: Database, client: TestClient) -> None:
    said = [("unknown", "I will break your legs tomorrow.", "en"), ("unknown", "Please, no.", "en")]
    call, _ = call_with(db, said)
    keep(cfg, db, call, recording([300, 700]))
    run(cfg, Scripted(THREATENS))
    before = reported(client, call).json()
    assert before["voice"]["state"] == "not_started" and before["voice"]["lines"] == []
    assert before["findings"][0]["voice"] is None
    listen(cfg, Ear())
    after = reported(client, call).json()
    assert after["voice"]["state"] == "done" and after["voice"]["model"] == "fake-ear"
    assert [(v["emotion"], v["flagged"], v["start_time"]) for v in after["voice"]["lines"]] == [
        ("anger", True, 0.0), ("fear", False, 4.0)]
    assert after["findings"][0]["voice"] == {"fit": "fits", "emotions": ["anger"]}
    for r in (before, after):  # everything but the voice is the same
        r.pop("voice")
        for f in r["findings"]:
            f.pop("voice")
    assert before == after
    [alert] = client.get("/v1/alerts", headers=SUP).json()["alerts"]
    opened = client.get(f"/v1/alerts/{alert['alertId']}", headers=SUP).json()
    assert opened["voice"] == {"fit": "fits", "emotions": ["anger"]}
    assert client.get(f"/v1/calls/{call}/analysis", headers=SUP).json()["voice"] == "done"


def test_a_threat_in_a_calm_voice_keeps_its_severity(
        cfg: Settings, db: Database, client: TestClient) -> None:
    levels = []
    for pitch in (300, 500):
        call, _ = call_with(db, [("unknown", "I will break your legs tomorrow.", "en")])
        keep(cfg, db, call, recording([pitch]))
        run(cfg, Scripted(THREATENS))
        listen(cfg, Ear())
        found = reported(client, call).json()
        levels.append((found["overall_risk"], found["findings"][0]["risk_severity"]))
        assert found["findings"][0]["voice"]["fit"] == ("fits" if pitch == 300 else "calm")
    assert levels[0] == levels[1]


def test_a_live_call_is_heard_from_both_sides_of_its_recording(cfg: Settings, db: Database) -> None:
    call, _ = call_with(db, [("inmate", "One.", "kn"), ("outside", "Two.", "kn")], source="live")
    keep(cfg, db, call, recording([300, 0], [0, 700]))
    listen(cfg, Ear())
    assert [x["emotion"] for x in row(db).lines.values()] == ["anger", "fear"]


def test_a_private_call_is_never_heard(cfg: Settings, db: Database) -> None:
    call, run_id = call_with(db, THREAT)
    query(db.owner, "ALTER TABLE calls DISABLE TRIGGER USER")
    query(db.owner, "UPDATE calls SET monitored=false WHERE id=:c", c=call)
    query(db.owner, "ALTER TABLE calls ENABLE TRIGGER USER")
    with pytest.raises(Exception, match="calls_private_no_audio"):  # it cannot even have a recording
        keep(cfg, db, call, recording([300] * len(THREAT)))
    query(db.owner, "ALTER TABLE calls ENABLE TRIGGER USER")
    ear = Ear()
    listen(cfg, ear)
    assert ear.heard == 0 and query(db.owner, "SELECT 1 FROM voice_emotions") == []
    with pytest.raises(Exception, match="row-level security"):
        query(db.worker, "INSERT INTO voice_emotions(transcript_id,prison_id) VALUES (:r,'prison-a')", r=run_id)


def test_another_prison_sees_nothing_and_the_api_cannot_write(
        cfg: Settings, db: Database, client: TestClient) -> None:
    call, _ = call_with(db, THREAT)
    keep(cfg, db, call, recording([300] * len(THREAT)))
    listen(cfg, Ear())
    assert reported(client, call, OTHER_PRISON).status_code == 404

    async def seen(prison: str) -> int:
        from sqlalchemy import text
        engine = make_app_engine(cfg.database_url, API_ROLE)
        try:
            async with engine.begin() as c:
                await c.execute(text("SELECT set_config('app.prison_id', :p, true)"), {"p": prison})
                return int(await c.scalar(text("SELECT count(*) FROM voice_emotions")) or 0)
        finally:
            await engine.dispose()

    assert [asyncio.run(seen(p)) for p in ("prison-a", "prison-b")] == [1, 0]
    for sql in ("UPDATE voice_emotions SET lines='{}'", "DELETE FROM voice_emotions"):
        with pytest.raises(Exception, match="permission denied"):
            query(db.api, sql)
    query(db.worker, "UPDATE voice_emotions SET lines='{}'")  # a finished row stays as it is
    assert row(db).lines


def test_a_passing_fault_is_tried_again_and_a_lasting_one_ends(cfg: Settings, db: Database) -> None:
    call, _ = call_with(db, THREAT)
    keep(cfg, db, call, recording([300] * len(THREAT)))

    def again() -> None:
        query(db.owner, "UPDATE voice_emotions SET next_attempt_at=now() WHERE status='queued'")

    listen(cfg, Ear(RuntimeError("x"), times=1))
    assert row(db)[:3] == ("queued", "error_RuntimeError", 1)
    again()
    listen(cfg, Ear())
    assert row(db)[:3] == ("done", None, 2)
    query(db.owner, "DELETE FROM voice_emotions")
    for _ in range(3):
        listen(cfg, Ear(RuntimeError("x"), times=99))
        again()
    assert row(db)[:3] == ("failed", "error_RuntimeError", 3)


@pytest.mark.parametrize("damage,code", [
    (lambda p: p.unlink(), "original_missing"),
    (lambda p: (p.chmod(0o600), p.write_bytes(p.read_bytes()[:-4] + b"abcd")), "original_hash_mismatch")])
def test_a_lost_or_changed_recording_is_reported_and_the_findings_stay(
        cfg: Settings, db: Database, client: TestClient, damage: Callable[[Path], Any],
        code: str) -> None:
    call, _ = call_with(db, THREAT)
    key = keep(cfg, db, call, recording([300] * len(THREAT)))
    damage(audio_store(cfg).path(key))
    listen(cfg, Ear())
    assert row(db)[:2] == ("failed", code)
    found = reported(client, call).json()
    assert (found["voice"]["state"], found["voice"]["error"], found["voice"]["lines"]) == ("failed", code, [])


def test_without_ffmpeg_the_call_waits_and_loses_no_attempt(cfg: Settings, db: Database) -> None:
    call, _ = call_with(db, THREAT)
    keep(cfg, db, call, recording([300] * len(THREAT)))
    worker = listen(cfg, Ear(), ffmpeg_path="/no/such/ffmpeg")
    assert worker.blocked and row(db)[:3] == ("queued", "no_tool", 0)


def test_a_call_left_by_a_dead_worker_is_taken_over(cfg: Settings, db: Database) -> None:
    call, _ = call_with(db, THREAT)
    keep(cfg, db, call, recording([300] * len(THREAT)))
    ear = Ear()
    query(db.owner, "INSERT INTO voice_emotions(transcript_id,prison_id,status,attempts,lease_owner,"
          "lease_until) SELECT id, prison_id, 'running', 1, 'dead', now() + interval '1 hour' FROM transcripts")
    listen(cfg, ear)
    assert ear.heard == 0  # it may still be at work
    query(db.owner, "UPDATE voice_emotions SET lease_until=now() - interval '1 second'")
    listen(cfg, ear)
    assert row(db)[:3] == ("done", None, 2) and row(db).lease_owner is None


def test_switched_off_or_without_a_recording_it_says_so(
        cfg: Settings, db: Database, client: TestClient) -> None:
    call, _ = call_with(db, THREAT)
    assert reported(client, call).json()["voice"]["state"] == "no_recording"
    client.app.state.settings = cfg.model_copy(update={"emotion_enabled": False})  # type: ignore[attr-defined]
    assert reported(client, call).json()["voice"]["state"] == "off"


def test_migration_0019_reverses() -> None:
    for scratch in make_database():
        command.upgrade(scratch.alembic(), "0018")
        call_with(scratch, [("inmate", "Synthetic.", "en")])
        before = query(scratch.owner, CATALOG)
        command.upgrade(scratch.alembic(), "0019")
        query(scratch.owner, "INSERT INTO voice_emotions(transcript_id,prison_id) "
              "SELECT id, prison_id FROM transcripts")
        with pytest.raises(Exception, match="voice_emotions_model"):
            query(scratch.owner, "UPDATE voice_emotions SET status='done', finished_at=now()")
        command.downgrade(scratch.alembic(), "0018")
        assert query(scratch.owner, CATALOG) == before
        assert query(scratch.owner, "SELECT count(*) FROM transcripts") == [(1,)]


# The model

def test_the_calibration_is_part_of_the_package_and_gives_probabilities() -> None:
    with np.load(CALIBRATION, allow_pickle=False) as c:
        assert c["weights"].shape == (len(CLASSES), 1024) and c["bias"].shape == (len(CLASSES),)
        p = calibrated(np.random.default_rng(0).normal(size=1024).astype(np.float32), c["weights"], c["bias"])
    assert p.sum() == pytest.approx(1) and (p >= 0).all()
    assert f'"{CALIBRATION.name}"' in (ROOT / "pyproject.toml").read_text()


def test_a_missing_or_changed_model_says_what_to_do(tmp_path: Path) -> None:
    with pytest.raises(ModelProblem, match="make_emotion_model"):
        load(tmp_path, 1)
    (tmp_path / "model.onnx").write_bytes(b"other")
    about = {"name": "m", "sha256": "0" * 64, "labels": [], "source_sha256": "x"}
    (tmp_path / "model.json").write_text(json.dumps(about))
    with pytest.raises(ModelProblem, match="not the file that was made"):
        load(tmp_path, 1)
    about["sha256"] = hashlib.sha256(b"other").hexdigest()
    (tmp_path / "model.json").write_text(json.dumps(about))
    with pytest.raises(ModelProblem, match="another version"):
        load(tmp_path, 1)


@pytest.mark.skipif(not (MODEL / "model.onnx").is_file(), reason="the emotion model was not made here")
def test_the_real_model_runs_and_names_nothing_in_noise() -> None:
    model = load(MODEL, 4)
    noise = np.random.default_rng(0).normal(0, 0.05, RATE * 3).astype(np.float32)
    p = model.listen(noise)
    assert p.shape == (2, len(CLASSES)) and p[1].sum() == pytest.approx(1) and p[0].sum() <= 1.001
    assert hear(model, noise, "kn").unsure == "mixed"
