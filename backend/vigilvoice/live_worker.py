"""Join live calls, receive their audio and run the pipeline.

    python -m vigilvoice.live_worker

It joins a room only for a monitored call whose notice is recorded on both
sides. A private call is never joined. The two sides are recorded as they arrive
(live_recording.py), whatever happens to the transcription, unless LIVE_RECORDING_ENABLED is
false. If capture or the recording fails, the call is ended and the failure recorded; it is
never resumed.
"""

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import Any
from uuid import UUID, uuid4

from livekit import rtc

from .config import Settings
from .db import WORKER_ROLE, make_app_engine, make_sessions, verify
from .live import WorkerLive
from .live_pipeline import RATE, Health, LiveResult, LiveTranscriber, SidePipeline, loud
from .live_recording import LiveRecorder, NoRecorder, complete
from .livekit_service import (AGENT, SIDES, LiveKitRooms, Rooms, check_url, configured,
                              room_token)
from .models import LiveSession
from .providers import make_live, model_of, usable
from .recording_crypto import Damaged, KeyProblem
from .storage import audio_store as audio_store

log = logging.getLogger("vigilvoice.live_worker")
PACKETS_EVERY_S = 0.5
PACKETS_LATE_S = 2.0  # a silent microphone still sends a packet every 0.4 s
LEASE_S = 20
TICK_S = 1.0
REPORT_S = 2.0  # how often the counters for the officer's screen are saved
ROOM_GRACE = timedelta(seconds=15)
STORE_TRIES = 10  # a tick apart; then the call is closed without its recording


class DatabaseSink:
    def __init__(self, repo: WorkerLive, call_id: UUID, prison_id: str,
                 transcriber: LiveTranscriber) -> None:
        self.repo, self.call_id, self.prison_id = repo, call_id, prison_id
        self.transcriber = transcriber
        self.states: dict[str, Health] = {}

    async def partial(self, side: str, result: LiveResult) -> None:
        await self.repo.partial(self.call_id, side, result.start_ms, result.text,
                                result.language)

    async def final(self, side: str, result: LiveResult) -> None:
        await self.repo.add_segment(
            self.call_id, side, result.start_ms, result.end_ms, result.text.strip(),
            result.language, result.provider or self.transcriber.provider,
            result.model_name or self.transcriber.model_name,
            result.timing, result.stream_id, result.seq)

    async def gap(self, side: str, start_ms: int, end_ms: int, reason: str) -> None:
        await self.repo.add_gap(self.call_id, side, start_ms, end_ms, reason)

    async def health(self, side: str, state: Health) -> None:
        self.states[side] = state
        worst: Health = ("down" if "down" in self.states.values()
                         else "degraded" if "degraded" in self.states.values() else "ok")
        await self.repo.health(self.call_id, worst)


async def packets(track: rtc.Track) -> int:
    for entry in await track.get_stats():
        if entry.WhichOneof("stats") == "inbound_rtp":
            return int(entry.inbound_rtp.received.packets_received)
    return -1


class Ingest:
    """The server-side participant in one room. It listens and never publishes."""

    def __init__(self, cfg: Settings, repo: WorkerLive, live: LiveSession,
                 transcriber: LiveTranscriber) -> None:
        self.cfg, self.repo, self.call_id = cfg, repo, live.call_id
        self.capture_started = live.capture_started_at or datetime.now(UTC)
        self.sink = DatabaseSink(repo, live.call_id, live.prison_id, transcriber)
        self.pipelines = {side: SidePipeline(
            str(live.call_id), side, transcriber, self.sink, chunk_ms=cfg.live_chunk_ms,
            replay_ms=cfg.live_replay_ms, cooldown_s=cfg.live_cooldown_s,
            rate_limit_s=cfg.live_rate_limit_s, max_streams=cfg.live_max_streams)
            for side in SIDES}
        self.stop = asyncio.Event()
        self.recorder: LiveRecorder | NoRecorder = (
            LiveRecorder(audio_store(cfg), live.call_id) if cfg.live_recording_enabled
            else NoRecorder())
        self.room = rtc.Room()
        self._tracks: dict[str, asyncio.Task[None]] = {}
        self.failed: str | None = None
        self.joined = False
        self._heard: dict[str, float] = {}  # side -> when audio last arrived
        self._present: dict[str, float] = {}  # side -> since when
        self._arrived: dict[str, float] = {}  # side -> when a packet last arrived
        self._audio_at: dict[str, datetime] = {}  # the same as _heard, by the clock
        self._sound_at: dict[str, datetime] = {}  # and when it was more than quiet
        self._left_out: dict[str, int] = {}  # frames that came while the other was not there

    @property
    def recording_failed(self) -> bool:
        return self.recorder.failed

    def silent(self, present: set[str]) -> dict[str, float]:
        """Seconds without audio, for each party now in the room."""
        at, quiet = monotonic(), {}
        for side in SIDES:
            if side not in present:
                self._present.pop(side, None)
                continue
            since = self._present.setdefault(side, at)
            quiet[side] = at - max(self._heard.get(side, since), since)
        return quiet

    def _muted(self, side: str) -> bool:
        participant = self.room.remote_participants.get(side)
        if participant is None:
            return False
        audio = [p for p in participant.track_publications.values()
                 if p.kind == rtc.TrackKind.KIND_AUDIO]
        return bool(audio) and all(p.muted for p in audio)

    async def _count(self, track: rtc.Track, side: str) -> None:
        """Note when packets arrive. An app that crashed sends none, but its stream goes on
        with silence that LiveKit makes up, and LiveKit reports it gone only after 20 s."""
        last = -1
        while True:
            try:
                now = await packets(track)
            except Exception:  # not known counts as nothing arrived
                now = last
            if now > last or self._muted(side):  # muted sends nothing, and is still there
                last, self._arrived[side] = now, monotonic()
            await asyncio.sleep(PACKETS_EVERY_S)

    def _alone(self, side: str) -> bool:
        """The other party has been gone for longer than a short dropout, or never came. What
        this one says then is not part of a call. It is not kept and not analysed: the
        transcript shows a gap. A party who is muted, or has no microphone, is still there."""
        other = next(s for s in SIDES if s != side)
        arrived = self._arrived.get(other)
        if arrived is None:
            return other not in self.room.remote_participants
        return monotonic() - arrived > self.cfg.audio_warn_s

    def _ended(self, task: "asyncio.Task[None]") -> None:
        """A task that broke ends this join, so the supervisor starts a new one."""
        error = None if task.cancelled() else task.exception()
        if error:
            self.failed = type(error).__name__
            self.stop.set()

    def elapsed_ms(self) -> int:
        return int((datetime.now(UTC) - self.capture_started).total_seconds() * 1000)

    async def _consume(self, track: rtc.Track, side: str, sid: str) -> None:
        pipeline = self.pipelines[side]
        # The stream first: it holds the frames while the record is written.
        stream = rtc.AudioStream(track, sample_rate=RATE, num_channels=1, frame_size_ms=100)
        row = await self.repo.track_started(self.call_id, side, sid, max(self.elapsed_ms(), 0))
        received, invalid = 0, pipeline.invalid_frames
        self._arrived[side] = monotonic()
        counting = asyncio.create_task(self._count(track, side))
        try:
            async for event in stream:
                data = bytes(event.frame.data)
                received += len(data) // 32
                at = monotonic()
                # Silence from a muted microphone, or made up for a lost one, is not audio.
                if not self._muted(side) and at - self._arrived[side] < PACKETS_LATE_S:
                    self._heard[side], self._audio_at[side] = at, datetime.now(UTC)
                    if loud(data):
                        self._sound_at[side] = self._audio_at[side]
                if self._alone(side):
                    self._left_out[side] = self._left_out.get(side, 0) + 1
                    continue
                start_ms = pipeline.push(data, self.elapsed_ms())
                if start_ms is not None:
                    self.recorder.write(side, start_ms, data)
        finally:
            counting.cancel()
            await stream.aclose()
            await self.repo.track_ended(row, max(self.elapsed_ms(), 0), received,
                                        pipeline.invalid_frames - invalid)

    async def _report(self) -> None:
        for side, p in self.pipelines.items():
            state, reason = p.provider_state()
            await self.repo.side_status(
                self.call_id, side, frames=p.frames, audio_ms=p.audio_ms,
                discarded_frames=p.invalid_frames + self._left_out.get(side, 0),
                untranscribed_ms=p.lost_ms, waiting_ms=p.waiting_ms,
                last_audio_at=self._audio_at.get(side), last_sound_at=self._sound_at.get(side),
                provider_state=state, provider_reason=reason)

    async def _reports(self) -> None:
        """For the officer's screen only: a failure here never ends a call."""
        while True:
            try:
                await self._report()
            except Exception as e:
                log.warning("call %s: its counters were not saved: %s", self.call_id,
                            type(e).__name__)
            await asyncio.sleep(REPORT_S)

    @staticmethod
    def _close(task: "asyncio.Task[None]") -> None:
        # Once only: a second cancel would cut off the record written on the way out.
        if not task.done() and not task.cancelling():
            task.cancel()

    def _wire(self) -> None:
        def wanted(publication: Any, participant: Any) -> None:
            # Only the two parties, and only their microphones.
            if participant.identity in SIDES and publication.kind == rtc.TrackKind.KIND_AUDIO:
                publication.set_subscribed(True)

        def gone(track: Any, publication: Any, participant: Any) -> None:
            # The stream does not end by itself; a rejoin would make two on one side.
            task = self._tracks.get(publication.sid)
            if task:
                self._close(task)

        def left(participant: Any) -> None:
            for publication in participant.track_publications.values():
                gone(None, publication, participant)

        def subscribed(track: rtc.Track, publication: Any, participant: Any) -> None:
            if participant.identity in SIDES and track.kind == rtc.TrackKind.KIND_AUDIO:
                task = asyncio.create_task(
                    self._consume(track, participant.identity, publication.sid))
                task.add_done_callback(self._ended)
                self._tracks[publication.sid] = task

        self.room.on("track_published", wanted)
        self.room.on("track_subscribed", subscribed)
        self.room.on("track_unsubscribed", gone)
        self.room.on("participant_disconnected", left)
        self.room.on("disconnected", lambda *_: self.stop.set())

    async def run(self) -> None:
        """Until told to stop, or the room is lost after LiveKit's own retries."""
        await self.recorder.open()  # nothing is heard that cannot be kept
        self._wire()
        recording = asyncio.create_task(self.recorder.run())
        recording.add_done_callback(self._ended)
        pipelines: list[asyncio.Task[None]] = []
        reports: asyncio.Task[None] | None = None
        try:
            token = room_token(self.cfg, str(self.call_id), AGENT, publish=False)
            await asyncio.wait_for(self.room.connect(
                self.cfg.livekit_url, token, rtc.RoomOptions(auto_subscribe=False)), 15)
            # The database lets no audio out to a provider until capture is confirmed, and
            # a refusal lasts for the call. So confirm it first; what arrives meanwhile waits.
            await self.repo.capture_state(self.call_id, [])
            self.joined = True
            for pipeline in self.pipelines.values():
                task = asyncio.create_task(pipeline.run())
                task.add_done_callback(self._ended)
                pipelines.append(task)
            reports = asyncio.create_task(self._reports())
            for participant in self.room.remote_participants.values():
                for publication in participant.track_publications.values():
                    if participant.identity in SIDES \
                            and publication.kind == rtc.TrackKind.KIND_AUDIO:
                        publication.set_subscribed(True)
            await self.stop.wait()
        finally:
            for task in self._tracks.values():
                self._close(task)
            await asyncio.gather(*self._tracks.values(), return_exceptions=True)
            self.recorder.stop.set()
            await asyncio.gather(recording, return_exceptions=True)
            for pipeline in self.pipelines.values():
                pipeline.finish()
            try:
                await asyncio.wait_for(asyncio.gather(*pipelines, return_exceptions=True), 30)
            finally:
                if reports:
                    reports.cancel()
                    await asyncio.gather(reports, return_exceptions=True)
                try:
                    await self._report()  # the final counts
                except Exception as e:
                    log.warning("call %s: its last counters were not saved: %s", self.call_id,
                                type(e).__name__)
                await self.room.disconnect()
        if self.failed:
            raise RuntimeError(self.failed)


IngestFactory = Callable[[LiveSession], Any]


class Supervisor:
    def __init__(self, cfg: Settings, repo: WorkerLive, rooms: Rooms,
                 transcriber: LiveTranscriber, ingest: IngestFactory | None = None) -> None:
        self.doomed: dict[UUID, str] = {}  # rooms closed while the database was away
        self._started: dict[UUID, float] = {}
        self._beat_at = monotonic()
        self.cfg, self.repo, self.rooms, self.transcriber = cfg, repo, rooms, transcriber
        self.owner = f"live-{uuid4().hex[:12]}"
        self.make = ingest or (lambda live: Ingest(cfg, repo, live, transcriber))
        self.running: dict[UUID, tuple[Any, asyncio.Task[None]]] = {}
        self.store = audio_store(cfg)
        self._store_tries: dict[UUID, int] = {}
        self._cut_short: set[UUID] = set()  # calls whose recording stopped early

    async def beat(self) -> None:
        live = [c for c, (_, task) in self.running.items() if not task.done()]
        await self.repo.beat(self.owner, LEASE_S, live)
        self._beat_at = monotonic()

    async def _stop_ingest(self, call_id: UUID) -> None:
        entry = self.running.pop(call_id, None)
        self._started.pop(call_id, None)
        if entry is None:
            return
        ingest, task = entry
        ingest.stop.set()
        try:
            await task  # flushes what was received
        except Exception as e:  # the failure is recorded by the caller
            log.warning("call %s: audio ingestion ended with %s", call_id, type(e).__name__)
        if ingest.recording_failed:
            self._cut_short.add(call_id)
        await self.repo.release(call_id, self.owner)

    async def _close(self, call_id: UUID) -> None:
        """Store the recording, then close the record. After a crash the file is still
        there, so whichever worker closes the call completes it."""
        tries = self._store_tries.get(call_id, 0) + 1
        try:
            recording = await asyncio.to_thread(complete, self.store, call_id)
        except (OSError, Damaged, KeyProblem) as e:
            log.error("call %s: the recording could not be completed (%s)", call_id,
                      type(e).__name__)
            if tries < STORE_TRIES:
                self._store_tries[call_id] = tries
                raise  # the next tick tries again: another program may have it open
            await self.repo.error(call_id, "recording_not_stored")  # the file stays
            recording = None
        if recording:
            await self.repo.store_recording(call_id, recording.key, recording.sha256,
                                            recording.duration_ms, call_id in self._cut_short)
        await self.repo.finish(call_id)
        self._store_tries.pop(call_id, None)
        self._cut_short.discard(call_id)

    async def _fail(self, call_id: UUID, code: str) -> None:
        """Record, then close the room, then keep what was received. Safe to repeat."""
        if await self.repo.fail(call_id, code):
            log.error("call %s: capture failed (%s); ending the call", call_id, code)
        await self.rooms.delete(str(call_id))
        await self._stop_ingest(call_id)
        await self._close(call_id)

    async def _one(self, live: LiveSession, monitored: bool) -> None:
        call_id, room = live.call_id, str(live.call_id)
        if live.status == "ending":
            await self._stop_ingest(call_id)
            if live.lease_owner not in (None, self.owner) and live.lease_until \
                    and live.lease_until > datetime.now(UTC):
                return  # another worker is still flushing
            await self.rooms.delete(room)
            await self._close(call_id)
            return
        if call_id in self.doomed:
            await self._fail(call_id, self.doomed.pop(call_id))
            return
        if datetime.now(UTC) >= live.expires_at:
            await self.rooms.delete(room)  # the time limit ends the conversation too
            await self.repo.begin_end(call_id, "expired")
            return

        present = await self.rooms.identities(room)
        if present is None:
            if datetime.now(UTC) - live.created_at > ROOM_GRACE:
                # Mark it ending before the lease is let go, or it looks abandoned.
                await self.repo.begin_end(call_id, "room_closed")
                await self._stop_ingest(call_id)
            return
        if await self.repo.presence(call_id, present) > self.cfg.party_left_s:
            # Hung up, or did not come back: nobody is left to talk to.
            await self.rooms.delete(room)
            await self.repo.begin_end(call_id, "party_left")
            return
        if not monitored:
            return

        entry = self.running.get(call_id)
        if entry is None:
            if live.capture_started_at is None:
                full = 0 < self.cfg.live_max_calls <= len(self.running)
                if live.status == "ready" and not full and await self.repo.claim(call_id, self.owner, LEASE_S):
                    [fresh] = [s for s, _ in await self.repo.open_sessions()
                               if s.call_id == call_id]
                    ingest = self.make(fresh)
                    self.running[call_id] = (ingest, asyncio.create_task(ingest.run()))
                    self._started[call_id] = monotonic()
            elif not (live.lease_owner not in (None, self.owner) and live.lease_until
                      and live.lease_until > datetime.now(UTC)):
                await self._fail(call_id, "worker_lost")  # someone stopped listening
            return

        ingest, task = entry
        if task.done():
            await self._fail(call_id, "recording_failed" if ingest.recording_failed else
                             "capture_lost" if ingest.joined else "capture_start_failed")
        elif not ingest.joined:
            if monotonic() - self._started[call_id] > self.cfg.capture_start_s:
                await self._fail(call_id, "capture_start_failed")
        else:
            quiet = ingest.silent(present)
            if any(s > self.cfg.audio_timeout_s for s in quiet.values()):
                await self._fail(call_id, "no_audio")
            else:
                await self.repo.capture_state(
                    call_id, [side for side, s in quiet.items() if s > self.cfg.audio_warn_s])

    async def tick(self) -> None:
        await self.beat()
        sessions = await self.repo.open_sessions()
        open_ids = {live.call_id for live, _ in sessions}
        for call_id in [c for c in self.running if c not in open_ids]:
            await self._stop_ingest(call_id)
        for live, monitored in sessions:
            try:
                await self._one(live, monitored)
            except Exception:
                log.exception("call %s: will try again", live.call_id)

    async def _heartbeats(self) -> None:
        """Apart from the ticks, so a slow one does not look like a dead worker."""
        while True:
            try:
                await self.beat()
            except Exception as e:
                log.error("heartbeat failed: %s", type(e).__name__)
                if monotonic() - self._beat_at > self.cfg.worker_stale_s:
                    # Nothing can be recorded, so the calls must not go on.
                    for call_id in list(self.running):
                        self.doomed[call_id] = "database_lost"
                        try:
                            await self.rooms.delete(str(call_id))
                        except Exception:
                            log.error("call %s: the room could not be closed", call_id)
            await asyncio.sleep(self.cfg.worker_heartbeat_s)

    async def shutdown(self) -> None:
        """Stopping ends the calls being captured; nothing else would hear them."""
        for call_id in list(self.running):
            try:
                await self._fail(call_id, "worker_stopped")
            except Exception:
                log.exception("call %s: left for the API to end", call_id)
        try:
            await self.repo.stopped(self.owner)
        except Exception:
            log.exception("could not record that this worker stopped")

    async def run(self, stop: asyncio.Event) -> None:
        await self.beat()
        heartbeats = asyncio.create_task(self._heartbeats())
        try:
            while not stop.is_set():
                try:
                    await self.tick()
                except Exception:
                    log.exception("could not read the sessions")
                try:
                    await asyncio.wait_for(stop.wait(), TICK_S)
                except TimeoutError:
                    pass
        finally:
            await self.shutdown()
            heartbeats.cancel()


async def main() -> None:
    cfg = Settings()
    check_url(cfg)
    if not configured(cfg):
        raise SystemExit("Set LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET.")
    engine = make_app_engine(cfg.worker_database_url, WORKER_ROLE)
    await verify(engine)
    rooms = LiveKitRooms(cfg)
    repo = WorkerLive(make_sessions(engine))
    transcriber = make_live(cfg, repo)
    if names := usable(cfg, "live"):
        log.warning("live transcription: %s. Send synthetic or acted audio only",
                    ", then ".join(model_of(cfg, "live", n) for n in names))
    else:
        log.warning("transcription is not connected (%s): calls are marked with gaps",
                    getattr(transcriber, "why", "unknown"))
    try:
        await Supervisor(cfg, repo, rooms, transcriber).run(asyncio.Event())
    finally:
        await rooms.close()
        await engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
