import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from starlette.datastructures import UploadFile
from starlette.middleware.base import RequestResponseEndpoint

from . import audit, build
from .alert_api import help_router
from .alert_api import router as alert_router
from .auth import Officer, require_uploader
from .auth_api import router as auth_router
from .body_limit import BodyLimit
from .call_page import router as call_page_router
from .code_words import router as code_word_router
from .config import Settings
from .dashboard_api import router as dashboard_router
from .db import API_ROLE, make_app_engine, make_sessions, transaction, verify
from .errors import FAILED, UNAVAILABLE, ApiError
from .detection_api import calls_router as detection_calls_router
from .detection_api import router as detection_router
from .intelligence import router as intelligence_router
from .device_api import router as device_router
from .heartbeat import latest
from .incident_api import router as incident_router
from .live import ApiLive
from .live_api import general as live_general_router
from .live_api import router as live_router
from .live_watch import run as watch_live_calls
from .limits import Failures
from .live_status import router as live_status_router
from .live_ws import router as live_ws_router
from .livekit_service import LiveKitRooms, Rooms, check_origin, check_url
from .queue import JobQueue, make_queue
from .read_api import router as transcript_router
from .recording_api import router as recording_router
from .records import ApiCalls
from .storage import audio_store
from .translation_api import router as translation_router
from .upload import UploadService, parse_key

log = logging.getLogger(__name__)


# These routers audit their own refusals. Every other one is covered by audit_refusal.
SELF_AUDITED = ("/v1/alerts", "/v1/incidents", "/v1/dashboard")


async def audit_refusal(request: Request, error: ApiError) -> None:
    """Record that an officer was refused by role, or asked for something that is not in
    their prison. Never changes the answer."""
    officer: Officer | None = getattr(request.state, "officer", None)
    path = request.url.path
    refused = error.status == 403 or error.status == 404 and error.detail == "Not found"
    if (officer is None or not refused or path.startswith(SELF_AUDITED) or path.endswith("/help")
            or error.extra.get("code") == "unknown_inmate"):
        return
    try:
        async with transaction(request.app.state.sessions) as s:
            await audit.append(s, officer.id, "access_refused", f"path:{path[:120]}",
                               {"method": request.method, "status": error.status})
    except Exception:
        log.exception("a refusal could not be audited")


class Accepted(BaseModel):
    callId: str
    status: str


# The handler reads the form itself, after the sign-in check, so the request
# body is described here for /openapi.json.
UPLOAD_BODY: dict[str, Any] = {"requestBody": {"required": True, "content": {
    "multipart/form-data": {"schema": {
        "type": "object", "required": ["file", "authorityRef", "notLegalCall"],
        "properties": {
            "file": {"type": "string", "format": "binary"},
            "authorityRef": {"type": "string"},
            "notLegalCall": {"type": "string", "enum": ["true"]},
            "recordedAt": {"type": "string", "format": "date-time"},
            "confirmSeparate": {"type": "string", "enum": ["true"]}}}}}},
    "parameters": [{"name": "Idempotency-Key", "in": "header", "required": True,
                    "schema": {"type": "string", "format": "uuid"}}]}


def create_app(settings: Settings | None = None, queue: JobQueue | None = None,
               rooms: Rooms | None = None) -> FastAPI:
    cfg = settings or Settings()
    if cfg.dev_auth and cfg.app_env != "development":
        raise RuntimeError("DEV_AUTH is allowed only with APP_ENV=development.")
    docs = cfg.dev_auth or cfg.api_docs
    if docs and cfg.app_env != "development":
        raise RuntimeError("API_DOCS is allowed only with APP_ENV=development.")
    check_url(cfg)
    check_origin(cfg)
    store = audio_store(cfg)  # no start with a key file that cannot be used

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = make_app_engine(cfg.database_url, API_ROLE)
        try:
            await verify(engine)  # no start without a checked role
        except BaseException:
            await engine.dispose()
            raise
        app.state.sessions = make_sessions(engine)
        app.state.uploads = UploadService(
            store, ApiCalls(app.state.sessions),
            queue or make_queue(cfg.redis_url, cfg.state_path), cfg.max_upload_bytes)
        app.state.file_names = {}  # of recordings, once read
        app.state.rooms = rooms or LiveKitRooms(cfg)
        app.state.hashing = asyncio.Semaphore(2)  # integrity checks at one time
        watchdog = asyncio.create_task(
            watch_live_calls(cfg, ApiLive(app.state.sessions), app.state.rooms))
        yield
        watchdog.cancel()
        await app.state.rooms.close()
        await engine.dispose()

    # The list of routes is for developers. Hiding it protects nothing by itself: every
    # route checks the officer.
    app = FastAPI(title="VIGILVOICE", docs_url="/docs" if docs else None,
                  redoc_url="/redoc" if docs else None,
                  openapi_url="/openapi.json" if docs else None, lifespan=lifespan)
    app.state.settings = cfg
    app.state.sign_ins = Failures(cfg.login_address_failures, cfg.login_lock_minutes * 60)
    app.add_middleware(BodyLimit, path="/v1/recordings", max_bytes=cfg.max_upload_bytes)
    # One origin, and no cookies across origins: a dashboard that signs in is served
    # from this origin, or through a development proxy that forwards /v1 here.
    if cfg.dashboard_origin:
        dev_header = ["x-dev-officer"] if cfg.dev_auth else []
        app.add_middleware(CORSMiddleware, allow_origins=[cfg.dashboard_origin],
                           allow_methods=["GET", "POST"], allow_credentials=False,
                           allow_headers=["content-type", "idempotency-key", *dev_header])
    if cfg.dev_auth:
        log.warning("DEV_AUTH is on. Anyone on this machine can upload.")

    app.include_router(auth_router)
    app.include_router(transcript_router)
    app.include_router(recording_router)
    app.include_router(live_ws_router)
    app.include_router(live_router)
    app.include_router(live_status_router)
    app.include_router(code_word_router)
    app.include_router(live_general_router)
    app.include_router(device_router)
    app.include_router(call_page_router)
    app.include_router(detection_router)
    app.include_router(detection_calls_router)
    app.include_router(intelligence_router)
    app.include_router(translation_router)
    app.include_router(alert_router)
    app.include_router(help_router)
    app.include_router(incident_router)
    app.include_router(dashboard_router)

    @app.middleware("http")
    async def no_store(request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        if request.url.path.startswith("/v1/"):  # evidence and names are never cached
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(ApiError)
    async def api_error(request: Request, error: ApiError) -> JSONResponse:
        await audit_refusal(request, error)
        return JSONResponse({"detail": error.detail, **error.extra},
                            status_code=error.status)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, error: RequestValidationError) -> JSONResponse:
        """FastAPI's own list, without what was sent: that may be a remark or a name."""
        return JSONResponse({"detail": [{k: e[k] for k in ("type", "loc", "msg")}
                                        for e in error.errors()]}, status_code=422)

    async def broken(request: Request, error: Exception) -> JSONResponse:
        """What no route expected. The log has the details, the answer has none. SQL
        errors are logged by type only, because their text can hold the values."""
        if isinstance(error, (DBAPIError, PoolTimeout, OSError)):
            log.error("%s: %s", request.url.path, type(error).__name__)
            return JSONResponse({"detail": UNAVAILABLE}, status_code=503)
        return JSONResponse({"detail": FAILED}, status_code=500)

    for kind in (DBAPIError, PoolTimeout, OSError, Exception):
        app.add_exception_handler(kind, broken)

    @app.get("/v1/version")
    async def version(request: Request) -> dict[str, Any]:
        """Which code answers, for a screen or an operator. `outdated` names the services that
        run beside this one with other code. Nothing here is about a call or a person."""
        beats = {kind: latest(cfg.state_path, kind, cfg.worker_stale_s)
                 for kind in ("live", "detection", "bridge")}
        now = datetime.now(UTC)
        alive = {k: b for k, b in beats.items() if b and b.alive(now, cfg.worker_stale_s)}
        return {"contract": build.CONTRACT, "build": build.BUILD,
                "startedAt": build.STARTED.isoformat(),
                "services": {k: k in alive for k in beats},
                "outdated": sorted(k for k, b in alive.items() if b.build != build.BUILD)}

    @app.get("/v1/ready")
    async def ready(request: Request) -> dict[str, bool]:
        """For a start-up script or a proxy: the API answers and reaches its database."""
        try:
            await verify(request.app.state.sessions.kw["bind"])
        except Exception:
            raise ApiError(503, UNAVAILABLE) from None
        return {"ready": True}

    @app.post("/v1/recordings", status_code=202, openapi_extra=UPLOAD_BODY)
    async def upload(request: Request, officer: Officer = Depends(require_uploader)) -> Accepted:
        key = parse_key(request.headers.get("idempotency-key"))
        async with request.form(max_files=1, max_fields=4) as form:
            file = form.get("file")
            if not isinstance(file, UploadFile):
                raise ApiError(422, "Choose a recording to upload.")
            recorded_at = form.get("recordedAt")
            record = await request.app.state.uploads.accept(
                officer, file.file,
                str(form.get("authorityRef") or ""), str(form.get("notLegalCall") or ""),
                str(recorded_at) if recorded_at else None, key,
                form.get("confirmSeparate") == "true", file.filename)
        return Accepted(callId=str(record.id), status=record.status)

    return app


app = create_app()
