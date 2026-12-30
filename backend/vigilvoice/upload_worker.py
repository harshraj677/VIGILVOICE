"""Process uploaded recordings: python -m vigilvoice.upload_worker [--once]

Checks and prepares each recording, then transcribes it part by part with the provider
chosen in the settings (providers.py). Every paid request is counted in the database before it
is made. While the setup is at fault (no provider, a refused key, an unknown model, no ffmpeg)
calls stay queued, System health and the call's page say why, and the worker goes on running:
it looks again a few times, further and further apart.
"""

import argparse
import asyncio
import logging
import tempfile
from collections.abc import Awaitable, Callable
from datetime import timedelta
from pathlib import Path
from typing import Literal
from uuid import UUID

from .assembly import check_words
from .config import Settings
from .db import WORKER_ROLE, make_app_engine, make_sessions, verify
from .heartbeat import fault, set_problem
from .models import Transcript
from .processing import (AudioDecodeError, Part, ToolMissing, convert, cut, find_silences,
                         plan_parts)
from .provider import Refusals, explain, named
from .queue import Job, JobQueue, make_queue
from .records import WAITING, CallRecord, WorkerCalls
from .providers import make_file_transcribers
from .recording_crypto import Damaged, KeyProblem
from .storage import LocalAudioStore, audio_store
from .transcribe import (InvalidResponse, RateLimited, RejectedAudio, ServiceUnavailable,
                         Transcriber, TranscriberNotConfigured, TransientError)
from .transcripts import OPEN, Limits, WorkerTranscripts
from .upload import sniff

log = logging.getLogger("vigilvoice.upload_worker")
# blocked: no call can be transcribed until someone fixes the setup.
# waiting: a retry time, another worker or the daily limit. Looked at again later.
Outcome = Literal["done", "failed", "blocked", "waiting", "skipped"]
POLL_S = 10
RATE_MAX_S = 3600.0
IDLE_BLOCKED_S = 3600.0
FALLBACK_FROM = 3  # the attempt at a part from which the other provider is asked
TEMP_PREFIX = "vigilvoice-work-"  # worker copies; cleanup.py removes any left by a crash


class StopPass(Exception):
    """Do not start any other call now."""

    def __init__(self, outcome: Outcome) -> None:
        super().__init__(outcome)
        self.outcome: Outcome = outcome


class Worker:
    def __init__(self, cfg: Settings, store: LocalAudioStore, calls: WorkerCalls,
                 queue: JobQueue, transcriber: Transcriber,
                 transcripts: WorkerTranscripts, fallback: Transcriber | None = None) -> None:
        self.cfg, self.store, self.calls = cfg, store, calls
        self.queue, self.transcriber, self.transcripts = queue, transcriber, transcripts
        self.fallback = fallback
        self.refused = False  # the first provider refused us in this pass
        self.pause_s = 0.0  # set when the provider asks us to slow down
        self.rate_limits = 0  # in a row
        self.problem: str | None = None  # why the last pass was blocked, for heartbeat.py
        self.cause = ""  # the same as a code of provider.py, for System health

    async def _convert(self, record: CallRecord, folder: str) -> tuple[Path, float]:
        cfg = self.cfg
        if record.audio_key is None:
            raise AudioDecodeError("original_missing")
        try:
            source = await asyncio.to_thread(self.store.readable, record.audio_key, Path(folder))
            actual = await asyncio.to_thread(self.store.sha256, record.audio_key)
        except FileNotFoundError:
            raise AudioDecodeError("original_missing") from None
        except Damaged:
            raise AudioDecodeError("original_hash_mismatch") from None
        except KeyProblem as e:  # nothing is wrong with the recording
            log.error("%s", e)
            self.problem = self.cause = "no_recording_key"
            raise StopPass("blocked") from None
        if actual != record.audio_sha256:
            raise AudioDecodeError("original_hash_mismatch")
        with source.open("rb") as f:
            kind = sniff(f.read(16))
        if kind is None:
            raise AudioDecodeError("unsupported_format")
        wav = Path(folder) / "audio.wav"
        duration = await convert(cfg.ffmpeg_path, source, kind, wav, cfg.ffmpeg_timeout_s)
        return wav, duration

    async def _plan(self, wav: Path, duration: float) -> list[tuple[int, int]]:
        cfg = self.cfg
        silences = (await find_silences(cfg.ffmpeg_path, wav, cfg.ffmpeg_timeout_s)
                    if duration > cfg.split_seconds else [])
        parts = plan_parts(duration, silences, cfg.split_seconds, cfg.overlap_seconds)
        return [(round(p.start_s * 1000), max(round(p.end_s * 1000), round(p.start_s * 1000) + 1))
                for p in parts]

    async def _send(self, run: Transcript, index: int, audio: Path, length_ms: int) -> None:
        """One paid request. Whatever happens, the attempt is already counted."""
        claim = await self.transcripts.claim(run, index)
        if claim is None:
            return
        attempt, limits = claim.attempt, self.transcripts.limits
        transcriber = self.transcriber
        if self.fallback and (self.refused or attempt >= FALLBACK_FROM):
            transcriber = self.fallback

        async def failed(code: str, retry: bool) -> None:
            log.warning("call %s part %d attempt %d: %s", run.call_id, index, attempt, code)
            await self.transcripts.part_failed(run.id, index, attempt, code, retry)

        try:
            result = await asyncio.wait_for(transcriber.transcribe(audio),
                                            self.cfg.transcription_timeout_s)
            check_words(result.words, length_ms)
        except (ServiceUnavailable, TranscriberNotConfigured) as e:
            self.cause = (named(str(e), transcriber.provider) if isinstance(e, ServiceUnavailable)
                          else "no_transcriber")
            log.error("the transcription service refused the request: %s", explain(self.cause))
            await self.transcripts.release(run.id, index, attempt)
            if self.fallback and transcriber is self.transcriber:
                log.warning("asking %s instead", self.fallback.provider)
                self.refused = True
                return await self._send(run, index, audio, length_ms)
            self.problem = "service_refused"
            raise StopPass("blocked") from None
        except RateLimited as e:
            # The first wait is the one asked for. After that it doubles, up to an hour.
            self.pause_s = min(max(e.retry_after_s, limits.retry_base_s) * 2 ** min(
                self.rate_limits, 10), RATE_MAX_S)
            self.rate_limits += 1
            log.warning("rate limited: every call waits %.0f s", self.pause_s)
            await self.transcripts.release(run.id, index, attempt, "rate_limited",
                                           timedelta(seconds=self.pause_s))
            raise StopPass("waiting") from None
        except InvalidResponse:
            await failed("invalid_response", claim.previous_error != "invalid_response")
        except RejectedAudio:
            await failed("rejected_audio", False)
        except TransientError:
            await failed("transient", True)
        except TimeoutError:
            await failed("timeout", True)
        except Exception as e:  # the type only: a message may quote content
            await failed(f"error_{type(e).__name__}"[:60], True)
        else:
            self.rate_limits, self.problem, self.cause = 0, None, ""
            await self.transcripts.succeeded(run.id, index, attempt, result,
                                             transcriber.provider, transcriber.model_name)

    async def _transcribe(self, record: CallRecord, run: Transcript) -> Outcome:
        """Make whatever requests are due. Convert the audio only if one is."""
        await self.transcripts.fail_exhausted(run.id)
        parts = await self.transcripts.parts(run.id)
        if not parts or any(p.status in ("pending", "sending") for p in parts):
            if parts and not await self.transcripts.can_send(parts):
                return "waiting"
            await self.calls.set_waiting(record.id, "transcribing")
            with tempfile.TemporaryDirectory(prefix=TEMP_PREFIX) as folder:  # copies are removed afterwards
                wav, duration = await self._convert(record, folder)
                if not parts:
                    parts = await self.transcripts.add_parts(
                        run.id, max(round(duration * 1000), 1), await self._plan(wav, duration))
                    log.info("call %s prepared: %.1f s, %d part(s)", record.id, duration,
                             len(parts))
                for p in parts:
                    if p.status not in ("pending", "sending"):
                        continue
                    audio = wav
                    if len(parts) > 1:
                        audio = Path(folder) / f"part{p.part_index}.wav"
                        await cut(self.cfg.ffmpeg_path, wav,
                                  Part(p.start_time_ms / 1000, p.end_time_ms / 1000), audio,
                                  self.cfg.ffmpeg_timeout_s)
                    await self._send(run, p.part_index, audio, p.end_time_ms - p.start_time_ms)
        status = await self.transcripts.finish(run.id, record.id)
        if status is None:
            return "waiting"
        return "failed" if status == "failed" else "done"

    async def _process(self, record: CallRecord) -> Outcome:
        if not self.transcriber.ready:  # still check the file, so a bad one is reported
            await self.calls.set_waiting(record.id, "transcribing")
            with tempfile.TemporaryDirectory(prefix=TEMP_PREFIX) as folder:
                await self._convert(record, folder)
            await self.calls.set_waiting(record.id, "queued")
            log.warning("call %s waits: transcription is not connected", record.id)
            self.problem, self.cause = "transcription_off", "no_transcriber"
            return "blocked"
        run = await self.transcripts.open_or_latest(
            record.id, record.prison_id, self.transcriber.provider, self.transcriber.model_name,
            record.reprocess_requested_at)
        if run.status not in OPEN:  # its attempts are spent, or its result is saved
            await self.transcripts.restore_call(run)
            return "skipped"
        if await self.transcripts.waiting(run):
            return "waiting"
        try:
            return await self._transcribe(record, run)
        except (StopPass, ToolMissing, AudioDecodeError):
            raise
        except Exception:
            log.exception("call %s stopped unexpectedly", record.id)
            if await self.transcripts.run_failed(run.id):
                await self.transcripts.give_up(run.id, record.id, "processing_error")
                return "failed"
            return "waiting"

    async def handle(self, job: Job) -> Outcome:
        record = await self.calls.get(UUID(job.call_id))
        if record is None:
            log.warning("job %s has no call record", job.id)
            await self.queue.confirm(job)
            return "skipped"
        if record.status not in WAITING:
            await self.queue.confirm(job)
            return "skipped"
        try:
            outcome = await self._process(record)
        except StopPass as stop:
            if stop.outcome == "blocked":
                await self.calls.set_waiting(record.id, "queued")
            raise
        except ToolMissing as e:
            log.error("%s", e)
            await self.calls.set_waiting(record.id, "queued")
            self.problem, self.cause = "ffmpeg_missing", "no_tool"
            raise StopPass("blocked") from None
        except AudioDecodeError as e:
            log.error("call %s failed: %s", record.id, e)
            reason = str(e) if str(e).startswith(("original_", "unsupported_")) else "unreadable_audio"
            await self.calls.fail(record.id, reason)
            await self.queue.confirm(job)
            return "failed"
        if outcome in ("done", "failed", "skipped"):
            await self.queue.confirm(job)  # others stay, to be looked at later
        return outcome

    async def requeue_waiting(self) -> None:
        """A waiting call can be left with no job by a crash or a lost job file.

        Only for the file queue at start-up, when no other worker is running.
        """
        waiting = {job.call_id for job in await self.queue.take()}
        for call_id in await self.calls.waiting_uploads():
            if str(call_id) not in waiting:
                await self.queue.put(str(call_id))

    async def run_once(self) -> list[Outcome]:
        outcomes: list[Outcome] = []
        for job in await self.queue.take():
            try:
                outcomes.append(await self.handle(job))
            except StopPass as stop:
                outcomes.append(stop.outcome)
                break
            except Exception:
                log.exception("job %s stopped, left for retry", job.id)
        return outcomes


def limits(cfg: Settings) -> Limits:
    return Limits(cfg.transcription_max_attempts, cfg.transcription_retry_s,
                  cfg.transcription_lease_s, round(cfg.daily_audio_minutes * 60_000))


async def run(worker: Worker, once: bool,
              sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> int:
    """Return the exit code of a single pass. Otherwise it goes on, also while blocked: a
    worker that ends would take the rest of the application with it."""
    refusals = Refusals()
    while True:
        worker.pause_s, worker.problem, worker.refused, worker.cause = 0, None, False, ""
        outcomes = await worker.run_once()
        # Work that went through shows that an earlier problem is over. An empty pass does not.
        if worker.problem or outcomes:
            set_problem(worker.cfg.state_path, "upload", worker.problem)
        if "blocked" in outcomes:
            wait = refusals.next_wait()
            log.error("transcription cannot run. %s", explain(worker.cause))
            if once:
                return 1
            fault("upload", worker.cause or "blocked")
            if wait == float("inf"):
                log.error("no more requests are made until this worker is started again")
                while True:  # still alive: the heartbeat goes on, with the fault
                    await sleep(IDLE_BLOCKED_S)
            await sleep(wait)
            continue
        if outcomes and not worker.cause and {"done", "failed"} & set(outcomes):
            refusals.clear()
            fault("upload", None)
        if once:
            log.info("outcomes: %s", outcomes)
            return 0
        await sleep(max(POLL_S, worker.pause_s))


async def main(once: bool) -> int:
    cfg = Settings()
    if cfg.transcription_timeout_s >= cfg.transcription_lease_s:
        raise SystemExit("TRANSCRIPTION_TIMEOUT_S must be shorter than TRANSCRIPTION_LEASE_S.")
    engine = make_app_engine(cfg.worker_database_url, WORKER_ROLE)
    await verify(engine)
    sessions = make_sessions(engine)
    first, *others = make_file_transcribers(cfg)
    log.info("transcription of recordings: %s",
             ", then ".join(t.model_name for t in (first, *others)))
    worker = Worker(cfg, audio_store(cfg), WorkerCalls(sessions),
                    make_queue(cfg.redis_url, cfg.state_path), first,
                    WorkerTranscripts(sessions, limits(cfg)), others[0] if others else None)
    if not cfg.redis_url:
        await worker.requeue_waiting()
    try:
        return await run(worker, once)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="handle waiting jobs, then exit")
    raise SystemExit(asyncio.run(main(parser.parse_args().once)))
