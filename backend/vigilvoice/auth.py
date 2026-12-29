"""Who is calling.

An officer signs in with POST /v1/auth/login (auth_api.py) and gets an HttpOnly,
SameSite=Strict session cookie. Only the SHA-256 of its token is stored. A session
ends after session_idle_minutes without a request, after session_hours in all, on
sign-out, or when the officer is made inactive. The prison and role always come from
the officer's row in the database, never from the request.

A request that changes something and carries the cookie must come from this
service's own origin or DASHBOARD_ORIGIN, which stops other sites from using it.

DEV_AUTH (development only, on this machine only) also accepts an x-dev-officer
header holding any staff number. That trusts the caller and is NOT authentication.

Failures are limited by account and by network address (limits.py).
Not done: a second factor (TOTP).
"""

import hashlib
import logging
from datetime import timedelta

from fastapi import Request
from pydantic import BaseModel
from sqlalchemy import func, select, update
from starlette.requests import HTTPConnection

from .db import transaction
from .errors import ApiError
from .models import Officer as OfficerRow
from .models import OfficerSession

log = logging.getLogger(__name__)

COOKIE = "vv_session"
SAFE = ("GET", "HEAD", "OPTIONS")
PERMITTED = ("monitor", "supervisor")  # every action so far allows the same roles
LOOPBACK = ("127.0.0.1", "::1")
FORWARDING = ("forwarded", "via", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto",
              "x-real-ip")
SIGN_IN = "Sign in again"
UNAVAILABLE = "The service is unavailable. Try again."


def is_local(request: HTTPConnection) -> bool:
    """Catches common mistakes, such as a proxy. It does not identify anyone."""
    server = request.scope.get("server")
    return bool(request.client and request.client.host in LOOPBACK
                and server and server[0] in LOOPBACK
                and request.url.hostname in (*LOOPBACK, "localhost")
                and not any(name in request.headers for name in FORWARDING))


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def same_origin(request: HTTPConnection) -> bool:
    return request.headers.get("sec-fetch-site") != "cross-site" and known_origin(request)


def known_origin(request: HTTPConnection) -> bool:
    """This service's own pages or DASHBOARD_ORIGIN. Browsers send Origin with every
    request that changes something and with every WebSocket."""
    origin = request.headers.get("origin")
    if origin is None:
        return True  # not a browser, so not a forged browser request
    scheme = {"ws": "http", "wss": "https"}.get(request.url.scheme, request.url.scheme)
    own = f"{scheme}://{request.url.netloc}"
    allowed = request.app.state.settings.dashboard_origin
    return origin == own or bool(allowed and origin == allowed)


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


async def require_supervisor(request: Request) -> Officer:
    return await _officer(request, "Only a supervisor can do this.", ("supervisor",))


async def _officer(request: HTTPConnection, denied: str,
                   roles: tuple[str, ...] = PERMITTED) -> Officer:
    officer = await signed_in(request)
    request.state.officer = officer  # so that a refusal can be audited: see api.py
    if officer.role not in roles:
        raise ApiError(403, denied)
    return officer


async def signed_in(request: HTTPConnection) -> Officer:
    """Any active officer with a session, whatever their role."""
    token = request.cookies.get(COOKIE)
    if token:
        if request.scope.get("method", "GET") not in SAFE and not same_origin(request):
            raise ApiError(403, "This request did not come from VIGILVOICE.")
        return await _session(request, token)
    settings = request.app.state.settings
    if not (settings.dev_auth and settings.app_env == "development"):
        raise ApiError(401, SIGN_IN)
    if not is_local(request):
        raise ApiError(403, "Development sign-in works only on this machine.")
    staff_no = request.headers.get("x-dev-officer", "").strip()
    if not staff_no:
        raise ApiError(401, SIGN_IN)
    try:
        async with transaction(request.app.state.sessions) as s:
            row = await s.scalar(select(OfficerRow).where(
                OfficerRow.staff_no == staff_no, OfficerRow.active))
    except Exception:
        log.exception("could not look up the officer")
        raise ApiError(503, UNAVAILABLE) from None
    if row is None:
        raise ApiError(401, SIGN_IN)
    return Officer(id=str(row.id), prison_id=row.prison_id, role=row.role)


async def _session(request: HTTPConnection, token: str) -> Officer:
    """Check the session and note this request, in one statement."""
    settings = request.app.state.settings
    now = func.clock_timestamp()
    try:
        async with transaction(request.app.state.sessions) as s:
            row = (await s.execute(
                update(OfficerSession)
                .where(OfficerSession.token_hash == token_hash(token),
                       OfficerSession.ended_at.is_(None),
                       OfficerSession.expires_at > now,
                       OfficerSession.last_seen_at
                       > now - timedelta(minutes=settings.session_idle_minutes),
                       OfficerSession.officer_id == OfficerRow.id,
                       OfficerRow.active)
                .values(last_seen_at=now)
                .returning(OfficerRow.id, OfficerRow.prison_id, OfficerRow.role))).first()
    except Exception:
        log.exception("could not check the session")
        raise ApiError(503, UNAVAILABLE) from None
    if row is None:
        raise ApiError(401, SIGN_IN)
    return Officer(id=str(row.id), prison_id=row.prison_id, role=row.role)
