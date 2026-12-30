"""The status of each part of a live call: PostgreSQL is real, LiveKit and speech are FAKE."""
from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from conftest import Database, query
from test_live import (Worker, api, capturing, get, live_cfg, make_worker, person, rooms, say,
                       start, work, worker)
from test_live_pipeline import FRAME
from vigilvoice.config import Settings
from vigilvoice import build
from vigilvoice.code_words import Entry
from vigilvoice.detection import severity
from vigilvoice.heartbeat import beating, latest
from vigilvoice.live_pipeline import PendingLiveTranscriber, SidePipeline
from vigilvoice.live_recording import NoRecorder
from vigilvoice.live_status import side_stage, why
from vigilvoice.live_worker import Ingest
from vigilvoice.models import LiveParticipant, LiveSession, LiveSideStatus
from vigilvoice.providers import make_live
from vigilvoice.provisional import look

__all__ = ["api", "live_cfg", "make_worker", "rooms", "worker"]  # fixtures
NOW = datetime(2026, 1, 1, 12, tzinfo=UTC)


def row(**changes: Any) -> LiveSideStatus:
    return LiveSideStatus(**{"updated_at": NOW, "last_audio_at": NOW, "provider_state": "open",
                             "provider_reason": None, **changes})


def stage(side: LiveSideStatus | None, words: datetime | None = None, *, monitored: bool = True,
          connected: bool = True, joins: int = 1, **live: Any) -> str:
    session = LiveSession(**{"status": "active", "notice_inmate_at": NOW,
                             "notice_outside_at": NOW, **live})
    party = LiveParticipant(connected=connected, joins=joins)
    return side_stage(session, monitored, party, side, words, NOW, 10)


def test_each_stage_is_told_from_what_was_observed() -> None:
    old = NOW - timedelta(minutes=2)
    assert stage(row(), monitored=False) == "private"
    assert stage(row(), status="ended") == "session_ended"
    assert stage(row(), notice_outside_at=None) == "waiting_for_authorisation"
    assert stage(None, connected=False, joins=0) == "connecting"
    assert stage(row(), connected=False) == "disconnected"
    assert stage(None) == "connecting"
    assert stage(row(updated_at=old)) == "unknown"
    assert stage(row(last_audio_at=None)) == "no_audio"
    assert stage(row(last_audio_at=old)) == "no_audio"
    assert stage(row(provider_state="off")) == "provider_unavailable"
    assert stage(row(provider_state="stopped")) == "provider_unavailable"
    assert stage(row(provider_state="retrying")) == "reconnecting"


def test_an_open_session_without_words_is_not_called_transcribing() -> None:
    assert stage(row()) == "receiving_audio"
    assert stage(row(), NOW - timedelta(minutes=1)) == "receiving_audio"
    assert stage(row(), NOW - timedelta(seconds=5)) == "transcribing"


def test_the_reason_is_a_code_and_never_the_providers_text() -> None:
    assert why(row(), "auth: secret text") is None
    assert why(row(provider_state="stopped", provider_reason="transcription_unavailable"),
               "auth: secret text") == "auth"
    assert why(row(provider_state="off", provider_reason="no_key"), None) == "no_key"


def test_the_worker_says_why_no_provider_is_there(cfg: Settings) -> None:
    def reason(**changes: Any) -> str | None:
        t = make_live(cfg.model_copy(update=changes), None)  # type: ignore[arg-type]
        return t.why if isinstance(t, PendingLiveTranscriber) else None

    assert reason(gemini_live_enabled=False) == "switched_off"
    assert reason(gemini_live_enabled=True, gemini_api_key=SecretStr("")) == "no_key"


def test_the_status_counts_sound_that_was_not_transcribed(
        api: TestClient, db: Database, rooms: Any, worker: Worker, live_cfg: Settings) -> None:
    sid = capturing(api, db, rooms, worker)
    body = get(api, f"/{sid}/pipeline").json()
    assert [s["stage"] for s in body["sides"]] == ["connecting", "connecting"]
    assert body["detection"]["state"] == "switched_off" and body["bridge"]["state"] == "unknown"

    async def report(repo: Any) -> None:
        for side, state, reason in (("inmate", "off", "no_key"), ("outside", "open", None)):
            for frames in (5, 50):  # the newest counts replace the ones before
                await repo.side_status(
                    UUID(sid), side, frames=frames, audio_ms=frames * 20, discarded_frames=1,
                    untranscribed_ms=0, waiting_ms=0, last_audio_at=datetime.now(UTC),
                    last_sound_at=None, provider_state=state, provider_reason=reason)

    work(live_cfg, report)
    one, two = get(api, f"/{sid}/pipeline").json()["sides"]
    assert (one["stage"], one["reason"]) == ("provider_unavailable", "no_key")
    assert (two["stage"], two["audioMs"], two["framesDiscarded"]) == ("receiving_audio", 1000, 1)
    say(live_cfg, sid, [("outside", 0, "Invented words.")])
    body = get(api, f"/{sid}/pipeline").json()
    assert [s["stage"] for s in body["sides"]] == ["provider_unavailable", "transcribing"]
    assert body["room"] == "connected" and body["lastTranscriptEventAt"]
    assert "Invented" not in json.dumps(body)


def test_the_status_is_only_for_this_prisons_monitors(api: TestClient, db: Database, rooms: Any,
                                                      worker: Worker) -> None:
    sid = capturing(api, db, rooms, worker)
    assert get(api, f"/{sid}/pipeline", {"x-dev-officer": "MON-B"}).status_code == 404
    assert get(api, f"/{sid}/pipeline", {"x-dev-officer": "AUD-A"}).status_code == 403
    assert get(api, f"/{sid}/pipeline", {}).status_code == 401


def test_before_the_notice_the_reason_is_shown(api: TestClient, db: Database,
                                               worker: Worker) -> None:
    sid = start(api, person(db)).json()["sessionId"]
    body = get(api, f"/{sid}/pipeline").json()
    assert {s["stage"] for s in body["sides"]} == {"waiting_for_authorisation"}


class Silent:
    async def final(self, *_: Any) -> None: ...
    async def partial(self, *_: Any) -> None: ...
    async def gap(self, *_: Any) -> None: ...
    async def health(self, *_: Any) -> None: ...


def test_a_side_counts_what_it_takes_in() -> None:
    side = SidePipeline("call", "inmate", PendingLiveTranscriber("no_key"), Silent())
    for _ in range(10):
        side.push(FRAME, 0)
    side.push(b"\x00", 0)  # half a sample
    assert (side.frames, side.invalid_frames) == (10, 1)
    assert side.audio_ms == 10 * len(FRAME) // 32


def test_no_sound_is_kept_when_recording_is_off(live_cfg: Settings, tmp_path: Path) -> None:
    cfg = live_cfg.model_copy(update={"live_recording_enabled": False,
                                      "audio_storage_path": tmp_path / "audio"})
    live = LiveSession(call_id=UUID(int=1), prison_id="prison-a")

    async def go() -> None:
        ingest = Ingest(cfg, None, live, PendingLiveTranscriber())  # type: ignore[arg-type]
        assert isinstance(ingest.recorder, NoRecorder)
        await ingest.recorder.open()
        ingest.recorder.write("inmate", 0, FRAME)

    asyncio.run(go())
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []


def test_the_bridge_heartbeat_names_the_sides_it_carries(tmp_path: Path) -> None:
    async def go() -> None:
        async with beating(tmp_path, "bridge", 0.01, lambda: {"exchange": True, "parties": []}):
            await asyncio.sleep(0.1)
            beat = latest(tmp_path, "bridge", 30)
            assert beat and beat.about == {"exchange": True, "parties": []} and not beat.stopped

    asyncio.run(go())


@pytest.mark.parametrize("state", ["off", "idle", "open", "retrying", "stopped"])
def test_every_provider_state_fits_the_table(api: TestClient, db: Database, rooms: Any,
                                             worker: Worker, live_cfg: Settings,
                                             state: str) -> None:
    sid = capturing(api, db, rooms, worker)
    work(live_cfg, lambda repo: repo.side_status(UUID(sid), "inmate", provider_state=state))
    assert query(db.owner, "SELECT provider_state FROM live_side_status WHERE call_id=:c",
                 c=sid) == [(state,)]


def test_the_version_names_services_with_other_code(api: TestClient, live_cfg: Settings) -> None:
    folder = live_cfg.state_path / "workers"
    folder.mkdir(parents=True, exist_ok=True)

    def beat(kind: str, **more: Any) -> None:
        (folder / f"{kind}-1.json").write_text(json.dumps(
            {"at": datetime.now(UTC).isoformat(), "stopped": False, **more}))

    beat("live", build=build.BUILD)
    beat("detection", build="0123456789ab")
    beat("bridge")  # from before builds were written
    body = api.get("/v1/version").json()
    assert (body["contract"], body["build"]) == (build.CONTRACT, build.BUILD)
    assert body["outdated"] == ["bridge", "detection"] and body["services"]["live"] is True
    assert str(Path(build.__file__).parent) not in json.dumps(body)


def test_the_fingerprint_follows_the_code_and_not_line_ends(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_bytes(b"x = 1\n")
    first = build.fingerprint(tmp_path)
    (tmp_path / "a.py").write_bytes(b"x = 1\r\n")
    assert build.fingerprint(tmp_path) == first
    (tmp_path / "a.py").write_bytes(b"x = 2\n")
    assert build.fingerprint(tmp_path) != first


def test_interim_words_are_noticed_without_an_alert(
        api: TestClient, db: Database, rooms: Any, worker: Worker, live_cfg: Settings) -> None:
    listed = [Entry("1", "mango box", "x", "high", ("mango box",))]
    assert look(listed, "send the mango box or I will kill you") == [
        {"kind": "code_word", "words": "mango box"}, {"kind": "harm", "words": "kill you"}]
    assert look(listed, "in the film he says I will kill you") == []
    assert look(listed, "damn this food is awful") == []
    sid = capturing(api, db, rooms, worker)
    for words in ("I will", "I will kill", "I will kill you"):
        async def hear(repo: Any, said: str = words) -> None:
            await repo.partial(UUID(sid), "inmate", 0, said, "en-IN")
        work(live_cfg, hear)
    assert query(db.owner, "SELECT text, language FROM live_partials") == [
        ("I will kill you", "en-IN")]
    assert query(db.owner, "SELECT count(*) FROM alerts") == [(0,)]


def test_a_vague_and_unsure_finding_is_only_information() -> None:
    assert severity("abuse", "none", "none", "low", False) == "info"
    assert severity("abuse", "none", "none", "high", False) == "low"
    assert severity("distress", "none", "none", "low", False) == "high"
    assert severity("threat", "high", "none", "low", False) == "medium"
