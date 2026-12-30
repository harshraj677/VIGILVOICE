"""Live events for the officer dashboard: WS /v1/live/events?after=<eventId>.

Sign in: POST /v1/live/ws-tickets, then send {"type": "auth", "ticket": ...}
as the first message. Nothing secret goes in the URL.

Stored events are read from the database, so a client that reconnects with the
last eventId it saw misses none. Interim text (transcript.partial) has no
eventId: it is the newest line of a side that may still change, read from a
table that only the worker writes and row-level security divides by prison.

The feed belongs to the session that opened it. A browser sends its session cookie with the
WebSocket, and the feed ends within RECHECK_S of that session's end: sign-out, idleness, a
new password or a closed account. A client without the cookie needs any session that is good.
"""

import asyncio
import json
import logging
import time
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import delete, func, select

from . import audit, provisional
from .auth import COOKIE, Officer, is_local, known_origin, token_hash
from .db import Sessions, transaction
from .live import OPEN
from .live_api import ticket_hash
from .models import (LiveEvent, LivePartial, LiveSession, OfficerSession, TranscriptSegment,
                     WsTicket)
from .models import Officer as OfficerRow

log = logging.getLogger(__name__)
router = APIRouter()
POLL_S = 0.3
PING_S = 10.0
RECHECK_S = 5.0  # how soon the feed ends after a sign-out or a closed account
SEND_TIMEOUT_S = 10.0
BATCH = 200
AUTH_TIMEOUT_S = 5.0
PARTIAL_FRESH = timedelta(seconds=10)  # an older interim line is no longer current
SIGN_IN_AGAIN = 4001


class Feed:
    def __init__(self, socket: WebSocket, officer: Officer) -> None:
        self.socket, self.officer = socket, officer
        self.sessions = socket.app.state.sessions
        self.opened: set[str] = set()  # calls whose words this connection has had
        self.words = provisional.Listed()
        self.sent: dict[tuple[str, str], datetime] = {}  # interim lines already sent

    async def send(self, message: dict[str, Any]) -> None:
        await asyncio.wait_for(self.socket.send_json(message), SEND_TIMEOUT_S)

    async def _audit_words(self, s: Any, call_id: str) -> None:
        await audit.append(s, self.officer.id, "transcript_open", f"call:{call_id}",
                           {"via": "events"})

    async def latest(self) -> int:
        async with transaction(self.sessions, self.officer.prison_id) as s:
            return await s.scalar(select(func.max(LiveEvent.seq))) or 0

    async def stored(self, after: int) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = []
        async with transaction(self.sessions, self.officer.prison_id) as s:
            rows = list(await s.scalars(select(LiveEvent).where(LiveEvent.seq > after)
                                        .order_by(LiveEvent.seq).limit(BATCH)))
            opened: set[str] = set()
            for row in rows:
                message = {**row.payload, "type": row.type, "eventId": row.seq,
                           "at": row.created_at.isoformat()}
                if row.call_id is None:  # an alert or incident: the payload says which call
                    messages.append(message)
                    continue
                message["callId"] = call_id = str(row.call_id)
                if row.type == "transcript.final":
                    segment = await s.get(TranscriptSegment, int(row.payload["segmentId"]))
                    if segment is not None:
                        message["text"], message["language"] = segment.text, segment.lang
                        message["timing"] = segment.timing
                        if call_id not in self.opened | opened:
                            await self._audit_words(s, call_id)
                            opened.add(call_id)
                messages.append(message)
        self.opened |= opened  # only once the entries are committed
        return messages

    async def partials(self) -> list[dict[str, Any]]:
        """The current interim line of each side that changed since the last look."""
        messages: list[dict[str, Any]] = []
        seen: dict[tuple[str, str], datetime] = {}
        opened: set[str] = set()
        async with transaction(self.sessions, self.officer.prison_id) as s:
            rows = await s.scalars(select(LivePartial).join(
                LiveSession, LiveSession.call_id == LivePartial.call_id).where(
                LiveSession.status.in_(OPEN),
                LivePartial.updated_at > func.clock_timestamp() - PARTIAL_FRESH))
            words = await self.words.of(s)
            for row in rows:
                call_id = str(row.call_id)
                if self.sent.get((call_id, row.channel)) == row.updated_at:
                    continue
                if call_id not in self.opened | opened:
                    await self._audit_words(s, call_id)
                    opened.add(call_id)
                seen[(call_id, row.channel)] = row.updated_at
                messages.append({"type": "transcript.partial", "callId": call_id,
                                 "channel": row.channel, "startMs": row.start_ms,
                                 "text": row.text, "language": row.language,
                                 "provisional": provisional.look(words, row.text)})
        self.opened |= opened
        self.sent |= seen
        return messages


async def _officer(sessions: Sessions, *where: Any) -> Officer | None:
    """An active monitor or supervisor. The prison always comes from this row."""
    async with transaction(sessions) as s:
        row = await s.scalar(select(OfficerRow).where(
            OfficerRow.active, OfficerRow.role.in_(("monitor", "supervisor")), *where))
    return Officer(id=str(row.id), prison_id=row.prison_id, role=row.role) if row else None


async def _may_go_on(socket: WebSocket, officer: Officer) -> bool:
    """The same officer, role and prison, and still signed in."""
    cfg, sessions = socket.app.state.settings, socket.app.state.sessions
    if await _officer(sessions, OfficerRow.id == UUID(officer.id)) != officer:
        return False
    token = socket.cookies.get(COOKIE)
    if token is None and cfg.dev_auth:
        return True  # development sign-in has no session
    now = func.clock_timestamp()
    good = select(OfficerSession.officer_id).where(
        OfficerSession.officer_id == UUID(officer.id), OfficerSession.ended_at.is_(None),
        OfficerSession.expires_at > now,
        OfficerSession.last_seen_at > now - timedelta(minutes=cfg.session_idle_minutes))
    if token is not None:
        good = good.where(OfficerSession.token_hash == token_hash(token))
    async with transaction(sessions) as s:
        return await s.scalar(good.limit(1)) is not None


async def redeem(sessions: Sessions, ticket: str) -> Officer | None:
    """Spend a ticket. None if it is unknown, used, expired or its officer may not."""
    async with transaction(sessions) as s:
        officer_id = await s.scalar(delete(WsTicket).where(
            WsTicket.token_hash == ticket_hash(ticket),
            WsTicket.expires_at > func.clock_timestamp()).returning(WsTicket.officer_id))
    return await _officer(sessions, OfficerRow.id == officer_id) if officer_id else None


async def _until_closed(socket: WebSocket) -> None:
    """After signing in, reading is only how a disconnect is noticed."""
    while (await socket.receive())["type"] != "websocket.disconnect":
        pass


async def _sign_in(socket: WebSocket) -> Officer | None:
    try:
        message = json.loads(await asyncio.wait_for(socket.receive_text(), AUTH_TIMEOUT_S))
        if message.get("type") != "auth" or not isinstance(message.get("ticket"), str):
            return None
    except (TimeoutError, ValueError, AttributeError, KeyError):
        return None
    officer = await redeem(socket.app.state.sessions, message["ticket"])
    if officer:
        async with transaction(socket.app.state.sessions) as s:
            await audit.append(s, officer.id, "live_events_subscribe",
                               f"prison:{officer.prison_id}")
    return officer


@router.websocket("/v1/live/events")
async def events(socket: WebSocket, after: int | None = None) -> None:
    cfg = socket.app.state.settings
    if not known_origin(socket):
        await socket.close(1008)
        return
    if cfg.dev_auth and not is_local(socket):  # development sign-in stays on this machine
        await socket.close(1008)
        return

    await socket.accept()
    closed: asyncio.Task[None] | None = None
    try:
        officer = await _sign_in(socket)
        if officer is None or not await _may_go_on(socket, officer):
            await socket.close(1008)
            return
        feed = Feed(socket, officer)
        closed = asyncio.create_task(_until_closed(socket))
        last = await feed.latest() if after is None else max(after, 0)
        await feed.send({"type": "hello", "eventId": last})
        began = sent = checked = time.monotonic()
        while not closed.done():
            if time.monotonic() - began >= cfg.ws_max_minutes * 60:
                await socket.close(SIGN_IN_AGAIN)
                return
            # Still the same officer, role and prison, before anything more is sent.
            clock = time.monotonic()
            if clock - checked >= RECHECK_S:
                if not await _may_go_on(socket, officer):
                    await socket.close(1008)
                    return
                checked = clock
            batch = await feed.stored(last)
            for message in batch:
                await feed.send(message)
                last, sent = message["eventId"], time.monotonic()
            if len(batch) == BATCH:
                continue
            for message in await feed.partials():
                await feed.send(message)
                sent = time.monotonic()
            if time.monotonic() - sent >= PING_S:
                await feed.send({"type": "ping"})
                sent = time.monotonic()
            await asyncio.wait({closed}, timeout=POLL_S)
    except (WebSocketDisconnect, TimeoutError):
        pass
    except Exception:
        log.exception("event feed failed")
        try:
            await socket.close(1011)
        except RuntimeError:
            pass
    finally:
        if closed:
            closed.cancel()
