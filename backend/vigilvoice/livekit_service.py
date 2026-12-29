"""The LiveKit server API and room tokens. No audio passes through here."""

from datetime import timedelta
from typing import Protocol
from urllib.parse import urlsplit
from uuid import UUID

from livekit import api

from .config import Settings

SIDES = ("inmate", "outside")  # identities in a room; the side comes from these
AGENT = "vigilvoice-ingest"  # the server-side participant that captures a monitored call
TOKEN_TTL = timedelta(minutes=2)  # to join. LiveKit keeps a joined client connected
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


class LiveKitNotConfigured(RuntimeError):
    pass


def configured(cfg: Settings) -> bool:
    return bool(cfg.livekit_url and cfg.livekit_api_key
                and len(cfg.livekit_api_secret.get_secret_value()) >= 32)


def check_url(cfg: Settings) -> None:
    """Signalling carries tokens, so plain ws:// is for this machine only."""
    if not cfg.livekit_url:
        return
    url = urlsplit(cfg.livekit_url)
    if url.scheme != "wss" and not (url.scheme == "ws" and url.hostname in LOCAL_HOSTS):
        raise RuntimeError("LIVEKIT_URL must use wss://, or ws:// on this machine.")


def check_origin(cfg: Settings) -> None:
    """DASHBOARD_ORIGIN is one exact origin: https, or http on this machine."""
    if not cfg.dashboard_origin:
        return
    url = urlsplit(cfg.dashboard_origin)
    if (cfg.dashboard_origin != f"{url.scheme}://{url.netloc}" or "*" in url.netloc
            or "@" in url.netloc
            or not (url.scheme == "https"
                    or url.scheme == "http" and url.hostname in LOCAL_HOSTS)):
        raise RuntimeError("DASHBOARD_ORIGIN must be one origin, such as https://host, or "
                           "http://localhost:3000.")


def room_token(cfg: Settings, room: str, identity: str, *, publish: bool,
               hidden: bool = False) -> str:
    """One room, one identity, microphone only."""
    if not configured(cfg):
        raise LiveKitNotConfigured
    grants = api.VideoGrants(
        room_join=True, room=room, can_publish=publish, can_subscribe=True,
        can_publish_data=False, can_update_own_metadata=False, hidden=hidden,
        can_publish_sources=["microphone"] if publish else [])
    return (api.AccessToken(cfg.livekit_api_key, cfg.livekit_api_secret.get_secret_value())
            .with_identity(identity).with_ttl(TOKEN_TTL).with_grants(grants).to_jwt())


def party(cfg: Settings, token: str) -> tuple[UUID, str] | None:
    """The call and side a party's room token was issued for. None if it is not one:
    forged, expired, or issued to a listener or the worker."""
    if not configured(cfg):
        return None
    try:
        claims = api.TokenVerifier(cfg.livekit_api_key,
                                   cfg.livekit_api_secret.get_secret_value(),
                                   leeway=timedelta(0)).verify(token)
        grants = claims.video
        if claims.identity not in SIDES or not grants or not grants.room_join \
                or not grants.can_publish:
            return None
        return UUID(grants.room), claims.identity
    except Exception:  # whatever is wrong with it, the answer is the same
        return None


class Rooms(Protocol):
    async def create(self, room: str) -> None: ...
    async def delete(self, room: str) -> None: ...
    async def identities(self, room: str) -> set[str] | None: ...
    async def close(self) -> None: ...


class LiveKitRooms:
    def __init__(self, cfg: Settings) -> None:
        self.cfg = cfg
        self._api: api.LiveKitAPI | None = None

    def _client(self) -> api.LiveKitAPI:
        if not configured(self.cfg):
            raise LiveKitNotConfigured
        if self._api is None:  # needs a running event loop
            self._api = api.LiveKitAPI(
                self.cfg.livekit_url.replace("ws", "http", 1), self.cfg.livekit_api_key,
                self.cfg.livekit_api_secret.get_secret_value())
        return self._api

    async def create(self, room: str) -> None:
        # two parties, the ingest participant and two listening officers
        await self._client().room.create_room(api.CreateRoomRequest(
            name=room, empty_timeout=300, departure_timeout=60, max_participants=5))

    async def delete(self, room: str) -> None:
        """Disconnects everyone. A room that is already gone is not an error."""
        try:
            await self._client().room.delete_room(api.DeleteRoomRequest(room=room))
        except api.TwirpError as e:
            if e.code != api.TwirpErrorCode.NOT_FOUND:
                raise

    async def identities(self, room: str) -> set[str] | None:
        """Who is connected, or None if the room does not exist."""
        client = self._client()
        found = await client.room.list_rooms(api.ListRoomsRequest(names=[room]))
        if not found.rooms:
            return None
        people = await client.room.list_participants(api.ListParticipantsRequest(room=room))
        return {p.identity for p in people.participants}

    async def close(self) -> None:
        if self._api is not None:
            await self._api.aclose()
            self._api = None
