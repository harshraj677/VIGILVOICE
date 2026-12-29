"""The browser call page, /call: five fixed files from web/, and nothing secret in them.

An officer signs in on it, chooses a contact and gives each party a link. A party's
link carries its room token after the #, which browsers do not send to a server.
"""

from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, Request
from fastapi.responses import Response

from .errors import ApiError

router = APIRouter()
WEB = Path(__file__).parent / "web"
FILES = {"call.js": "text/javascript", "call-words.js": "text/javascript", "call.css": "text/css",
         "livekit-client.umd.js": "text/javascript"}


def headers(livekit_url: str) -> dict[str, str]:
    """Only our own scripts, and connections only to this service and LiveKit."""
    url = urlsplit(livekit_url)
    secure = url.scheme == "wss"
    livekit = (f" {url.scheme}://{url.netloc} http{'s' if secure else ''}://{url.netloc}"
               if url.netloc else "")
    return {
        "Content-Security-Policy":
            "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
            f"connect-src 'self'{livekit}; media-src 'self' blob:; form-action 'none'; "
            "base-uri 'none'; frame-ancestors 'none'",
        "Permissions-Policy": "microphone=(self), camera=(), geolocation=()",
        "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY", "Cache-Control": "no-store"}


@router.get("/call", include_in_schema=False)
async def page(request: Request) -> Response:
    return Response((WEB / "call.html").read_bytes(), media_type="text/html; charset=utf-8",
                    headers=headers(request.app.state.settings.livekit_url))


@router.get("/call/{name}", include_in_schema=False)
async def file(name: str) -> Response:
    if name not in FILES:
        raise ApiError(404, "Not found")
    return Response((WEB / name).read_bytes(), media_type=f"{FILES[name]}; charset=utf-8",
                    headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-cache"})
