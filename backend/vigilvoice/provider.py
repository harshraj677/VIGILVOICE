"""What the workers do when a provider refuses the key, the project or the model.

401, 403 and 404 are faults of the setup. No recording is to blame, and asking again at
once cannot help. So the work stays queued, the worker keeps running, System health names
the fault, and only a few more requests are made to see whether it is gone. After that the
worker asks no more until it is started again, as its settings are read only then.
"""
from __future__ import annotations

import json
import re

REFUSAL_WAITS_S = (600.0, 1800.0, 3600.0)  # PROPOSED: at most 4 requests in all
RETRY_AFTER = re.compile(r"retry(?:_?delay\W+|\s+in\s+)(\d+(?:\.\d+)?)\s*s")


def read_error(error: BaseException) -> tuple[int | None, str]:
    """The HTTP status and the provider's words in lower case. The words are for matching
    only: they may repeat what was sent, so they are never stored, logged or shown."""
    status = next((v for name in ("status_code", "code")
                   if isinstance(v := getattr(error, name, None), int)), None)
    parts = [v for name in ("body", "details", "message")
             if (v := getattr(error, name, None)) is not None]
    return status, json.dumps(parts, default=str, ensure_ascii=False).lower() if parts else ""


def setup_fault(status: int | None, words: str) -> str | None:
    """A code for a fault that only a change of the setup can fix. None: something else."""
    if status in (401, 403) or "api key" in words or "api_key" in words \
            or "permission_denied" in words or "unauthenticated" in words:
        return f"auth:{status}"
    return "model:404" if status == 404 else None


def retry_after(words: str) -> float | None:
    """How long Google asks us to wait, if it says so."""
    found = RETRY_AFTER.search(words)
    return float(found[1]) if found else None


class Refusals:
    """Counts refusals in a row. `next_wait` is infinite once asking again is pointless."""

    def __init__(self) -> None:
        self.count = 0

    def next_wait(self) -> float:
        self.count += 1
        waits = REFUSAL_WAITS_S
        return waits[self.count - 1] if self.count <= len(waits) else float("inf")

    def clear(self) -> None:
        self.count = 0


def named(code: str, provider: str) -> str:
    """The code with its provider in front, except Google's: those came first."""
    return code if provider == "google" else f"{provider}_{code}"


def explain(code: str) -> str:
    """A fault in words an administrator can act on. Never a key or a provider's message."""
    if code.startswith("sarvam_"):
        return _of_sarvam(code.removeprefix("sarvam_"))
    kind, _, status = code.partition(":")
    if kind == "auth" and status == "403":
        return ("Google does not let this API key use the service (403). Check the key's project, "
                "its permissions and billing, then start the worker again.")
    if kind == "auth":
        number = f" ({status})" if status.isdigit() else ""
        return (f"Google refused the API key{number}. Check GEMINI_API_KEY, then start the worker "
                "again.")
    if kind == "model" or status == "404":
        return ("Google does not know the model that is set (404). Check the model name in the "
                "settings, then start the worker again.")
    if kind == "refused":
        return ("Google refuses every request as not valid. Check the model name and the settings, "
                "then start the worker again.")
    return {"no_transcriber": "Transcription of recordings is not set up. Set GEMINI_API_KEY and "
                              "GEMINI_FILE_ENABLED, then start the worker again.",
            "no_tool": "ffmpeg was not found, so recordings cannot be prepared.",
            "no_recording_key": "The key that opens the stored recordings is not available.",
            }.get(code, "The service is not set up correctly. See the worker's log.")


def _of_sarvam(code: str) -> str:
    kind = code.partition(":")[0]
    if kind == "auth":
        return ("Sarvam refused the API key. Check SARVAM_API_KEY, then start the worker "
                "again.")
    if kind == "credits":
        return "The Sarvam account has no credit left. Add credit, then start the worker again."
    return ("Sarvam refuses every request as not valid. Check the model name and the settings, "
            "then start the worker again.")
