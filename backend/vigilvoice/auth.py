"""Who is uploading.

The prison and role always come from the officer's row in the database.

PENDING (shared backend, gap G7): real sign-in. Until then every request is
refused, unless APP_ENV is development, DEV_AUTH is on and the request is made
directly on this machine. That mode trusts whatever staff number is sent. It is
NOT authentication, and the address and header checks do not make it so.
"""

import logging

from fastapi import Request
from starlette.requests import HTTPConnection
from pydantic import BaseModel
from sqlalchemy import select

from .db import transaction
from .errors import ApiError
from .models import Officer as OfficerRow

log = logging.getLogger(__name__)

LOOPBACK = ("127.0.0.1", "::1")
FORWARDING = ("forwarded", "via", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto",
              "x-real-ip")


def is_local(request: HTTPConnection) -> bool:
    """Catches common mistakes, such as a proxy. It does not identify anyone."""
    server = request.scope.get("server")
    return bool(request.client and request.client.host in LOOPBACK
                and server and server[0] in LOOPBACK
                and request.url.hostname in (*LOOPBACK, "localhost")
                and not any(name in request.headers for name in FORWARDING))


class Officer(BaseModel):
    id: str
    prison_id: str
    role: str


async def require_uploader(request: Request) -> Officer:
    return await _officer(request, "Your role cannot upload recordings.")


async def require_reader(request: Request) -> Officer:
    return await _officer(request, "Your role cannot read transcripts.")


async def require_monitor(request: Request) -> Officer:
    return await _officer(request, "Your role cannot monitor calls.")


async def require_alerts(request: Request) -> Officer:
    return await _officer(request, "Your role cannot manage alerts.")


async def _officer(request: HTTPConnection, denied: str) -> Officer:
    """Monitors and supervisors. Both actions allow the same roles."""
    settings = request.app.state.settings
    if not (settings.dev_auth and settings.app_env == "development"):
        raise ApiError(503, "Sign-in is not built yet.")
    if not is_local(request):
        raise ApiError(403, "Development sign-in works only on this machine.")
    staff_no = request.headers.get("x-dev-officer", "").strip()
    if not staff_no:
        raise ApiError(401, "Sign in again")
    try:
        async with transaction(request.app.state.sessions) as s:
            row = await s.scalar(select(OfficerRow).where(
                OfficerRow.staff_no == staff_no, OfficerRow.active))
    except Exception:
        log.exception("could not look up the officer")
        raise ApiError(503, "The service is unavailable. Try again.") from None
    if row is None:
        raise ApiError(401, "Sign in again")
    officer = Officer(id=str(row.id), prison_id=row.prison_id, role=row.role)
    request.state.officer = officer  # so that a refusal can be audited: see api.py
    if officer.role not in ("monitor", "supervisor"):
        raise ApiError(403, denied)
    return officer
