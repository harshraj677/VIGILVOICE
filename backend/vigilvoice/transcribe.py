"""Speech to text for recorded files: the interface the worker uses.

PENDING (M1-07, M1-18, gaps G22 and G24): the Gemini client. Nothing here calls
any outside service.
"""

from pathlib import Path
from typing import Protocol

from pydantic import BaseModel


class Word(BaseModel):
    text: str
    start_ms: int
    end_ms: int
    speaker: str | None = None  # as the provider labels it, within one request
    language: str | None = None


class Transcription(BaseModel):
    words: list[Word]  # times count from the start of the part that was sent
    request_id: str | None = None


class TranscriberNotConfigured(Exception):
    pass


class ServiceUnavailable(Exception):
    """Refused for a reason no retry fixes: key, billing or model. Stops the worker."""


class TransientError(Exception):
    """Timeout, lost connection or server error. Try the part again later."""


class RateLimited(TransientError):
    def __init__(self, retry_after_s: float) -> None:
        super().__init__("rate limited")
        self.retry_after_s = retry_after_s


class InvalidResponse(Exception):
    """The answer cannot be used. Tried once more, then the part fails."""


class RejectedAudio(Exception):
    """The provider will never accept this part."""


class Transcriber(Protocol):
    provider: str
    model_name: str
    ready: bool  # False: no request can be made

    async def transcribe(self, wav: Path) -> Transcription: ...


class PendingTranscriber:
    provider = "none"
    model_name = "not-connected"
    ready = False

    async def transcribe(self, wav: Path) -> Transcription:
        raise TranscriberNotConfigured("Gemini transcription is not connected yet")
