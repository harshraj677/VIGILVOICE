"""What a party's device may do: see its own call, and accept the notice.

The device's only credential is its room token: signed by this service, for one call
and one side, for two minutes. A signed-in officer asks for it (live_api.token) and
hands it to that party. A session cookie is not looked at here, so a device can never
act as the officer who prepared it.
"""

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Request

from .errors import ApiError
from .live import OPEN
from .live_api import database, repo_of, require_capture
from .livekit_service import AGENT, party
from .models import LiveSession

router = APIRouter(prefix="/v1/device")
EXPIRED = "This link has expired. Ask the officer for a new one."
OVER = "This call has ended."


async def own_call(request: Request) -> tuple[LiveSession, bool, str]:
    """The open call this device's token is for, whether it is monitored, and the side."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    holder = party(request.app.state.settings, token) if scheme.lower() == "bearer" else None
    if holder is None:
        raise ApiError(401, EXPIRED)
    call_id, side = holder
    async with database():
        found = await repo_of(request).of_device(call_id)
    if found is None or found[0].status not in OPEN \
            or found[0].expires_at <= datetime.now(UTC):
        raise ApiError(409, OVER)
    return *found, side


@router.get("/call")
async def call(request: Request) -> dict[str, Any]:
    """What the page needs before joining. `monitored` decides which notice it shows, and
    `recorder` is the participant who must be in the room before the parties may talk."""
    live, monitored, side = await own_call(request)
    left = live.expires_at - datetime.now(UTC)
    return {"callId": str(live.call_id), "side": side, "monitored": monitored,
            "url": request.app.state.settings.livekit_url,
            "recorder": AGENT if monitored else None,
            "secondsLeft": max(int(left.total_seconds()), 0)}


@router.post("/notice-ack", status_code=204)
async def notice_ack(request: Request) -> None:
    """The person at this device accepted the notice shown there. For their own side only."""
    live, monitored, side = await own_call(request)
    if not monitored:
        raise ApiError(409, "This call is private and is not monitored.")
    await require_capture(request)
    if getattr(live, f"notice_{side}_at") is not None:
        return  # coming back into the same call
    async with database():
        if await repo_of(request).notice(live.prison_id, live.call_id, side,
                                         f"device:{side}") is None:
            raise ApiError(409, OVER)
