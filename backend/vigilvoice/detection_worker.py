"""Module 3 worker: analyses final transcript lines of monitored calls.

    .venv\\Scripts\\python -m vigilvoice.detection_worker

Calls still going on have lanes of their own, so a long recording never holds up a live
alert. Every request to the provider is counted, retried at most DETECTION_MAX_ATTEMPTS
times and limited by DETECTION_DAILY_REQUESTS. A pause stops every lane at once. A reply
that fails the schema, or that the provider blocks, is never turned into a finding: the
window goes to a person instead. Nothing here acts on a finding.

With a second provider (AI_FALLBACK_PROVIDER), a request that failed is made again to the
other one. It is the job's next attempt, so it is counted and limited like any other.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from time import monotonic
from uuid import uuid4

from .code_words import Match, find
from .config import Settings
from .db import WORKER_ROLE, make_app_engine, make_sessions, verify
from .detection import (Analysis, Classifier, InvalidOutput, ProviderFailure, Reply, Window,
                        check)
from .detection_store import FULL, KINDS, LIVE, Job, WorkerDetections
from .heartbeat import fault
from .provider import Refusals, explain, named
from .providers import make_classifiers

log = logging.getLogger(__name__)
RATE_WAIT_S = 30.0  # doubled for each rate limit in a row, up to RATE_MAX_S
RATE_MAX_S = 3600.0
OUTAGE_MAX_S = 300.0
LIVE_RETRY_S = 5.0  # at most, for a window of a call still going on
IN_A_ROW = 3  # failures of the service, or refused requests, before every lane pauses
IDLE_S = {LIVE: 0.5, FULL: 1.0}


@dataclass
class Seat:
    """One provider, and whether it is paused."""

    classifier: Classifier
    blocked_until: float = 0.0
    blocked_kind: str = ""
    rate_limits: int = 0  # each in a row
    transients: int = 0
    bad_requests: int = 0
    refusals: Refusals = field(default_factory=Refusals)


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
        self.scheduling = asyncio.Lock()  # so two lanes never queue the same talk twice

    @property
    def paused(self) -> bool:
        return not self.free()

    @property
    def blocked_kind(self) -> str:
        return self.seats[0].blocked_kind

    @property
    def blocked_until(self) -> float:
        return self.seats[0].blocked_until

    def block(self, seat: Seat, kind: str, seconds: float) -> None:
        seat.blocked_until, seat.blocked_kind = self.clock() + seconds, kind
        if seconds == float("inf"):
            log.error("detection with %s stopped until this worker is started again: %s",
                      seat.classifier.provider, kind)
        else:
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

    def works(self, seat: Seat) -> None:
        """The service answered, so whatever was counted against it is over."""
        seat.rate_limits = seat.transients = seat.bad_requests = 0
        seat.blocked_kind = ""
        seat.refusals.clear()
        if all(x.blocked_kind != "setup" for x in self.seats):
            fault("detection", None)  # a refused key of the other one stays in System health

    async def run_once(self, kinds: Sequence[str] = KINDS) -> bool:
        """Queue what is due and run one job. False when there was nothing to run."""
        async with self.scheduling:
            await self.store.schedule(kinds)
            await self.match_code_words()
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
        limit = self.cfg.detection_timeout_s + 5
        if job.kind == LIVE:
            limit = min(limit, self.cfg.detection_live_timeout_s)
        try:
            reply = await asyncio.wait_for(seat.classifier.classify(window), limit)
        except ProviderFailure as e:
            await self._provider_failed(job, seat, e)
            return
        except TimeoutError:
            await self._provider_failed(job, seat,
                                        ProviderFailure("transient", "transient:timeout"))
            return
        self.works(seat)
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
        # The model sometimes miscopies a word, above all in Kannada. The quote is still
        # refused; the window is asked about again, so that a real finding is not lost.
        again = analysis.rejected > 0 and job.attempts < self.cfg.detection_max_attempts
        await self.store.save(job, self.owner, analysis, reply, again=again,
                              by=seat.classifier)

    def _last(self, job: Job) -> bool:
        return job.attempts >= self.cfg.detection_max_attempts

    def _other(self, seat: Seat) -> bool:
        return any(x is not seat for x in self.free())

    async def _provider_failed(self, job: Job, seat: Seat, e: ProviderFailure) -> None:
        log.warning("job %s: %s failed: %s", job.id, seat.classifier.provider, e.code)
        already = seat not in self.free()  # by another lane, for the same reason
        if e.kind == "rate":  # not billed: the attempt is given back, the wait grows
            wait = RATE_WAIT_S * 2 ** min(seat.rate_limits, 10)
            if e.retry_s is not None:  # Google said when. The first time that is enough
                wait = max(wait, e.retry_s) if seat.rate_limits else e.retry_s + 1
            wait = min(wait, RATE_MAX_S)
            if e.code.endswith(":day"):  # the day's allowance is spent: asking sooner is no use
                wait = RATE_MAX_S
            if not already:
                seat.rate_limits += 1
                self.block(seat, "rate", wait)
            await self.store.failed(job, self.owner, e.code, refund=True,
                                    retry_s=0 if self._other(seat) else wait)
            return
        if e.kind in ("setup", "auth"):  # the key, the account or the model: no window is to blame
            self._stopped_by(seat, e.code, already)
            await self.store.failed(job, self.owner, e.code, refund=True,
                                    retry_s=0 if self._other(seat) else 1)
            return
        if e.kind == "refused":
            seat.bad_requests += 1
            if seat.bad_requests >= IN_A_ROW:  # not this window: every request is refused
                self._stopped_by(seat, e.code, already)
        elif e.kind == "transient":
            seat.transients += 1
            if seat.transients >= IN_A_ROW and not already:  # an outage: not one try per window
                self.block(seat, "transient", min(
                    self.cfg.detection_retry_s * 2 ** min(seat.transients - IN_A_ROW, 10),
                    OUTAGE_MAX_S))
        # The other provider is asked at once, if this job's next attempt goes to it.
        if self._other(seat) and seat is self.seats[0] and job.attempts % 2 == 1:
            await self.store.failed(job, self.owner, e.code, retry_s=0,
                                    review=e.kind == "blocked" and self._last(job))
        elif e.kind == "blocked":  # the provider would not read it: a person must
            await self.store.failed(job, self.owner, e.code, retry_s=None, review=True)
        elif e.kind == "refused":
            await self.store.failed(job, self.owner, e.code, retry_s=None)
        else:
            base = self.cfg.detection_retry_s
            if job.kind == LIVE:
                base = min(base, LIVE_RETRY_S)
            await self.store.failed(job, self.owner, e.code, retry_s=base * job.attempts)

    def _stopped_by(self, seat: Seat, code: str, already: bool) -> None:
        if already:
            return
        code = named(code, seat.classifier.provider)
        fault("detection", code)
        log.error("%s", explain(code))
        self.block(seat, "setup", seat.refusals.next_wait())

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
    classifiers = make_classifiers(cfg)
    if not classifiers:
        raise SystemExit("Set DETECTION_ENABLED=true and the key of the provider chosen "
                         "(DETECTION_PROVIDER or AI_PROVIDER) to run detection.")
    engine = make_app_engine(cfg.worker_database_url, WORKER_ROLE)
    await verify(engine)
    log.warning("detection: %s. Synthetic or acted transcripts only. Findings are for a "
                "person to review, never proof", ", then ".join(
                    f"{c.model_name}, prompt {c.prompt_version}" for c in classifiers))
    from .translation import GeminiTranslator
    from .translation_store import TranslationLane, WorkerTranslations  # it needs this module

    sessions, stop = make_sessions(engine), asyncio.Event()
    worker = DetectionWorker(cfg, WorkerDetections(sessions, cfg, classifiers[0]), classifiers[0],
                             fallback=classifiers[1] if classifiers[1:] else None)
    lanes = [worker.run(stop)]
    # Reports in other languages, when asked. Only Google translates them.
    if cfg.translation_enabled and cfg.gemini_api_key.get_secret_value():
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
