import asyncio
import io
import math
import struct
import subprocess
import wave
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import imageio_ffmpeg
import pytest
from conftest import Database, query
from fakeredis import FakeAsyncRedis

from vigilvoice.config import Settings
from vigilvoice.processing import Part, plan_parts
from vigilvoice.queue import FileJobQueue, Job, RedisJobQueue
from vigilvoice.db import make_engine, make_sessions
from vigilvoice.records import ApiCalls, CallRecord, WorkerCalls
from vigilvoice.storage import LocalAudioStore
from vigilvoice.transcribe import PendingTranscriber, Transcriber, Transcription
from vigilvoice.transcripts import WorkerTranscripts
from vigilvoice.upload import sniff
from vigilvoice.upload_worker import Worker, limits

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()  # a real ffmpeg, installed for tests


def tone_wav(pattern: list[tuple[float, bool]], channels: int = 2) -> bytes:
    """Stretches of (seconds, is_tone) at 8 kHz."""
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(channels)
        f.setsampwidth(2)
        f.setframerate(8000)
        for seconds, loud in pattern:
            for i in range(int(seconds * 8000)):
                v = int(8000 * math.sin(i / 3)) if loud else 0
                f.writeframes(struct.pack("<h", v) * channels)
    return out.getvalue()


def test_plan_parts() -> None:
    assert plan_parts(10, [], 840, 5) == [Part(0, 10)]
    assert plan_parts(250, [20, 90, 170], 100, 5) == [Part(0, 90), Part(85, 170), Part(165, 250)]
    hard = plan_parts(250, [], 100, 5)
    assert hard == [Part(0, 100), Part(95, 195), Part(190, 250)]
    assert all(p.end_s - p.start_s <= 100 for p in hard)
    with pytest.raises(ValueError):
        plan_parts(100, [], 10, 5)


class Recorder:
    """Test double: notes what it was given. Not a transcription."""

    provider, model_name, ready = "test", "recorder", True

    def __init__(self) -> None:
        self.seen: list[tuple[int, int, float]] = []

    async def transcribe(self, wav: Path) -> Transcription:
        with wave.open(str(wav)) as f:
            self.seen.append((f.getframerate(), f.getnchannels(),
                              f.getnframes() / f.getframerate()))
        return Transcription(words=[])


def run_worker(cfg: Settings, audio: bytes, transcriber: Transcriber,
               ffmpeg: str = FFMPEG) -> tuple[str, str, int]:
    cfg = cfg.model_copy(update={"ffmpeg_path": ffmpeg, "split_seconds": 4.0,
                                 "overlap_seconds": 0.5})

    async def go() -> tuple[str, str, int]:
        api, worker = make_engine(cfg.database_url), make_engine(cfg.worker_database_url)
        store = LocalAudioStore(cfg.audio_storage_path, stop_percent=101)
        calls, queue = WorkerCalls(make_sessions(worker)), FileJobQueue(cfg.state_path)
        call_id = uuid4()
        key, digest = await store.save_original(call_id, io.BytesIO(audio), len(audio))
        await ApiCalls(make_sessions(api)).create(CallRecord(
            id=call_id, prison_id="prison-a", authority_ref="o",
            started_at=datetime.now(UTC), audio_key=key, audio_sha256=digest), "tester")
        await queue.put(str(call_id))
        [outcome] = await Worker(cfg, store, calls, queue, transcriber,
                                 WorkerTranscripts(make_sessions(worker), limits(cfg))).run_once()
        record = await calls.get(call_id)
        assert record is not None and store.sha256(key) == digest  # original untouched
        assert (record.status == "failed") == (record.failed_at is not None)
        remaining = len(await queue.take())
        await api.dispose()
        await worker.dispose()
        return outcome, record.status, remaining

    return asyncio.run(go())


def test_converts_and_splits_at_a_pause(cfg: Settings) -> None:
    recorder = Recorder()
    audio = tone_wav([(3, True), (1, False), (3, True)])
    assert run_worker(cfg, audio, recorder) == ("done", "analysing", 0)
    assert [(rate, ch) for rate, ch, _ in recorder.seen] == [(16000, 1)] * 2
    first, second = (s for _, _, s in recorder.seen)
    assert first == pytest.approx(3.5, abs=0.2)  # the middle of the pause
    assert second == pytest.approx(4.0, abs=0.2)


def test_without_gemini_nothing_is_marked_done(cfg: Settings) -> None:
    assert run_worker(cfg, tone_wav([(1, True)]), PendingTranscriber()) == ("blocked", "queued", 1)


def test_missing_ffmpeg_does_not_fail_the_call(cfg: Settings) -> None:
    result = run_worker(cfg, tone_wav([(1, True)]), Recorder(), ffmpeg="no-such-ffmpeg")
    assert result == ("blocked", "queued", 1)


def test_damaged_file_is_failed(cfg: Settings, db: Database) -> None:
    damaged = b"RIFF\x24\x00\x00\x00WAVE" + b"garbage" * 20
    assert run_worker(cfg, damaged, Recorder()) == ("failed", "failed", 0)
    [row] = query(db.owner, "SELECT failure_reason, failed_at FROM calls")
    assert row.failure_reason == "unreadable_audio" and row.failed_at is not None
    [entry] = query(db.owner, "SELECT actor, detail FROM audit_log WHERE action='processing_failed'")
    assert entry.actor == "system:upload-worker" and entry.detail == {"reason": "unreadable_audio"}


def test_worker_requeues_a_queued_call_with_no_job(cfg: Settings, db: Database) -> None:
    query(db.owner, "INSERT INTO calls(source,prison_id,authority_ref,monitored,started_at,status)"
          " VALUES ('upload','prison-b','o',true,now(),'queued')")

    async def go() -> int:
        engine = make_engine(cfg.worker_database_url)
        queue = FileJobQueue(cfg.state_path)
        worker = Worker(cfg, LocalAudioStore(cfg.audio_storage_path),
                        WorkerCalls(make_sessions(engine)), queue, PendingTranscriber(),
                        WorkerTranscripts(make_sessions(engine), limits(cfg)))
        await worker.requeue_waiting()
        await worker.requeue_waiting()
        await engine.dispose()
        return len(await queue.take())

    assert asyncio.run(go()) == 1


def test_redis_queue_keeps_a_job_until_confirmed() -> None:
    async def go() -> None:
        redis = FakeAsyncRedis(decode_responses=True)
        queue = RedisJobQueue(redis)
        await queue.put("call-1")
        [job] = await queue.take()
        assert job.call_id == "call-1"
        assert (await redis.xpending("jobs:upload", "upload-workers"))["pending"] == 1
        await queue.confirm(Job(job.id, job.call_id))
        assert (await redis.xpending("jobs:upload", "upload-workers"))["pending"] == 0

    asyncio.run(go())


@pytest.mark.parametrize("name", ["call.mp3", "call.m4a", "call.ogg"])
def test_each_format_is_recognised_and_converted(cfg: Settings, tmp_path: Path, name: str) -> None:
    source, target = tmp_path / "source.wav", tmp_path / name
    source.write_bytes(tone_wav([(2, True)]))
    subprocess.run([FFMPEG, "-nostdin", "-loglevel", "error", "-i", str(source), str(target)],
                   check=True, timeout=60)
    assert sniff(target.read_bytes()[:16]) == name.rsplit(".", 1)[1]
    recorder = Recorder()
    assert run_worker(cfg, target.read_bytes(), recorder)[0] == "done"
    [(rate, channels, seconds)] = recorder.seen
    assert (rate, channels) == (16000, 1) and seconds == pytest.approx(2.0, abs=0.2)
