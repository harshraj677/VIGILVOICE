"""Module 3 worker: analyses final transcript lines of monitored calls.

    .venv\\Scripts\\python -m vigilvoice.detection_worker

Runs one job at a time. Every request to the provider is counted, retried at most
DETECTION_MAX_ATTEMPTS times and limited by DETECTION_DAILY_REQUESTS. A reply
that fails the schema, or that the provider blocks, is never turned into a
finding: the window goes to a person instead. Nothing here acts on a finding.

With a second provider (AI_FALLBACK_PROVIDER), a request that failed is made again to the
other one. It is the job's next attempt, so it is counted and limited like any other.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from time import monotonic
from uuid import uuid4

from .code_words import Match, find
from .config import Settings
from .db import WORKER_ROLE, make_app_engine, make_sessions, verify
from .detection import (Analysis, Classifier, InvalidOutput, ProviderFailure, Reply, Window,
                        check)
from .detection_store import Job, WorkerDetections
from .providers import make_classifiers

log = logging.getLogger(__name__)
RATE_WAIT_S = 30.0  # doubled for each rate limit in a row, up to RATE_MAX_S
RATE_MAX_S = 3600.0
AUTH_WAIT_S = 600.0


@dataclass
class Seat:
    """One provider, and whether it is paused."""

    classifier: Classifier
    blocked_until: float = 0.0
    blocked_kind: str = ""
    rate_limits: int = 0  # in a row


class DetectionWorker:
    def __init__(self, cfg: Settings, store: WorkerDetections, classifier: Classifier,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 clock: Callable[[], float] = monotonic,
                 fallback: Classifier | None = None) -> None:
        self.cfg, self.store, self.classifier = cfg, store, classifier
        self.owner = f"detector-{uuid4().hex[:12]}"
        self.sleep, self.clock = sleep, clock
        self.matched_until = 0  # the last job compared with the code words, since the start
        self.seats = [Seat(classifier), *([Seat(fallback)] if fallback else [])]
        self.over_budget = False

    @property
    def blocked_kind(self) -> str:
        return self.seats[0].blocked_kind

    def block(self, seat: Seat, kind: str, seconds: float) -> None:
        seat.blocked_until, seat.blocked_kind = self.clock() + seconds, kind
        log.warning("detection with %s paused for %.0f s: %s", seat.classifier.provider,
                    seconds, kind)

    def free(self) -> list[Seat]:
        return [x for x in self.seats if self.clock() >= x.blocked_until]

    def seat_for(self, job: Job) -> Seat:
        """The first provider, unless it is paused or failed at this job last time. A quote
        it miscopied is its own to correct: the other might file the same words under another
        category, which would be a second finding."""
        free = self.free() or self.seats
        failed = job.error_code not in (None, "quote_not_found") and job.attempts % 2 == 0
        return free[-1] if failed else free[0]

    async def run_once(self) -> bool:
        """Queue what is due and run one job. False when there was nothing to run."""
        await self.store.schedule()
        await self.match_code_words()
        if not self.free():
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

    async def _said(self, job: Job) -> tuple[Window, list[Match]]:
        window = await self.store.window(job)
        words = await self.store.code_words(job.prison_id)
        return window, find(words, ((x.segment_id, x.text) for x in window.lines))

    async def match_code_words(self) -> None:
        """Before any provider is asked, so that a match does not wait for one or depend on it."""
        for job in await self.store.unmatched(self.matched_until):
            self.matched_until = job.id
            try:
                window, matches = await self._said(job)
                if matches:
                    await self.store.matched(job, window, matches)
            except Exception:  # the AI still looks; the job for the whole call compares again
                log.exception("job %s: its lines were not compared with the code words", job.id)

    async def analyse(self, job: Job) -> None:
        window, matches = await self._said(job)
        if matches:  # again, in case another worker made this job: a repeat adds nothing
            await self.store.matched(job, window, matches)
        window = replace(window, code_words=tuple(
            (m.segment_id, m.quote, m.entry.meaning) for m in matches))
        if not window.lines:
            await self.store.save(job, self.owner, Analysis(), Reply(""))
            return
        seat = self.seat_for(job)
        try:
            reply = await asyncio.wait_for(seat.classifier.classify(window),
                                           self.cfg.detection_timeout_s + 5)
        except ProviderFailure as e:
            await self._provider_failed(job, seat, e)
            return
        except TimeoutError:
            await self._provider_failed(job, seat,
                                        ProviderFailure("transient", "transient:timeout"))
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
        seat.rate_limits = 0
        # The model sometimes miscopies a word, above all in Kannada. The quote is still
        # refused; the window is asked about again, so that a real finding is not lost.
        again = analysis.rejected > 0 and job.attempts < self.cfg.detection_max_attempts
        await self.store.save(job, self.owner, analysis, reply, again=again,
                              by=seat.classifier)

    def _last(self, job: Job) -> bool:
        return job.attempts >= self.cfg.detection_max_attempts

    async def _provider_failed(self, job: Job, seat: Seat, e: ProviderFailure) -> None:
        log.warning("job %s: %s failed: %s", job.id, seat.classifier.provider, e.code)
        wait = 0.0
        if e.kind == "rate":
            wait = min(RATE_WAIT_S * 2 ** seat.rate_limits, RATE_MAX_S)
            seat.rate_limits += 1
            self.block(seat, "rate", wait)
        elif e.kind == "auth":
            wait = AUTH_WAIT_S
            self.block(seat, "auth", wait)
        # The other provider can be asked at once, if this job's next attempt goes to it.
        other = any(x is not seat for x in self.free())
        if e.kind == "rate":  # not billed: the attempt is given back, the wait grows
            await self.store.failed(job, self.owner, e.code, retry_s=0 if other else wait,
                                    refund=True)
        elif e.kind == "auth" or (
                other and seat is self.seats[0] and job.attempts % 2 == 1):
            await self.store.failed(job, self.owner, e.code, retry_s=0 if other else wait,
                                    review=e.kind == "blocked" and self._last(job))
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
    classifiers = make_classifiers(cfg)
    if not classifiers:
        raise SystemExit("Set DETECTION_ENABLED=true and the key of the provider chosen "
                         "(DETECTION_PROVIDER or AI_PROVIDER) to run detection.")
    engine = make_app_engine(cfg.worker_database_url, WORKER_ROLE)
    await verify(engine)
    log.warning("detection: %s. Synthetic or acted transcripts only. Findings are for a "
                "person to review, never proof", ", then ".join(
                    f"{c.model_name}, prompt {c.prompt_version}" for c in classifiers))
    try:
        await DetectionWorker(cfg, WorkerDetections(make_sessions(engine), cfg, classifiers[0]),
                              classifiers[0], fallback=classifiers[1] if classifiers[1:]
                              else None).run(asyncio.Event())
    finally:
        await engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
