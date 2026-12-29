"""Module 3 worker: analyses final transcript lines of monitored calls.

    .venv\\Scripts\\python -m vigilvoice.detection_worker

Runs one job at a time. Every request to the provider is counted, retried at most
DETECTION_MAX_ATTEMPTS times and limited by DETECTION_DAILY_REQUESTS. A reply
that fails the schema, or that the provider blocks, is never turned into a
finding: the window goes to a person instead. Nothing here acts on a finding.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from time import monotonic
from uuid import uuid4

from .config import Settings
from .db import WORKER_ROLE, make_app_engine, make_sessions, verify
from .detection import (Analysis, Classifier, GeminiClassifier, InvalidOutput, ProviderFailure,
                        Reply, check, detection_configured)
from .detection_store import Job, WorkerDetections

log = logging.getLogger(__name__)
RATE_WAIT_S = 30.0  # doubled for each rate limit in a row, up to RATE_MAX_S
RATE_MAX_S = 3600.0
AUTH_WAIT_S = 600.0


class DetectionWorker:
    def __init__(self, cfg: Settings, store: WorkerDetections, classifier: Classifier,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 clock: Callable[[], float] = monotonic) -> None:
        self.cfg, self.store, self.classifier = cfg, store, classifier
        self.owner = f"detector-{uuid4().hex[:12]}"
        self.sleep, self.clock = sleep, clock
        self.blocked_until, self.blocked_kind = 0.0, ""
        self.over_budget = False
        self.rate_limits = 0  # in a row

    def block(self, kind: str, seconds: float) -> None:
        self.blocked_until, self.blocked_kind = self.clock() + seconds, kind
        log.warning("detection paused for %.0f s: %s", seconds, kind)

    async def run_once(self) -> bool:
        """Queue what is due and run one job. False when there was nothing to run."""
        await self.store.schedule()
        if self.clock() < self.blocked_until:
            return False
        if await self.store.used_today() >= self.cfg.detection_daily_requests:
            if not self.over_budget:
                log.warning("detection stopped: the daily request limit is spent")
            self.over_budget = True
            return False
        self.over_budget = False
        job = await self.store.claim(self.owner)
        if job is None:
            return False
        await self.analyse(job)
        return True

    async def analyse(self, job: Job) -> None:
        window = await self.store.window(job)
        if not window.lines:
            await self.store.save(job, self.owner, Analysis(), Reply(""))
            return
        try:
            reply = await asyncio.wait_for(self.classifier.classify(window),
                                           self.cfg.detection_timeout_s + 5)
        except ProviderFailure as e:
            await self._provider_failed(job, e)
            return
        except TimeoutError:
            await self._provider_failed(job, ProviderFailure("transient", "transient:timeout"))
            return
        try:
            analysis = check(window, reply)
        except InvalidOutput:
            log.warning("job %s: the reply did not match the schema", job.id)
            await self.store.failed(job, self.owner, "invalid_output",
                                    retry_s=self.cfg.detection_retry_s, invalid=True)
            return
        if analysis.rejected:
            log.warning("job %s: %d findings dropped, quotes not found", job.id,
                        analysis.rejected)
        self.rate_limits = 0
        await self.store.save(job, self.owner, analysis, reply)

    async def _provider_failed(self, job: Job, e: ProviderFailure) -> None:
        log.warning("job %s: provider failure %s", job.id, e.code)
        if e.kind == "rate":  # not billed: the attempt is given back, the wait grows
            wait = min(RATE_WAIT_S * 2 ** self.rate_limits, RATE_MAX_S)
            if e.code.endswith(":day"):  # the day's allowance is spent: asking sooner is no use
                wait = RATE_MAX_S
            self.rate_limits += 1
            self.block("rate", wait)
            await self.store.failed(job, self.owner, e.code, retry_s=wait, refund=True)
        elif e.kind == "auth":
            self.block("auth", AUTH_WAIT_S)
            await self.store.failed(job, self.owner, e.code, retry_s=AUTH_WAIT_S)
        elif e.kind == "blocked":  # the provider would not read it: a person must
            await self.store.failed(job, self.owner, e.code, retry_s=None, review=True)
        elif e.kind == "refused":
            await self.store.failed(job, self.owner, e.code, retry_s=None)
        else:
            await self.store.failed(job, self.owner, e.code,
                                    retry_s=self.cfg.detection_retry_s * job.attempts)

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                busy = await self.run_once()
            except Exception:
                log.exception("detection step failed")
                busy = False
            if not busy:
                await self.sleep(1.0)


async def main() -> None:
    cfg = Settings()
    if not detection_configured(cfg):
        raise SystemExit("Set GEMINI_API_KEY and DETECTION_ENABLED=true to run detection.")
    engine = make_app_engine(cfg.worker_database_url, WORKER_ROLE)
    await verify(engine)
    classifier = GeminiClassifier(cfg)
    log.warning("detection: %s, prompt %s. Synthetic or acted transcripts only. Findings "
                "are for a person to review, never proof", classifier.model_name,
                classifier.prompt_version)
    try:
        await DetectionWorker(cfg, WorkerDetections(make_sessions(engine), cfg, classifier),
                              classifier).run(asyncio.Event())
    finally:
        await engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
