"""Stop an oversized request while it arrives, before it fills the disk or the memory.

A JSON body is read before the officer is looked up, so without a limit anyone could make
the service hold as much as they send. Only the upload route may receive more than SMALL.
"""

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .errors import REQUEST_TOO_LARGE, TOO_LARGE

FORM_OVERHEAD = 64 * 1024  # multipart boundaries and the text fields
SMALL = 64 * 1024  # the longest text field is 5000 characters


class BodyTooLarge(Exception):
    pass


class BodyLimit:
    def __init__(self, app: ASGIApp, path: str, max_bytes: int) -> None:
        self.app, self.path, self.max_bytes = app, path, max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        upload = scope["path"] == self.path
        limit = self.max_bytes + FORM_OVERHEAD if upload else SMALL
        reply = JSONResponse({"detail": TOO_LARGE if upload else REQUEST_TOO_LARGE},
                             status_code=413)
        length = dict(scope["headers"]).get(b"content-length", b"")
        if length.isdigit() and int(length) > limit:
            await reply(scope, receive, send)
            return
        seen, over, started = 0, False, False

        async def counted() -> Message:
            nonlocal seen, over
            message = await receive()
            seen += len(message.get("body", b""))
            if seen > limit:
                over = True
                raise BodyTooLarge
            return message

        async def answer(message: Message) -> None:
            """FastAPI turns the exception into its own 400: ours is sent instead."""
            nonlocal started
            if over and not started:
                return
            started = True
            await send(message)

        try:
            await self.app(scope, counted, answer)
        except BodyTooLarge:
            pass
        if over and not started:
            await reply(scope, receive, send)
