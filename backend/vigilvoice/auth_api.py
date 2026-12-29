"""Sign in, sign out, and who is signed in: /v1/auth/... (see auth.py).

Every failed sign-in gets the same answer, whether the staff number is unknown, the
officer inactive, the account locked or the password wrong, and takes about as long.
Each is audited. The password is never logged, stored or sent back.
"""

import asyncio
import json
import logging
import secrets
from datetime import timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import delete, func, insert, select, update

from . import audit
from .auth import COOKIE, UNAVAILABLE, Officer, same_origin, signed_in, token_hash
from .db import transaction
from .errors import ApiError
from .limits import client_address
from .models import Officer as OfficerRow
from .models import OfficerCredential, OfficerSession
from .passwords import DUMMY, MAX_LENGTH, verify_password

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/auth")

MAX_BODY = 4096
WRONG = "The staff number or password is wrong, or the account is locked."
ASK = "Enter your staff number and password."
WAIT = "Too many failed sign-ins from this network address. Try again later."


async def read_login(request: Request) -> tuple[str, str]:
    """Read the body by hand: a validation error must never echo the password."""
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            raise ApiError(413, "This request is too large.")
    try:
        data = json.loads(body)
    except ValueError:
        raise ApiError(422, ASK) from None
    staff_no = data.get("staffNo") if isinstance(data, dict) else None
    password = data.get("password") if isinstance(data, dict) else None
    if not (isinstance(staff_no, str) and isinstance(password, str)):
        raise ApiError(422, ASK)
    staff_no = staff_no.strip()
    if not (0 < len(staff_no) <= 64 and 0 < len(password) <= MAX_LENGTH):
        raise ApiError(422, ASK)
    return staff_no, password


def set_cookie(response: Response, request: Request, token: str, seconds: int) -> None:
    response.set_cookie(COOKIE, token, max_age=seconds, path="/", httponly=True,
                        samesite="strict",
                        secure=request.app.state.settings.app_env != "development")


@router.post("/login")
async def login(request: Request, response: Response) -> dict[str, Any]:
    if not same_origin(request):
        raise ApiError(403, "This request did not come from VIGILVOICE.")
    staff_no, password = await read_login(request)
    cfg = request.app.state.settings
    address = client_address(request, cfg.trusted_proxies)
    if request.app.state.sign_ins.take(address):
        # Not audited each time: that would let anyone fill the log. The failures were.
        log.warning("sign-in refused: too many failures from one address")
        raise ApiError(429, WAIT, code="too_many_attempts")
    token = secrets.token_urlsafe(32)
    try:
        async with transaction(request.app.state.sessions) as s:
            officer = await s.scalar(select(OfficerRow).where(OfficerRow.staff_no == staff_no))
            credential = None if officer is None else await s.scalar(
                select(OfficerCredential)
                .where(OfficerCredential.officer_id == officer.id).with_for_update())
            locked = credential is not None and await s.scalar(select(
                func.coalesce(OfficerCredential.locked_until > func.now(), False))
                .where(OfficerCredential.officer_id == credential.officer_id))
            stored = credential.password_hash if credential else DUMMY
            right = await asyncio.to_thread(verify_password, password, stored)
            usable = officer is not None and officer.active and credential is not None
            subject = f"officer:{officer.id}" if officer else "staff_no:unknown"
            if usable and right and not locked:
                assert officer is not None
                await s.execute(update(OfficerCredential)
                                .where(OfficerCredential.officer_id == officer.id)
                                .values(failed_attempts=0, locked_until=None))
                await s.execute(delete(OfficerSession).where(
                    OfficerSession.expires_at < func.now()))
                expires = (await s.execute(insert(OfficerSession).values(
                    token_hash=token_hash(token), officer_id=officer.id,
                    expires_at=func.now() + timedelta(hours=cfg.session_hours))
                    .returning(OfficerSession.expires_at))).scalar_one()
                await audit.append(s, str(officer.id), "auth.login", subject)
                signed = (officer, expires)
            else:
                signed = None
                reason = ("unknown" if officer is None else "inactive" if not officer.active
                          else "no_password" if credential is None
                          else "locked" if locked else "wrong_password")
                detail: dict[str, Any] = {"reason": reason}
                if reason == "wrong_password":
                    assert credential is not None
                    failures = credential.failed_attempts + 1
                    lock = failures >= cfg.login_max_failures
                    await s.execute(update(OfficerCredential)
                                    .where(OfficerCredential.officer_id == credential.officer_id)
                                    .values(failed_attempts=0 if lock else failures,
                                            locked_until=func.now() + timedelta(
                                                minutes=cfg.login_lock_minutes)
                                            if lock else OfficerCredential.locked_until))
                    detail.update(failures=failures, locked=lock)
                await audit.append(s, "anonymous", "auth.login_failed", subject, detail)
    except Exception:
        request.app.state.sign_ins.give_back(address)  # our fault, not theirs
        log.exception("sign-in failed")
        raise ApiError(503, UNAVAILABLE) from None
    if signed is None:
        raise ApiError(401, WRONG)
    request.app.state.sign_ins.give_back(address)
    officer, expires = signed
    set_cookie(response, request, token, int(cfg.session_hours * 3600))
    return {"officer": {"id": str(officer.id), "staffNo": officer.staff_no,
                        "name": officer.name, "role": officer.role,
                        "prisonId": officer.prison_id},
            "expiresAt": expires.isoformat(),
            "idleMinutes": cfg.session_idle_minutes}


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response) -> None:
    token = request.cookies.get(COOKIE)
    if token:
        if not same_origin(request):
            raise ApiError(403, "This request did not come from VIGILVOICE.")
        try:
            async with transaction(request.app.state.sessions) as s:
                officer_id = await s.scalar(
                    update(OfficerSession)
                    .where(OfficerSession.token_hash == token_hash(token),
                           OfficerSession.ended_at.is_(None))
                    .values(ended_at=func.clock_timestamp())
                    .returning(OfficerSession.officer_id))
                if officer_id is not None:
                    await audit.append(s, str(officer_id), "auth.logout",
                                       f"officer:{officer_id}")
        except Exception:
            log.exception("sign-out failed")
            raise ApiError(503, UNAVAILABLE) from None
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict",
                           secure=request.app.state.settings.app_env != "development")


@router.get("/me")
async def me(request: Request, officer: Officer = Depends(signed_in)) -> dict[str, Any]:
    try:
        async with transaction(request.app.state.sessions) as s:
            row = await s.get(OfficerRow, UUID(officer.id))
            token = request.cookies.get(COOKIE)
            expires = await s.scalar(select(OfficerSession.expires_at).where(
                OfficerSession.token_hash == token_hash(token))) if token else None
    except Exception:
        log.exception("could not read the officer")
        raise ApiError(503, UNAVAILABLE) from None
    if row is None:
        raise ApiError(401, "Sign in again")
    return {"id": officer.id, "staffNo": row.staff_no, "name": row.name,
            "role": officer.role, "prisonId": officer.prison_id,
            # Null for development sign-in, which has no session.
            "expiresAt": expires.isoformat() if expires else None,
            "idleMinutes": request.app.state.settings.session_idle_minutes if expires else None}
