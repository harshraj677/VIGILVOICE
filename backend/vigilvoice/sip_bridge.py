"""Carry phones on the test exchange (deploy/asterisk) into live calls. Development only.

    python -m vigilvoice.sip_bridge --officer TEST-001 --session <id>
    python -m vigilvoice.sip_bridge --officer TEST-001 --line 1001=<inmate> --line 1003=<inmate>

A phone that dials 700 joins its call's LiveKit room as `inmate` (extension 1001 or 1003) or
`outside` (1002 or 1004), as the browser page does. With --session, 1001 and 1002 are in that one
call. With --line, a pair of phones belongs to an inmate, and dialling joins the one call that
inmate has open at that moment, so the calls of different pairs begin and end on their own.
With --password-file the officer signs in as on the dashboard. Without it the API must have
DEV_AUTH on, or it refuses every phone (401) and the exchange hangs up. From there the live
worker captures it like any other party: nothing here records, transcribes or decides anything.

Asterisk ends the phone's RTP and sends its sound here over TCP (AudioSocket: 8 kHz, 16-bit,
mono); LiveKit brings it to the pipeline's 16 kHz. Asterisk first announces each stream, with
its SIP Call-ID, through the event account. A stream that was not announced is refused.
Use synthetic or acted audio only.
"""

import argparse
import asyncio
import contextlib
import json
import logging
import threading
import urllib.error
import urllib.request
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from livekit import rtc
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from .heartbeat import beating

log = logging.getLogger("vigilvoice.sip_bridge")
# By the extension that signed in. A pair is one line, named after its inmate's extension.
SIDES = {"1001": "inmate", "1002": "outside", "1003": "inmate", "1004": "outside"}
LINES = {"1001": "1001", "1002": "1001", "1003": "1003", "1004": "1003"}
RATE = 8_000  # of a telephone line
FRAME_MS = 20
FRAME = RATE * FRAME_MS // 1000 * 2  # bytes
SILENCE = bytes(FRAME)
LATE_S = 0.3  # more sound than this waiting is dropped, or the talk would lag behind
HUNG_UP = "the phone hung up, or the exchange dropped it: its log says which"
ANNOUNCED_S = 5.0
BEAT_S = 2.0
# AudioSocket: one byte of kind, two of length (big-endian), then the payload.
HANGUP, IDENTITY, AUDIO = 0x00, 0x01, 0x10


class Exchange(BaseSettings):
    """The exchange's own settings, so that its password is kept in one place."""

    model_config = SettingsConfigDict(
        env_file=Path(__file__).parents[2] / "deploy" / "asterisk" / ".env", extra="ignore")
    ami_password: SecretStr = SecretStr("")
    ami_port: int = 5038
    audio_port: int = 9092


@dataclass(frozen=True)
class Stream:
    extension: str
    sip_call_id: str


@dataclass(frozen=True)
class Place:
    """What a party needs to join. `recorder` must be in the room before anyone may talk."""

    url: str
    token: str
    recorder: str | None


def message(kind: int, payload: bytes = b"") -> bytes:
    return bytes([kind]) + len(payload).to_bytes(2, "big") + payload


async def receive(reader: asyncio.StreamReader) -> tuple[int, bytes]:
    """The next message. The end of the connection reads as a hang-up."""
    try:
        head = await reader.readexactly(3)
        return head[0], await reader.readexactly(int.from_bytes(head[1:], "big"))
    except (asyncio.IncompleteReadError, ConnectionError):
        return HANGUP, b""


async def events(reader: asyncio.StreamReader) -> AsyncIterator[dict[str, str]]:
    """Asterisk's events. The first of two fields with one name counts: a phone chooses its
    own Call-ID, which comes last, and must not be able to replace what stands before it."""
    fields: dict[str, str] = {}
    while line := await reader.readline():
        name, sign, value = line.decode("utf-8", "replace").rstrip("\r\n").partition(": ")
        if sign:
            fields.setdefault(name, value)
        elif fields:
            yield fields
            fields = {}


class Bridge:
    def __init__(self, exchange: Exchange, place: Callable[[str], Awaitable[Place]],
                 state: Path | None = None) -> None:
        self.exchange, self.place, self.state = exchange, place, state
        self.connected = False  # to the exchange's events
        self.carrying: dict[tuple[str, str], datetime | None] = {}  # call, side -> last sound
        self._announced: dict[UUID, asyncio.Future[Stream]] = {}
        # One phone joins at a time. When four joined at once just after the start, LiveKit
        # sometimes never got the sound of one of them, and its call ended with no_audio.
        self._joining = asyncio.Lock()

    def _stream(self, audio_id: UUID) -> "asyncio.Future[Stream]":
        # The announcement and the stream come over two connections, in either order.
        return self._announced.setdefault(
            audio_id, asyncio.get_running_loop().create_future())

    async def _listen(self) -> None:
        reader, writer = await asyncio.open_connection("127.0.0.1", self.exchange.ami_port)
        try:
            writer.write(f"Action: Login\r\nUsername: events\r\nSecret: "
                         f"{self.exchange.ami_password.get_secret_value()}\r\n\r\n".encode())
            async for event in events(reader):
                if event.get("Response") == "Error":
                    raise SystemExit("The exchange refused AMI_PASSWORD.")
                if event.get("Response") == "Success":
                    self.connected = True
                    log.info("connected to the exchange")
                if event.get("UserEvent") == "VigilvoiceAudio":
                    found = self._stream(UUID(event["AudioId"]))
                    if not found.done():
                        found.set_result(Stream(event["Extension"], event["SipCallId"]))
        finally:
            self.connected = False
            writer.close()

    async def listen(self) -> None:
        """Calls that are already connected go on while the exchange's events are away."""
        while True:
            try:
                await self._listen()
            except OSError:
                pass
            log.warning("no events from the exchange; trying again")
            await asyncio.sleep(1)

    async def phone(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """One phone, from the moment Asterisk connects it until either end is gone."""
        audio_id: UUID | None = None
        who = "a phone"
        try:
            kind, payload = await asyncio.wait_for(receive(reader), ANNOUNCED_S)
            if kind != IDENTITY or len(payload) != 16:
                raise ValueError("not an AudioSocket stream")
            audio_id = UUID(bytes=payload)
            stream = await asyncio.wait_for(self._stream(audio_id), ANNOUNCED_S)
            who = f"extension {stream.extension} (sip_call_id={stream.sip_call_id})"
            side = SIDES.get(stream.extension)
            if side is None:
                raise ValueError(f"extension {stream.extension} has no side in a call")
            await self._carry(reader, writer, stream, side, await self.place(stream.extension))
        except Exception as e:  # one phone's trouble must not reach the others
            log.warning("%s was not connected: %s %s", who, type(e).__name__, e)
        finally:
            if audio_id:
                self._announced.pop(audio_id, None)
            try:
                writer.write(message(HANGUP))  # Asterisk then hangs up the phone
                writer.close()
                await writer.wait_closed()
            except ConnectionError:
                pass

    async def _carry(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter,
                     stream: Stream, side: str, place: Place) -> None:
        room, closed = rtc.Room(), asyncio.Event()
        # No queue: with one, LiveKit makes up silence while the phone sends nothing, and the
        # worker would go on calling a lost phone monitored. Without it, frames are 10 ms.
        source, published = rtc.AudioSource(RATE, 1, queue_size_ms=0), False
        heard = bytearray()  # from the other party, waiting for the phone
        listening: dict[str, asyncio.Task[None]] = {}

        def may_talk() -> bool:
            return place.recorder is None or place.recorder in room.remote_participants

        async def listen(track: rtc.Track) -> None:
            sound = rtc.AudioStream(track, sample_rate=RATE, num_channels=1,
                                    frame_size_ms=FRAME_MS)
            try:
                async for event in sound:
                    if may_talk() and len(heard) < FRAME * LATE_S * 1000 / FRAME_MS:
                        heard.extend(event.frame.data.tobytes())
            finally:
                await sound.aclose()

        def subscribed(track: rtc.Track, publication: rtc.RemoteTrackPublication,
                       person: rtc.RemoteParticipant) -> None:
            if person.identity in SIDES.values() and track.kind == rtc.TrackKind.KIND_AUDIO:
                listening[publication.sid] = asyncio.create_task(listen(track))

        def unsubscribed(_: rtc.Track, publication: rtc.RemoteTrackPublication,
                         __: rtc.RemoteParticipant) -> None:
            if task := listening.pop(publication.sid, None):
                task.cancel()

        async def from_phone() -> str:
            half = FRAME // 2
            while True:
                kind, payload = await receive(reader)
                if kind == HANGUP:
                    return HUNG_UP
                if kind != AUDIO or not published:
                    continue  # what was said while joining would arrive late
                self.carrying[(room.name, side)] = datetime.now(UTC)
                sound = payload if may_talk() else bytes(len(payload))
                for at in range(0, len(sound) - half + 1, half):
                    await source.capture_frame(
                        rtc.AudioFrame(sound[at:at + half], RATE, 1, half // 2))

        async def to_phone() -> str:
            # Without a pause, as Asterisk hangs up a stream on which nothing happens.
            due = monotonic()
            while not writer.is_closing():
                frame = bytes(heard[:FRAME]) if len(heard) >= FRAME else SILENCE
                del heard[:FRAME]
                writer.write(message(AUDIO, frame))
                await writer.drain()
                due = max(due + FRAME_MS / 1000, monotonic() - LATE_S)
                await asyncio.sleep(max(due - monotonic(), 0))
            return HUNG_UP

        async def until_closed() -> str:
            await closed.wait()
            return "the call was ended"

        room.on("track_subscribed", subscribed)
        room.on("track_unsubscribed", unsubscribed)
        room.on("disconnected", lambda *_: closed.set())
        # Read from the start, so that nothing piles up and a phone that gives up is noticed.
        tasks = [asyncio.create_task(c) for c in (from_phone(), to_phone(), until_closed())]
        why = "the connection failed"
        key: tuple[str, str] | None = None
        try:
            async with self._joining:
                await asyncio.wait_for(room.connect(place.url, place.token), 15)
                track = await asyncio.wait_for(room.local_participant.publish_track(
                    rtc.LocalAudioTrack.create_audio_track("microphone", source),
                    rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)), 15)
            published = True
            key = (room.name, side)
            self.carrying[key] = None
            # live_tracks has the same track ID, which ties the stored audio to the SIP call.
            log.info("joined: call=%s side=%s track=%s extension=%s sip_call_id=%s", room.name,
                     side, track.sid, stream.extension, stream.sip_call_id)
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            why = done.pop().result()
        except ConnectionError:
            why = "the phone's connection was lost"
        finally:
            for task in (*tasks, *listening.values()):
                task.cancel()
            await asyncio.gather(*tasks, *listening.values(), return_exceptions=True)
            if key:
                self.carrying.pop(key, None)
            await room.disconnect()
            await source.aclose()
            log.info("left: side=%s sip_call_id=%s (%s)", side, stream.sip_call_id, why)

    def about(self) -> dict[str, Any]:
        """For the officer's screen, in the heartbeat file: which sides are on, no numbers."""
        return {"exchange": self.connected, "parties": [
            {"callId": call, "side": side, "lastAudioAt": at.isoformat() if at else None}
            for (call, side), at in self.carrying.items()]}

    async def run(self) -> None:
        # This computer only. Docker Desktop brings the exchange here from its container.
        port = self.exchange.audio_port
        try:
            server = await asyncio.start_server(self.phone, "127.0.0.1", port)
        except OSError as e:
            raise SystemExit(f"Port {port} is not free ({e.strerror}). Is another bridge "
                             "running? Use that one, or stop it first.") from None
        log.info("waiting for phones on port %d", port)
        async with server, (beating(self.state, "bridge", BEAT_S, self.about) if self.state
                            else contextlib.nullcontext()):
            await self.listen()


class Refused(Exception):
    """The API's answer, in its own words, which hold no secret."""

    def __init__(self, status: int, what: str, detail: str) -> None:
        super().__init__(f"the API refused {what}: {status} {detail}")
        self.status = status


class Api:
    """The API on this computer, as one officer."""

    def __init__(self, base: str, officer: str, password: str = "") -> None:
        if urlsplit(base).scheme != "http" or \
                urlsplit(base).hostname not in ("127.0.0.1", "localhost"):
            raise SystemExit("The bridge talks to a local API only: http://127.0.0.1:PORT")
        self.base, self.officer, self._password = base.rstrip("/"), officer, password
        self._cookie = ""
        self._signing_in = threading.Lock()  # each phone asks from a thread of its own

    def _send(self, path: str, body: dict[str, str] | None, headers: dict[str, str]
              ) -> tuple[Any, str]:
        request = urllib.request.Request(
            self.base + path, data=None if body is None else json.dumps(body).encode(),
            headers={"content-type": "application/json", **headers})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return json.load(response), response.headers.get("set-cookie", "")
        except urllib.error.HTTPError as e:
            try:
                detail = str(json.load(e)["detail"])
            except (ValueError, KeyError, TypeError):
                detail = e.reason
            raise Refused(e.code, path, detail) from None

    def sign_in(self, instead_of: str = "") -> None:
        with self._signing_in:
            if self._cookie != instead_of:
                return  # another phone has just done it
            _, cookie = self._send("/v1/auth/login", {
                "staffNo": self.officer, "password": self._password}, {})
            self._cookie = cookie.partition(";")[0]
            log.info("signed in to %s as %s", self.base, self.officer)

    def ask(self, path: str, body: dict[str, str] | None = None) -> Any:
        if not self._password:
            return self._send(path, body, {"x-dev-officer": self.officer})[0]
        if not self._cookie:
            self.sign_in()
        used = self._cookie
        try:
            return self._send(path, body, {"cookie": used})[0]
        except Refused as e:
            if e.status != 401:
                raise
        self.sign_in(instead_of=used)  # a session ends after a time without a request
        return self._send(path, body, {"cookie": self._cookie})[0]

    def place(self, session: str, side: str) -> Place:
        """As for a browser: the API refuses if the call is over or could not be captured."""
        got = self.ask(f"/v1/live-sessions/{session}/tokens", {"role": side})
        call, _ = self._send("/v1/device/call", None, {"authorization": f"Bearer {got['token']}"})
        return Place(got["url"], got["token"], call["recorder"])

    def open_call(self, inmate: str) -> str:
        """The call this inmate has open. The database allows one at a time, so a phone cannot
        end up in the call of somebody else, or in one that is over."""
        found = [s for s in self.ask("/v1/live-sessions?limit=200")["sessions"]
                 if s["inmateId"] == inmate and s["status"] not in ("ending", "ended")]
        if len(found) != 1:
            raise ValueError("this line's inmate has no open call: start one on the dashboard")
        return str(found[0]["sessionId"])


def line(value: str) -> tuple[str, str]:
    first, _, inmate = value.partition("=")
    if first not in LINES.values():
        raise argparse.ArgumentTypeError(f"use {' or '.join(sorted(set(LINES.values())))}")
    return first, str(UUID(inmate))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="python -m vigilvoice.sip_bridge")
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--officer", required=True)
    parser.add_argument("--password-file", type=Path,
                        help="the officer's password, for an API without DEV_AUTH")
    parser.add_argument("--state-path", type=Path,
                        help="the API's STATE_PATH, so that the dashboard can show this bridge")
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--session", type=UUID, help="one call, for 1001 and 1002")
    which.add_argument("--line", type=line, action="append", metavar="EXTENSION=INMATE_ID",
                       help="a pair of phones, by its first extension, and its inmate")
    args = parser.parse_args()
    lines = dict(args.line or [])
    if len(set(lines.values())) < len(args.line or []):
        raise SystemExit("Each line needs its own extension and its own inmate.")
    exchange = Exchange()
    if not exchange.ami_password.get_secret_value():
        raise SystemExit("AMI_PASSWORD is not set in deploy/asterisk/.env")

    password = args.password_file.read_text("utf-8").strip() if args.password_file else ""
    if args.password_file and not password:
        raise SystemExit("The password file is empty.")
    api = Api(args.api, args.officer, password)
    try:  # now, and not when the first phone is hung up
        api.ask("/v1/live/health")
    except Refused as e:
        raise SystemExit(f"{e}. " + ("Check --officer and the password file." if password else
                                     "Give --password-file, or turn on DEV_AUTH.")) from None
    except OSError as e:
        raise SystemExit(f"The API at {args.api} does not answer: {e}") from None

    def find(extension: str) -> Place:
        first = LINES[extension]
        if args.session and first == "1001":
            session = str(args.session)
        elif first in lines:
            session = api.open_call(lines[first])
        else:
            raise ValueError(f"no call is set for extension {extension}")
        return api.place(session, SIDES[extension])

    async def place(extension: str) -> Place:
        return await asyncio.to_thread(find, extension)

    asyncio.run(Bridge(exchange, place, args.state_path).run())


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
