"""Live sessions in PostgreSQL, shared by the API and the live worker.

A monitored call whose audio cannot be captured is ended: see fail_session.

Lock order in every transaction: the call (3), then the prison's events (5),
then the audit chain. Events are committed in seq order, so a reader that has
seen seq n will not later find a smaller one.
"""

import logging
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.ext.asyncio import AsyncSession

from . import audit, authorization
from .db import Sessions, transaction
from .models import (Alert, ApprovedContact, Call, Inmate, LiveEvent, LivePartial, LiveParticipant,
                     TranscriptionStream,
                     LiveSession, LiveSideStatus, LiveTrack, LiveWorker, Transcript, TranscriptSegment)
from .records import lock

log = logging.getLogger(__name__)
SYSTEM = "system:live-worker"
ALERT_CLOSED = ("resolved", "dismissed")
RESERVE_MS = 60_000  # audio a provider session may be sent before it asks again
LIVE_BUDGET_USED = text("""
    SELECT coalesce(sum(reserved_ms), 0) FROM transcription_streams
    WHERE opened_at > now() - interval '24 hours'""")


class StreamRefused(Exception):
    """No audio of this call may go to a provider now. `reason` says why."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


async def _may_transcribe(s: AsyncSession, call_id: UUID) -> LiveSession:
    """The gates, checked again where the audio is about to leave."""
    live = await s.get(LiveSession, call_id)
    monitored = await s.scalar(select(Call.monitored).where(Call.id == call_id))
    if live is None or not monitored:
        raise StreamRefused("not_monitored")
    if not (live.status == "active" and live.notice_inmate_at and live.notice_outside_at
            and live.capture_confirmed_at and live.failure_code is None):
        raise StreamRefused("not_permitted")
    return live
WATCHDOG = "system:live-watchdog"
OPEN = ("waiting", "ready", "active")  # the parties may still be talking


async def now(s: AsyncSession) -> datetime:
    value: datetime = (await s.execute(text("SELECT clock_timestamp()"))).scalar_one()
    return value


async def emit(s: AsyncSession, live: LiveSession, kind: str, **payload: Any) -> None:
    """Add a dashboard event inside the caller's transaction. Never put names in."""
    await lock(s, 5, live.prison_id)
    await s.execute(insert(LiveEvent).values(
        prison_id=live.prison_id, call_id=live.call_id, type=kind, payload=payload
    ).returning(LiveEvent.seq))


async def set_status(s: AsyncSession, live: LiveSession, status: str, **extra: Any) -> None:
    live.status = status
    await emit(s, live, "session.status_changed", status=status, **extra)


async def healthy_workers(s: AsyncSession, stale_s: float) -> set[str]:
    return set(await s.scalars(select(LiveWorker.worker_id).where(
        LiveWorker.stopped_at.is_(None),
        LiveWorker.heartbeat_at > func.clock_timestamp() - timedelta(seconds=stale_s))))


def monitoring(live: LiveSession, monitored: bool, workers: set[str], at: datetime) -> str:
    """What a dashboard may claim. `monitored` means audio is arriving, nothing more."""
    if not monitored:
        return "private"
    if live.failure_code:
        return "failed"
    if live.status not in OPEN:
        return "ended"
    if (live.status == "active" and live.capture_confirmed_at and not live.missing_audio
            and live.lease_owner in workers and live.lease_until and live.lease_until > at):
        return "monitored"
    return "pending" if live.status == "waiting" and workers else "unmonitored"


async def fail_session(s: AsyncSession, live: LiveSession, code: str, actor: str) -> bool:
    """End a call that cannot be monitored. True only the first time. Lock 3 is held."""
    if live.status not in OPEN:
        return False
    live.failure_code, live.failed_at, live.end_reason = code, await now(s), code
    await emit(s, live, "session.error", code=code)
    await set_status(s, live, "ending", monitoring="failed")
    await s.flush()
    await audit.append(s, actor, "live_capture_failed", f"call:{live.call_id}", {"code": code})
    return True


async def finish_session(s: AsyncSession, live: LiveSession, reason: str, actor: str) -> None:
    """Close a session: its transcript, its call and its events, together."""
    at = await now(s)
    run = await s.scalar(select(Transcript).where(Transcript.call_id == live.call_id,
                                                  Transcript.status == "processing"))
    gaps = list((await s.scalars(select(LiveEvent.payload).where(
        LiveEvent.call_id == live.call_id, LiveEvent.type == "transcript.gap")
        .order_by(LiveEvent.seq))).all())
    monitored, audio = (await s.execute(select(Call.monitored, Call.audio_key).where(
        Call.id == live.call_id))).one()
    failure, recorded = live.failure_code, audio is not None
    lines = 0
    if run is not None:
        rows = list(await s.scalars(select(TranscriptSegment).where(
            TranscriptSegment.transcript_id == run.id)
            .order_by(TranscriptSegment.start_time_ms, TranscriptSegment.segment_index)))
        lines = len(rows)
        run.status = "partial" if gaps or failure else "completed"
        run.full_text = "\n".join(r.text for r in rows)
        run.detected_languages = sorted({r.lang for r in rows if r.lang})
        run.gaps = [{"startMs": g["startMs"], "endMs": g["endMs"], "channel": g["channel"]}
                    for g in gaps]
        run.completed_at, run.is_current = at, True
        await s.flush()

    if not monitored:
        call_values: dict[str, Any] = {"status": "complete"}
    elif live.capture_started_at is None:
        call_values = {"status": "failed", "failure_reason": failure or "not_captured",
                       "failed_at": at}
    else:  # `analysing`: a full transcript waits for Module 3
        call_values = {"status": "analysing" if run is not None and not gaps and not failure
                       else "partial"}
    await s.execute(update(Call).where(Call.id == live.call_id, Call.status == "live")
                    .values(ended_at=at, **call_values))

    live.status, live.ended_at, live.end_reason = "ended", at, reason
    await s.flush()
    await emit(s, live, "session.ended", reason=reason, callStatus=call_values["status"],
               recorded=recorded)
    await audit.append(s, actor, "live_session_ended", f"call:{live.call_id}",
                       {"reason": reason, "segments": lines, "gaps": len(gaps),
                        "recorded": recorded})


async def _lost_gaps(s: AsyncSession, live: LiveSession) -> None:
    """From each side's last saved line or gap to the failure. It may overstate."""
    if not (live.failed_at and live.capture_started_at):
        return
    now_ms = int((live.failed_at - live.capture_started_at).total_seconds() * 1000)
    for channel in ("inmate", "outside"):
        line = await s.scalar(select(func.max(TranscriptSegment.end_time_ms))
                              .join(Transcript, Transcript.id == TranscriptSegment.transcript_id)
                              .where(Transcript.call_id == live.call_id,
                                     TranscriptSegment.channel == channel)) or 0
        gaps = list(await s.scalars(select(LiveEvent.payload).where(
            LiveEvent.call_id == live.call_id, LiveEvent.type == "transcript.gap")))
        start = max([line, *(g["endMs"] for g in gaps if g["channel"] == channel)])
        if now_ms > start:
            await emit(s, live, "transcript.gap", channel=channel, startMs=start,
                       endMs=now_ms, reason="capture_failed")


class ApiLive:
    """Runs as vigilvoice_api: one prison."""

    def __init__(self, sessions: Sessions) -> None:
        self.sessions = sessions

    async def people(self, prison_id: str, inmate_id: UUID, contact_id: UUID
                     ) -> tuple[Inmate | None, ApprovedContact | None]:
        async with transaction(self.sessions, prison_id) as s:
            return (await s.get(Inmate, inmate_id), await s.get(ApprovedContact, contact_id))

    async def decide(self, prison_id: str, contact: ApprovedContact) -> authorization.Decision:
        async with transaction(self.sessions, prison_id) as s:
            return authorization.classify(contact, await authorization.privileged_numbers(s))

    async def authority_problem(self, prison_id: str, reference: str | None) -> str | None:
        async with transaction(self.sessions, prison_id) as s:
            return await authorization.authority_problem(s, reference)

    async def withdrawn(self, prison_id: str, call_id: UUID) -> str | None:
        """Why this open call may no longer be monitored. A check that fails is a no."""
        try:
            async with transaction(self.sessions, prison_id) as s:
                live = await s.get(LiveSession, call_id)
                if live is None or live.status not in OPEN or not await s.scalar(
                        select(Call.monitored).where(Call.id == call_id)):
                    return None
                return await authorization.withdrawn(s, live)
        except Exception as e:
            log.error("call %s: its authorization could not be checked: %s", call_id,
                      type(e).__name__)
            return "authorization_unchecked"

    async def health(self, stale_s: float) -> tuple[set[str], datetime, datetime | None]:
        """Healthy workers, the database's time and the newest heartbeat."""
        async with transaction(self.sessions) as s:
            return (await healthy_workers(s, stale_s), await now(s),
                    await s.scalar(select(func.max(LiveWorker.heartbeat_at))))

    async def open_prisons(self) -> list[str]:
        async with transaction(self.sessions) as s:
            return list(await s.scalars(text("SELECT live_open_prisons()")))

    async def watch(self, prison_id: str, stale_s: float, start_s: float
                    ) -> list[tuple[UUID, bool]]:
        """End what cannot go on. Returns the rooms to delete, and whether the API
        may close the record because no audio was ever captured."""
        rooms: list[tuple[UUID, bool]] = []
        async with transaction(self.sessions, prison_id) as s:
            ids = list(await s.scalars(select(LiveSession.call_id)
                                       .where(LiveSession.status != "ended")))
        for call_id in ids:  # one transaction each: lock 3 before lock 5
            withdrawn = await self.withdrawn(prison_id, call_id)
            async with transaction(self.sessions, prison_id) as s:
                await lock(s, 3, str(call_id))
                live = await s.get(LiveSession, call_id)
                if live is None or live.status == "ended":
                    continue
                at = await now(s)
                monitored = bool(await s.scalar(
                    select(Call.monitored).where(Call.id == call_id)))
                if live.status in OPEN and at >= live.expires_at:
                    live.end_reason = "expired"
                    await set_status(s, live, "ending")
                elif live.status in OPEN and monitored:
                    workers = await healthy_workers(s, stale_s)
                    noticed = (max(live.notice_inmate_at, live.notice_outside_at)
                               if live.notice_inmate_at and live.notice_outside_at else None)
                    code = None
                    if withdrawn:
                        code = withdrawn
                    elif not workers:
                        code = "worker_lost" if live.capture_started_at else "no_worker"
                    elif live.status == "active" and (
                            live.lease_owner not in workers
                            or not live.lease_until or live.lease_until <= at):
                        code = "worker_lost"
                    elif (noticed and not live.capture_confirmed_at
                          and at - noticed > timedelta(seconds=start_s)):
                        code = "capture_not_started"
                    if code:
                        await fail_session(s, live, code, WATCHDOG)
                if live.status == "ending":
                    rooms.append((call_id, live.capture_started_at is None))
        return rooms

    async def close_uncaptured(self, prison_id: str, call_id: UUID) -> None:
        async with transaction(self.sessions, prison_id) as s:
            await lock(s, 3, str(call_id))
            live = await s.get(LiveSession, call_id)
            if live and live.status == "ending" and live.capture_started_at is None:
                await finish_session(s, live, live.end_reason or "ended", WATCHDOG)

    async def refused(self, actor: str, inmate_id: UUID, reason: str) -> None:
        async with transaction(self.sessions) as s:
            await audit.append(s, actor, "live_session_refused", f"inmate:{inmate_id}",
                               {"reason": reason})

    async def create(self, prison_id: str, call_id: UUID, inmate_id: UUID, contact_id: UUID,
                     authority_ref: str | None, monitored: bool, officer_id: str,
                     max_minutes: float, reason: str = "") -> None:
        async with transaction(self.sessions, prison_id) as s:
            at = await now(s)
            s.add(Call(id=call_id, source="live", prison_id=prison_id, inmate_id=inmate_id,
                       contact_id=contact_id, authority_ref=authority_ref, monitored=monitored,
                       started_at=at, status="live"))
            await s.flush()
            # A private call needs no notice: nothing will be captured.
            live = LiveSession(call_id=call_id, prison_id=prison_id, inmate_id=inmate_id,
                               created_by=UUID(officer_id), status="waiting" if monitored
                               else "ready", expires_at=at + timedelta(minutes=max_minutes))
            s.add(live)
            await s.flush()
            await emit(s, live, "session.started", monitored=monitored)
            await audit.append(s, officer_id, "live_session_created", f"call:{call_id}",
                               {"monitored": monitored, **({"reason": reason} if reason else {})})

    async def get(self, prison_id: str, call_id: UUID, actor: str | None = None,
                  action: str = "") -> tuple[LiveSession, bool] | None:
        """The session and whether it is monitored. Audited when `actor` is given."""
        async with transaction(self.sessions, prison_id) as s:
            live = await s.get(LiveSession, call_id)
            if live is None:
                return None
            monitored = bool(await s.scalar(select(Call.monitored).where(Call.id == call_id)))
            if actor:
                await audit.append(s, actor, action, f"call:{call_id}")
            return live, monitored

    async def of_device(self, call_id: UUID) -> tuple[LiveSession, bool] | None:
        """A device's token names its call but not the prison. Only prisons with a call
        that has not ended are asked."""
        for prison_id in await self.open_prisons():
            found = await self.get(prison_id, call_id)
            if found:
                return found
        return None

    async def contacts(self, prison_id: str, officer_id: str
                       ) -> list[tuple[Inmate, ApprovedContact, bool]]:
        """Whom this prison's inmates may call, and whether that call will be private:
        verified contacts only. Audited."""
        async with transaction(self.sessions, prison_id) as s:
            rows = await s.execute(
                select(Inmate, ApprovedContact)
                .join(ApprovedContact, ApprovedContact.inmate_id == Inmate.id)
                .where(ApprovedContact.verified_at.is_not(None))
                .order_by(Inmate.prisoner_no, ApprovedContact.relation, ApprovedContact.id))
            numbers = await authorization.privileged_numbers(s)
            found = [(row[0], row[1], not authorization.classify(row[1], numbers).monitored)
                     for row in rows.all()]
            await audit.append(s, officer_id, "live_contacts_viewed", f"prison:{prison_id}")
            return found

    async def overview(self, prison_id: str, call_ids: list[UUID]) -> dict[UUID, dict[str, Any]]:
        """What tells calls apart on a screen: who speaks to whom, who is connected, who
        transcribes each side, and how many alerts wait. Row security keeps it in this
        prison, and every part is keyed by its own call."""
        found: dict[UUID, dict[str, Any]] = {}
        async with transaction(self.sessions, prison_id) as s:
            for call_id, number, name, relation, phone in (await s.execute(
                    select(Call.id, Inmate.prisoner_no, Inmate.name, ApprovedContact.relation,
                           ApprovedContact.phone_e164)
                    .outerjoin(Inmate, Inmate.id == Call.inmate_id)
                    .outerjoin(ApprovedContact, ApprovedContact.id == Call.contact_id)
                    .where(Call.id.in_(call_ids)))).all():
                found[call_id] = {
                    "inmate": {"prisonerNo": number, "name": name} if number else None,
                    "contact": {"relation": relation, "phoneEnding": phone[-4:]} if phone
                    else None,
                    "participants": [], "transcribedBy": [], "alerts": {"total": 0, "pending": 0}}
            for p in await s.scalars(select(LiveParticipant).where(
                    LiveParticipant.call_id.in_(call_ids)).order_by(LiveParticipant.side)):
                found[p.call_id]["participants"].append(
                    {"side": p.side, "connected": p.connected, "joins": p.joins})
            newest = (select(TranscriptionStream)
                      .ext(distinct_on(TranscriptionStream.call_id, TranscriptionStream.channel))
                      .where(TranscriptionStream.call_id.in_(call_ids))
                      .order_by(TranscriptionStream.call_id, TranscriptionStream.channel,
                                TranscriptionStream.id.desc()))
            for t in await s.scalars(newest):
                found[t.call_id]["transcribedBy"].append(
                    {"side": t.channel, "provider": t.provider, "model": t.model_name,
                     "state": t.status, "error": t.error_code})
            for call_id, total, pending in (await s.execute(
                    select(Alert.call_id, func.count(),
                           func.count().filter(Alert.status.not_in(ALERT_CLOSED)))
                    .where(Alert.call_id.in_(call_ids)).group_by(Alert.call_id))).all():
                found[call_id]["alerts"] = {"total": total, "pending": pending}
        return found

    async def detail(self, prison_id: str, call_id: UUID) -> tuple[list[LiveTrack], bool]:
        """The tracks of a call, and whether a recording is stored."""
        async with transaction(self.sessions, prison_id) as s:
            tracks = list(await s.scalars(select(LiveTrack).where(
                LiveTrack.call_id == call_id).order_by(LiveTrack.id)))
            audio = await s.scalar(select(Call.audio_key).where(Call.id == call_id))
            return tracks, audio is not None

    async def history(self, prison_id: str, limit: int, before: tuple[datetime, UUID] | None
                      ) -> list[tuple[LiveSession, bool]]:
        query = (select(LiveSession, Call.monitored).join(Call, Call.id == LiveSession.call_id)
                 .order_by(LiveSession.created_at.desc(), LiveSession.call_id.desc())
                 .limit(limit))
        if before:
            query = query.where(text("(live_sessions.created_at, live_sessions.call_id) "
                                     "< (:at, :id)").bindparams(at=before[0], id=before[1]))
        async with transaction(self.sessions, prison_id) as s:
            return [(row[0], row[1]) for row in (await s.execute(query)).all()]

    async def notice(self, prison_id: str, call_id: UUID, side: str, actor: str
                     ) -> LiveSession | None:
        """An officer states that this side heard the notice, or its own device says it
        was accepted. None: not allowed now. Capture starts only after both, so this is the
        last moment to notice that the call may not be monitored any more."""
        code = await self.withdrawn(prison_id, call_id)
        if code:
            async with transaction(self.sessions, prison_id) as s:
                await lock(s, 3, str(call_id))
                live = await s.get(LiveSession, call_id)
                if live is not None:
                    await fail_session(s, live, code, WATCHDOG)  # the watchdog closes the room
            return None
        async with transaction(self.sessions, prison_id) as s:
            await lock(s, 3, str(call_id))
            live = await s.get(LiveSession, call_id)
            if live is None or live.status not in ("waiting", "ready"):
                return None
            column = f"notice_{side}_at"
            if getattr(live, column) is None:
                setattr(live, column, await now(s))
                await s.flush()
                if live.status == "waiting" and live.notice_inmate_at and live.notice_outside_at:
                    await s.execute(update(Call).where(Call.id == call_id)
                                    .values(notice_played_at=await now(s)))
                    await set_status(s, live, "ready")
                await audit.append(s, actor, "live_notice_recorded", f"call:{call_id}",
                                   {"side": side})
            return live

    async def end(self, prison_id: str, call_id: UUID, officer_id: str) -> LiveSession | None:
        async with transaction(self.sessions, prison_id) as s:
            await lock(s, 3, str(call_id))
            live = await s.get(LiveSession, call_id, with_for_update=False)
            if live is None:
                return None
            if live.status in ("ending", "ended"):
                return live
            if live.capture_started_at is None:
                await finish_session(s, live, "ended_by_officer", officer_id)
            else:  # the worker holds the audio: it flushes, then closes
                live.end_reason = "ended_by_officer"
                await set_status(s, live, "ending")
                await audit.append(s, officer_id, "live_session_ending", f"call:{call_id}")
            return live


class WorkerLive:
    """Runs as vigilvoice_worker: every prison."""

    def __init__(self, sessions: Sessions) -> None:
        self.sessions = sessions

    async def open_sessions(self) -> list[tuple[LiveSession, bool]]:
        async with transaction(self.sessions) as s:
            rows = await s.execute(select(LiveSession, Call.monitored)
                                   .join(Call, Call.id == LiveSession.call_id)
                                   .where(LiveSession.status != "ended")
                                   .order_by(LiveSession.created_at))
            return [(row[0], row[1]) for row in rows.all()]

    async def presence(self, call_id: UUID, present: set[str]) -> float:
        """Record who joined or left since the last look. Returns for how many seconds
        a party who was here has been gone; 0 if none has."""
        async with transaction(self.sessions) as s:
            await lock(s, 3, str(call_id))
            live = await s.get(LiveSession, call_id)
            if live is None or live.status == "ended":
                return 0
            for side in ("inmate", "outside"):
                row = await s.get(LiveParticipant, (call_id, side))
                here = side in present
                if here == bool(row and row.connected):
                    continue
                at = await now(s)
                if row is None:
                    row = LiveParticipant(call_id=call_id, side=side, prison_id=live.prison_id,
                                          joins=0)
                    s.add(row)
                row.connected = here
                if here:
                    row.joins, row.last_joined_at = row.joins + 1, at
                else:
                    row.last_left_at = at
                await s.flush()
                kind = "participant_joined" if here else "participant_left"
                await emit(s, live, f"session.{kind}", side=side)
            gone = await s.scalar(select(func.extract("epoch", func.max(
                func.clock_timestamp() - LiveParticipant.last_left_at))).where(
                LiveParticipant.call_id == call_id, LiveParticipant.connected.is_(False)))
            return float(gone or 0)

    async def beat(self, owner: str, lease_s: float, call_ids: list[UUID]) -> None:
        """Say this worker is alive and keep the calls it is capturing."""
        async with transaction(self.sessions) as s:
            await s.execute(upsert(LiveWorker).values(
                worker_id=owner, heartbeat_at=func.clock_timestamp())
                .on_conflict_do_update(index_elements=["worker_id"], set_={
                    "heartbeat_at": func.clock_timestamp(), "stopped_at": None}))
            if call_ids:
                await s.execute(update(LiveSession).where(
                    LiveSession.call_id.in_(call_ids), LiveSession.lease_owner == owner)
                    .values(lease_until=func.clock_timestamp() + timedelta(seconds=lease_s)))

    async def stopped(self, owner: str) -> None:
        async with transaction(self.sessions) as s:
            await s.execute(update(LiveWorker).where(LiveWorker.worker_id == owner)
                            .values(stopped_at=func.clock_timestamp()))

    async def claim(self, call_id: UUID, owner: str, lease_s: float) -> bool:
        """Start capturing. A session is captured once: it is never picked up again."""
        async with transaction(self.sessions) as s:
            await lock(s, 3, str(call_id))
            live = await s.get(LiveSession, call_id)
            if live is None or live.status != "ready" or live.capture_started_at:
                return False
            if not await s.scalar(select(Call.monitored).where(Call.id == call_id)):
                return False  # a private call is never captured
            at = await now(s)
            live.lease_owner, live.lease_until = owner, at + timedelta(seconds=lease_s)
            live.ingest_starts, live.capture_started_at = 1, at
            await set_status(s, live, "active", monitoring="unmonitored")
            await audit.append(s, SYSTEM, "live_capture_started", f"call:{call_id}")
            return True

    async def capture_state(self, call_id: UUID, missing: list[str]) -> None:
        """The worker is in the room. `missing`: parties whose audio is not arriving."""
        async with transaction(self.sessions) as s:
            await lock(s, 3, str(call_id))
            live = await s.get(LiveSession, call_id)
            if live is None or live.status != "active":
                return
            value = ",".join(sorted(missing))
            if live.capture_confirmed_at and live.missing_audio == value:
                return
            live.capture_confirmed_at = live.capture_confirmed_at or await now(s)
            live.missing_audio = value
            await s.flush()
            await set_status(s, live, "active", missingAudio=sorted(missing),
                             monitoring="unmonitored" if missing else "monitored")

    async def fail(self, call_id: UUID, code: str) -> bool:
        async with transaction(self.sessions) as s:
            await lock(s, 3, str(call_id))
            live = await s.get(LiveSession, call_id)
            return live is not None and await fail_session(s, live, code, SYSTEM)

    async def release(self, call_id: UUID, owner: str) -> None:
        async with transaction(self.sessions) as s:
            await s.execute(update(LiveSession).where(
                LiveSession.call_id == call_id, LiveSession.lease_owner == owner)
                .values(lease_until=None, lease_owner=None))

    async def begin_end(self, call_id: UUID, reason: str) -> None:
        """Expiry and failures. Without capture there is nothing to flush."""
        async with transaction(self.sessions) as s:
            await lock(s, 3, str(call_id))
            live = await s.get(LiveSession, call_id)
            if live is None or live.status in ("ending", "ended"):
                return
            if live.capture_started_at is None:
                await finish_session(s, live, reason, SYSTEM)
            else:
                live.end_reason = reason
                await set_status(s, live, "ending")

    async def finish(self, call_id: UUID) -> None:
        async with transaction(self.sessions) as s:
            await lock(s, 3, str(call_id))
            live = await s.get(LiveSession, call_id)
            if live is not None and live.status == "ending":
                await _lost_gaps(s, live)
                await s.execute(delete(LivePartial).where(LivePartial.call_id == call_id))
                await finish_session(s, live, live.end_reason or "ended", SYSTEM)

    async def store_recording(self, call_id: UUID, key: str, sha256: str,
                              duration_ms: int, cut_short: bool) -> None:
        """Once. The hash also goes into the audit chain, apart from the row it is in."""
        async with transaction(self.sessions) as s:
            await lock(s, 3, str(call_id))
            live = await s.get(LiveSession, call_id)
            stored = await s.scalar(
                update(Call).where(Call.id == call_id, Call.audio_key.is_(None))
                .values(audio_key=key, audio_sha256=sha256).returning(Call.id))
            if live is None or stored is None:
                return
            if cut_short:
                await emit(s, live, "session.error", code="recording_cut_short")
            await audit.append(s, SYSTEM, "live_recording_stored", f"call:{call_id}",
                               {"sha256": sha256, "durationMs": duration_ms,
                                "cutShort": cut_short})

    async def error(self, call_id: UUID, code: str) -> None:
        async with transaction(self.sessions) as s:
            live = await s.get(LiveSession, call_id)
            if live is not None:
                await emit(s, live, "session.error", code=code)

    async def health(self, call_id: UUID, state: str) -> None:
        async with transaction(self.sessions) as s:
            await lock(s, 3, str(call_id))
            live = await s.get(LiveSession, call_id)
            if live is None or live.status == "ended" or live.transcription == state:
                return
            live.transcription = state
            await s.flush()
            await emit(s, live, "session.status_changed", status=live.status,
                       transcription=state)

    async def open_stream(self, call_id: UUID, channel: str, provider: str, model: str,
                          first_ms: int, budget_ms: int) -> int:
        """Record a provider session before any audio is sent. Raises StreamRefused."""
        async with transaction(self.sessions) as s:
            await lock(s, 3, str(call_id))
            live = await _may_transcribe(s, call_id)
            await lock(s, 4, "live-transcription-budget")
            left = budget_ms - int((await s.execute(LIVE_BUDGET_USED)).scalar_one())
            if left <= 0:
                raise StreamRefused("budget_exhausted")
            row = TranscriptionStream(call_id=call_id, prison_id=live.prison_id, channel=channel,
                                      provider=provider, model_name=model, first_ms=first_ms,
                                      reserved_ms=min(RESERVE_MS, left))
            s.add(row)
            await s.flush()  # the gate trigger checks once more
            return row.id

    async def extend_stream(self, stream_id: int, audio_ms: int, budget_ms: int) -> int:
        """More audio for an open session. Returns the new reservation; raises StreamRefused."""
        async with transaction(self.sessions) as s:
            row = await s.get(TranscriptionStream, stream_id)
            if row is None or row.status != "open":
                raise StreamRefused("not_permitted")
            await lock(s, 3, str(row.call_id))
            await _may_transcribe(s, row.call_id)
            await lock(s, 4, "live-transcription-budget")
            left = budget_ms - int((await s.execute(LIVE_BUDGET_USED)).scalar_one())
            if left <= 0:
                raise StreamRefused("budget_exhausted")
            row.audio_ms = min(audio_ms, row.reserved_ms)
            row.reserved_ms += min(RESERVE_MS, left)
            return row.reserved_ms

    async def stream_started(self, stream_id: int, provider_session_id: str | None) -> None:
        async with transaction(self.sessions) as s:
            await s.execute(update(TranscriptionStream).where(TranscriptionStream.id == stream_id)
                            .values(provider_session_id=provider_session_id))

    async def close_stream(self, stream_id: int, audio_ms: int, error_code: str | None,
                           input_tokens: int | None, output_tokens: int | None) -> None:
        async with transaction(self.sessions) as s:
            await s.execute(update(TranscriptionStream).where(
                TranscriptionStream.id == stream_id, TranscriptionStream.status == "open")
                .values(status="failed" if error_code else "closed", error_code=error_code,
                        closed_at=func.clock_timestamp(),
                        audio_ms=func.least(audio_ms, TranscriptionStream.reserved_ms),
                        input_tokens=input_tokens, output_tokens=output_tokens))

    async def add_segment(self, call_id: UUID, channel: str, start_ms: int, end_ms: int,
                          content: str, language: str | None, provider: str,
                          model: str, timing: str = "provider", stream_id: int | None = None,
                          stream_seq: int | None = None) -> None:
        """Save a final line and announce it, in one transaction. Safe to repeat."""
        async with transaction(self.sessions) as s:
            await lock(s, 3, str(call_id))
            live = await s.get(LiveSession, call_id)
            if live is None or live.status == "ended":
                return
            if stream_id is not None and await s.scalar(select(TranscriptSegment.id).where(
                    TranscriptSegment.stream_id == stream_id,
                    TranscriptSegment.stream_seq == stream_seq)):
                return  # already stored
            run = await s.scalar(select(Transcript).where(Transcript.call_id == call_id,
                                                          Transcript.status == "processing"))
            if run is None:
                run = Transcript(call_id=call_id, prison_id=live.prison_id, version=1,
                                 status="processing", provider=provider, model_name=model,
                                 processing_started_at=await now(s))
                s.add(run)
                await s.flush()
                await lock(s, 5, live.prison_id)  # events before the audit log, as everywhere
                await audit.append(s, SYSTEM, "transcription_started", f"call:{call_id}",
                                   {"transcriptId": str(run.id), "model": model})
            elif provider not in run.provider.split("+"):  # another one took over: name both
                run.provider = f"{run.provider}+{provider}"
                run.model_name = f"{run.model_name}+{model}"
            count = await s.scalar(select(func.count()).select_from(TranscriptSegment).where(
                TranscriptSegment.transcript_id == run.id)) or 0
            row = TranscriptSegment(
                transcript_id=run.id, prison_id=live.prison_id, segment_index=count,
                start_time_ms=start_ms, end_time_ms=end_ms, text=content, lang=language,
                channel=channel, part_index=0, words=[], timing=timing, stream_id=stream_id,
                stream_seq=stream_seq)
            s.add(row)
            await s.flush()
            if stream_id is not None:
                await s.execute(update(TranscriptionStream).where(
                    TranscriptionStream.id == stream_id)
                    .values(finals=TranscriptionStream.finals + 1))
            await s.execute(delete(LivePartial).where(
                LivePartial.call_id == call_id, LivePartial.channel == channel))
            await emit(s, live, "transcript.final", segmentId=str(row.id), channel=channel,
                       startMs=start_ms, endMs=end_ms)

    async def add_gap(self, call_id: UUID, channel: str, start_ms: int, end_ms: int,
                      reason: str) -> None:
        async with transaction(self.sessions) as s:
            await lock(s, 3, str(call_id))
            live = await s.get(LiveSession, call_id)
            if live is not None and live.status != "ended":
                await emit(s, live, "transcript.gap", channel=channel, startMs=start_ms,
                           endMs=end_ms, reason=reason)

    async def partial(self, call_id: UUID, channel: str, start_ms: int, content: str,
                      language: str | None = None) -> None:
        """Keep the newest interim line of a side. A final line or the end removes it."""
        async with transaction(self.sessions) as s:
            live = await s.get(LiveSession, call_id)
            if live is None or live.status not in OPEN:
                return
            row = upsert(LivePartial).values(
                call_id=call_id, channel=channel, prison_id=live.prison_id,
                start_ms=start_ms, text=content[-1000:], language=language,  # newest words
                updated_at=func.clock_timestamp())
            await s.execute(row.on_conflict_do_update(
                index_elements=["call_id", "channel"], set_={
                    "start_ms": row.excluded.start_ms, "text": row.excluded.text,
                    "language": row.excluded.language,
                    "updated_at": row.excluded.updated_at}))

    async def side_status(self, call_id: UUID, side: str, **values: Any) -> None:
        """The newest counters of one side. No event: screens read them when they need them."""
        async with transaction(self.sessions) as s:
            live = await s.get(LiveSession, call_id)
            if live is None:
                return
            values["updated_at"] = func.clock_timestamp()
            await s.execute(upsert(LiveSideStatus).values(
                call_id=call_id, side=side, prison_id=live.prison_id, **values)
                .on_conflict_do_update(index_elements=["call_id", "side"], set_=values))

    async def track_started(self, call_id: UUID, side: str, track_sid: str,
                            started_ms: int) -> int:
        async with transaction(self.sessions) as s:
            live = await s.get(LiveSession, call_id)
            assert live is not None
            row = LiveTrack(call_id=call_id, prison_id=live.prison_id, side=side,
                            track_sid=track_sid, started_ms=started_ms)
            s.add(row)
            await s.flush()
            return row.id

    async def track_ended(self, track_id: int, ended_ms: int, audio_ms: int,
                          invalid: int) -> None:
        async with transaction(self.sessions) as s:
            await s.execute(update(LiveTrack).where(LiveTrack.id == track_id).values(
                ended_ms=ended_ms, audio_ms=audio_ms, invalid_frames=invalid))
