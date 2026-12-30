"""Analyse a finished transcript again, after the prompt, model or rules changed.

    python -m vigilvoice.reanalyse CALL_ID [CALL_ID ...]

For an operator, with the owner's connection. It queues the jobs that are there again, so
nothing is made twice: the worker merges what it finds into findings still awaiting review.
Severity can only rise, and a reviewed finding is never changed. The request is audited,
and is sent to the provider again.
"""

import argparse
import asyncio
import sys
from uuid import UUID

from sqlalchemy import func, select, update

from . import audit
from .config import Settings
from .db import make_engine, make_sessions, transaction
from .detection_store import FINISHED
from .models import DetectionJob, Transcript
from .providers import detector_identity


async def reanalyse(cfg: Settings, call_id: UUID) -> int:
    """Returns how many jobs were queued again. Jobs waiting or running are left alone."""
    provider, model, prompt = detector_identity(cfg)
    engine = make_engine(cfg.migration_database_url)
    try:
        async with transaction(make_sessions(engine)) as s:
            current = select(Transcript.id).where(Transcript.call_id == call_id,
                                                  Transcript.is_current).scalar_subquery()
            queued = len((await s.execute(
                update(DetectionJob).where(
                    DetectionJob.transcript_id == current, DetectionJob.kind == "full",
                    DetectionJob.status.in_(FINISHED))
                .values(status="queued", attempts=0, invalid_outputs=0, error_code=None,
                        finished_at=None, next_attempt_at=func.now(), provider=provider,
                        model_name=model, prompt_version=prompt)
                .returning(DetectionJob.id))).all())
            if queued:
                await audit.append(s, "operator", "reanalysis_requested", f"call:{call_id}",
                                   {"jobs": queued, "provider": provider,
                                    "promptVersion": prompt})
            return queued
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m vigilvoice.reanalyse")
    parser.add_argument("call_id", type=UUID, nargs="+")
    for call_id in parser.parse_args().call_id:
        queued = asyncio.run(reanalyse(Settings(), call_id))
        if not queued:
            sys.exit(f"Call {call_id} has no finished analysis to repeat.")
        print(f"Call {call_id}: {queued} job(s) queued again. The detection worker takes them.")


if __name__ == "__main__":
    main()
