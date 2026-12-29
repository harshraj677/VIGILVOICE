"""Speech to text for recorded files with Gemini (`gemini-transcribe-1`).

One request per part, through the Interactions API, with the audio inline. Word
times and speaker labels come back as `word_info` annotations on the text.

Tried for real on 29 December 2026 with synthetic speech: 2 and 4 minute parts
were answered in 5 to 12 seconds; 5.5, 7 and 14 minute parts (WAV and FLAC) were
refused with 503 "high demand" every time, while small requests sent between them
succeeded. Hence SPLIT_SECONDS defaults to 235. Google documents files of up to 8
hours; that was not what we saw.

Nothing here keeps the provider's error message: it may quote what was sent.
"""

import asyncio
import base64
import json
import re
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types

from .config import Settings
from .transcribe import (InvalidResponse, RateLimited, RejectedAudio, ServiceUnavailable,
                         TransientError, Transcription, Word)

PROVIDER = "google"
OFFSET = re.compile(r"^(\d+(?:\.\d+)?)s$")


def file_configured(cfg: Settings) -> bool:
    return cfg.gemini_file_enabled and bool(cfg.gemini_api_key.get_secret_value())


def offset_ms(value: Any) -> int:
    """'1.250s' -> 1250."""
    match = OFFSET.match(value) if isinstance(value, str) else None
    if match is None:
        raise InvalidResponse("a word time is missing or not understood")
    return round(float(match.group(1)) * 1000)


def words_of(interaction: Any) -> list[Word]:
    """The words of every text block the model returned, in order."""
    words: list[Word] = []
    for step in getattr(interaction, "steps", None) or []:
        if getattr(step, "type", None) != "model_output":
            continue
        for content in getattr(step, "content", None) or []:
            if getattr(content, "type", None) != "text":
                continue
            for note in getattr(content, "annotations", None) or []:
                if getattr(note, "type", None) != "word_info":
                    continue
                text = (getattr(note, "text", None) or "").strip()
                if not text:
                    continue
                start, end = (offset_ms(getattr(note, "start_offset", None)),
                              offset_ms(getattr(note, "end_offset", None)))
                if end < start:
                    raise InvalidResponse("a word ends before it starts")
                words.append(Word(text=text, start_ms=start, end_ms=end,
                                  speaker=getattr(note, "speaker", None),
                                  language=getattr(note, "language_code", None)))
    return words


def classify(error: BaseException, rate_wait_s: float) -> Exception:
    """The worker's error for a provider error, without its message."""
    status = getattr(error, "status_code", None)
    body = getattr(error, "body", None)
    words = json.dumps(body, default=str).lower() if body is not None else ""
    if status == 429 or "resource_exhausted" in words:
        return RateLimited(rate_wait_s)
    if status in (401, 403) or "api key" in words or "permission_denied" in words:
        return ServiceUnavailable(f"auth:{status}")
    if status in (400, 413, 415, 422):
        return RejectedAudio(f"refused:{status}")
    if status == 404:  # an unknown model: no retry helps
        return ServiceUnavailable("model:404")
    return TransientError(f"transient:{status if status else type(error).__name__}")


class GeminiFileTranscriber:
    provider = PROVIDER

    def __init__(self, cfg: Settings, client: genai.Client | None = None) -> None:
        self.cfg = cfg
        self.model_name = cfg.gemini_file_model
        self.ready = file_configured(cfg)
        self.languages = [c.strip() for c in cfg.file_language_codes.split(",") if c.strip()]
        self.client = client or genai.Client(
            api_key=cfg.gemini_api_key.get_secret_value(),
            http_options=types.HttpOptions(
                api_version="v1beta", timeout=int(cfg.transcription_timeout_s * 1000),
                retry_options=types.HttpRetryOptions(attempts=1)))  # the worker retries

    async def transcribe(self, wav: Path) -> Transcription:
        data = await asyncio.to_thread(wav.read_bytes)
        config: dict[str, Any] = {"timestamp_granularities": ["word"],
                                  "diarization_mode": "speaker"}
        if self.languages:
            config["language_codes"] = self.languages
        try:
            interaction: Any = await self.client.aio.interactions.create(
                model=self.model_name,
                input=[{"type": "audio", "mime_type": "audio/wav",
                        "data": base64.b64encode(data).decode("ascii")}],
                generation_config={"transcription_config": config})
        except Exception as e:
            raise classify(e, self.cfg.transcription_retry_s) from None
        if getattr(interaction, "status", None) not in (None, "completed"):
            raise TransientError(f"status:{interaction.status}")
        return Transcription(words=words_of(interaction), request_id=interaction.id)
