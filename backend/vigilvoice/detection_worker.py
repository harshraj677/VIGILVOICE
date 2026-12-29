"""Module 3 worker: analyses final transcript lines of monitored calls.

    .venv\\Scripts\\python -m vigilvoice.detection_worker

Calls still going on have lanes of their own, so a long recording never holds up a live
alert. Every request to the provider is counted, retried at most DETECTION_MAX_ATTEMPTS
times and limited by DETECTION_DAILY_REQUESTS. A pause stops every lane at once. A reply
that fails the schema, or that the provider blocks, is never turned into a finding: the
window goes to a person instead. Nothing here acts on a finding.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from time import monotonic
from uuid import uuid4

from .config import Settings
from .db import WORKER_ROLE, make_app_engine, make_sessions, verify
from .detection import (Analysis, Classifier, GeminiClassifier, InvalidOutput, ProviderFailure,
                        Reply, check, detection_configured)
from .detection_store import FULL, KINDS, LIVE, Job, WorkerDetections
from .heartbeat import fault
from .provider import Refusals, explain

log = logging.getLogger(__name__)
RATE_WAIT_S = 30.0  # doubled for each rate limit in a row, up to RATE_MAX_S
RATE_MAX_S = 3600.0
OUTAGE_MAX_S = 300.0
LIVE_RETRY_S = 5.0  # at most, for a window of a call still going on
IN_A_ROW = 3  # failures of the service, or refused requests, before every lane pauses
IDLE_S = {LIVE: 0.5, FULL: 1.0}


class DetectionWorker:
    def __init__(self, cfg: Settings, store: WorkerDetections, classifier: Classifier,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 clock: Callable[[], float] = monotonic) -> None:
        self.cfg, self.store, self.classifier = cfg, store, classifier
        self.owner = f"detector-{uuid4().hex[:12]}"
        self.sleep, self.clock = sleep, clock
        self.blocked_until, self.blocked_kind = 0.0, ""
        self.over_budget = False
        self.rate_limits = self.transients = self.bad_requests = 0  # each in a row
        self.refusals = Refusals()
        self.scheduling = asyncio.Lock()  # so two lanes never queue the same talk twice

    @property
    def paused(self) -> bool:
        return self.clock() < self.blocked_until

    def block(self, kind: str, seconds: float) -> None:
        self.blocked_until, self.blocked_kind = self.clock() + seconds, kind
        if seconds == float("inf"):
            log.error("detection stopped until this worker is started again: %s", kind)
        else:
            log.warning("detection paused for %.0f s: %s", seconds, kind)

    def works(self) -> None:
        """The service answered, so whatever was counted against it is over."""
        self.rate_limits = self.transients = self.bad_requests = 0
        self.refusals.clear()
        fault("detection", None)

    async def run_once(self, kinds: Sequence[str] = KINDS) -> bool:
        """Queue what is due and run one job. False when there was nothing to run."""
        async with self.scheduling:
            await self.store.schedule(kinds)
        if self.paused:
            return False
        if await self.store.used_today() >= self.cfg.detection_daily_requests:
            if not self.over_budget:
                log.warning("detection stopped: the daily request limit is spent")
            self.over_budget = True
            return False
        self.over_budget = False
        job = await self.store.claim(self.owner, kinds)
        if job is None:
            return False
        await self.analyse(job)
        return True

    async def analyse(self, job: Job) -> None:
        window = await self.store.window(job)
        if not window.lines:
            await self.store.save(job, self.owner, Analysis(), Reply(""))
            return
        limit = self.cfg.detection_timeout_s + 5
        if job.kind == LIVE:
            limit = min(limit, self.cfg.detection_live_timeout_s)
        try:
            reply = await asyncio.wait_for(self.classifier.classify(window), limit)
        except ProviderFailure as e:
            await self._provider_failed(job, e)
            return
        except TimeoutError:
            await self._provider_failed(job, ProviderFailure("transient", "transient:timeout"))
            return
        self.works()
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
        await self.store.save(job, self.owner, analysis, reply)

    async def _provider_failed(self, job: Job, e: ProviderFailure) -> None:
        log.warning("job %s: provider failure %s", job.id, e.code)
        already = self.paused  # by another lane, for the same reason: not counted twice
        if e.kind == "rate":  # not billed: the attempt is given back, the wait grows
            wait = RATE_WAIT_S * 2 ** min(self.rate_limits, 10)
            if e.retry_s is not None:  # Google said when. The first time that is enough
                wait = max(wait, e.retry_s) if self.rate_limits else e.retry_s + 1
            wait = min(wait, RATE_MAX_S)
            if e.code.endswith(":day"):  # the day's allowance is spent: asking sooner is no use
                wait = RATE_MAX_S
            if not already:
                self.rate_limits += 1
                self.block("rate", wait)
            await self.store.failed(job, self.owner, e.code, retry_s=wait, refund=True)
        elif e.kind == "setup":  # the key, the project or the model. No window is to blame
            self._stopped_by(e.code, already)
            await self.store.failed(job, self.owner, e.code, retry_s=1, refund=True)
        elif e.kind == "blocked":  # the provider would not read it: a person must
            await self.store.failed(job, self.owner, e.code, retry_s=None, review=True)
        elif e.kind == "refused":
            await self.store.failed(job, self.owner, e.code, retry_s=None)
            self.bad_requests += 1
            if self.bad_requests >= IN_A_ROW:  # not this window: every request is refused
                self._stopped_by(e.code, already)
        else:
            base = self.cfg.detection_retry_s
            if job.kind == LIVE:
                base = min(base, LIVE_RETRY_S)
            self.transients += 1
            if self.transients >= IN_A_ROW and not already:  # an outage: not one try per window
                self.block("transient", min(
                    self.cfg.detection_retry_s * 2 ** min(self.transients - IN_A_ROW, 10),
                    OUTAGE_MAX_S))
            await self.store.failed(job, self.owner, e.code, retry_s=base * job.attempts)

    def _stopped_by(self, code: str, already: bool) -> None:
        if already:
            return
        fault("detection", code)
        log.error("%s", explain(code))
        self.block("setup", self.refusals.next_wait())

    async def run(self, stop: asyncio.Event) -> None:
        await asyncio.gather(*(self._lane(stop, LIVE)
                               for _ in range(self.cfg.detection_live_lanes)),
                             self._lane(stop, FULL))

    async def _lane(self, stop: asyncio.Event, kind: str) -> None:
        while not stop.is_set():
            try:
                busy = await self.run_once((kind,))
            except Exception:
                log.exception("detection step failed")
                busy = False
            if not busy:
                await self.sleep(IDLE_S[kind])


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
    from .translation import GeminiTranslator
    from .translation_store import TranslationLane, WorkerTranslations  # it needs this module

    sessions, stop = make_sessions(engine), asyncio.Event()
    worker = DetectionWorker(cfg, WorkerDetections(sessions, cfg, classifier), classifier)
    lanes = [worker.run(stop)]
    if cfg.translation_enabled:  # reports in Kannada, when an officer asks for one
        lanes.append(TranslationLane(cfg, WorkerTranslations(sessions, cfg), GeminiTranslator(cfg),
                                     worker).run(stop))
    try:
        await asyncio.gather(*lanes)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
