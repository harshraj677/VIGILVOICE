"""Sarvam AI, the second provider: what its three parts share, recorded files (Saaras v4,
Batch API) and threat detection (Sarvam 105B). Live speech is in sarvam_live.py.
Design, prices and measurements: docs/AI_PROVIDERS.md.

Contracts read on docs.sarvam.ai and tried for real, with synthetic speech and text, on
29 December 2026. Nothing here keeps or logs the provider's error message, which may quote
what was sent, or a storage address, which is a password for the file it names.
"""

import asyncio
import json
import logging
import re
from pathlib import Path
from time import monotonic
from typing import Any
from urllib.parse import urlsplit

import httpx

from .config import Settings
from .detection import (PROMPT_VERSION, FullOutput, Output, ProviderFailure, Reply, Window,
                        ask_for_all, inline, instructions)
from .transcribe import (InvalidResponse, RateLimited, RejectedAudio, ServiceUnavailable,
                         TransientError, Transcription, Word)

PROVIDER = "sarvam"
API = "https://api.sarvam.ai"
KEY_HEADER = "api-subscription-key"
# httpx logs each address at INFO, and those of the Batch API's storage hold a signature.
logging.getLogger("httpx").setLevel(logging.WARNING)

CREDIT = ("insufficient_quota", "seat_budget_exhausted")
KEY = ("invalid_api_key", "authentication_error", "invalid_subscription_key")
REFUSED = ("invalid_request", "invalid_model", "unprocessable_entity", "not_found")


def has_key(cfg: Settings) -> bool:
    return bool(cfg.sarvam_api_key.get_secret_value())


def kind_of(status: int | None, code: str = "") -> tuple[str, str]:
    """(kind, code to store). kind: auth, rate, refused or transient. An empty balance is
    of kind auth: no retry helps, a person must act."""
    code = code.lower()
    if status == 402 or code.startswith(CREDIT):
        return "auth", f"credits:{status}"
    if status in (401, 403) or code.startswith(KEY):
        return "auth", f"auth:{status}"
    if status == 429 or "rate_limit" in code:
        return "rate", f"rate_limited:{status}"
    if status in (400, 404, 413, 415, 422) or code.startswith(REFUSED):
        return "refused", f"refused:{status}"
    return "transient", f"transient:{status or 'connection'}"


def error_code(response: httpx.Response) -> str:
    """The provider's own code, a fixed word. Never its message."""
    try:
        code = response.json()["error"]["code"]
    except (ValueError, KeyError, TypeError):
        return ""
    return code if isinstance(code, str) else ""


def make_client(cfg: Settings, timeout_s: float, base_url: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=base_url, timeout=timeout_s,
                             headers={KEY_HEADER: cfg.sarvam_api_key.get_secret_value()})


# Recorded files

JOBS = "/speech-to-text/job/v1"
POLL_S = 5.0  # Sarvam asks for no more; pay as you go allows 20 batch requests a minute
STATUS_TRIES = 5  # a job already paid for is not given up for one failed look
SCRIPTS = ((0x0900, 0x097F, "hi-IN"), (0x0C80, 0x0CFF, "kn-IN"))
SAME_SCRIPT = {"hi-IN": ("hi-IN", "mr-IN", "ne-IN", "kok-IN", "sa-IN", "mai-IN", "doi-IN",
                         "brx-IN", "sd-IN", "ks-IN"), "kn-IN": ("kn-IN",)}


def language_of(text: str, whole: str | None) -> str | None:
    """A word's language. Batch names one for the whole file, which is wrong for part of a
    mixed call, so the script decides where it can."""
    for first, last, code in SCRIPTS:
        if any(first <= ord(ch) <= last for ch in text):
            return whole if whole in SAME_SCRIPT[code] else code
    if any(ch.isascii() and ch.isalpha() for ch in text):
        return "en-IN"
    return whole


def ms(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value < 1e6:
        raise InvalidResponse("a time is not understood")
    return round(value * 1000)


def timed(items: list[Any]) -> list[tuple[str, int, int, bool]]:
    """(text, start, end, was timed). A word that could not be timed is placed between its
    neighbours, never dropped."""
    found: list[tuple[str, int | None, int | None]] = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("text"), str):
            raise InvalidResponse("a word is not understood")
        if item["text"].strip():
            start, end = ms(item.get("start")), ms(item.get("end"))
            if start is not None and end is not None and end < start:
                raise InvalidResponse("a word ends before it starts")
            found.append((item["text"].strip(), start, end))
    words, reached = [], 0
    for i, (text, start, end) in enumerate(found):
        if start is None or end is None:
            begin = max(reached, start or 0)
            after = next((s for _, s, _ in found[i + 1:] if s is not None), begin)
            words.append((text, begin, max(after, begin), False))
        else:
            words.append((text, start, end, True))
        reached = max(reached, words[-1][2])
    return words


def words_of(answer: Any) -> list[Word]:
    if not isinstance(answer, dict) or not isinstance(answer.get("transcript"), str):
        raise InvalidResponse("the transcript is missing")
    if not isinstance(listed := answer.get("words") or [], list):
        raise InvalidResponse("the words are not a list")
    words = timed(listed)
    if answer["transcript"].strip() and not words:
        raise InvalidResponse("the words have no times")
    turns = []
    for turn in (answer.get("diarized_transcript") or {}).get("entries") or []:
        start, end = ms(turn.get("start_time_seconds")), ms(turn.get("end_time_seconds"))
        if start is not None and end is not None and turn.get("speaker_id") is not None:
            turns.append((start, end, str(turn["speaker_id"])))

    def speaker(at: float) -> str | None:
        """Who speaks then, or the nearest turn: the two lists are timed apart."""
        return min(turns, key=lambda t: max(t[0] - at, at - t[1], 0))[2] if turns else None

    whole = answer.get("language_code")
    return [Word(text=text, start_ms=start, end_ms=end, speaker=speaker((start + end) / 2),
                 language=language_of(text, whole if isinstance(whole, str) else None))
            for text, start, end, _ in words]


def one_language(codes: str, unknown: str) -> str:
    """Sarvam takes one language or none. With several hints it must find out itself."""
    listed = [c.strip() for c in codes.split(",") if c.strip()]
    return listed[0] if len(listed) == 1 else unknown


class SarvamFileTranscriber:
    """The Batch API, also for short parts: the direct one takes at most 30 seconds of audio
    and cannot tell speakers apart. The audio is held in Sarvam's storage for the job."""

    provider = PROVIDER

    def __init__(self, cfg: Settings, base_url: str = API, poll_s: float = POLL_S) -> None:
        self.cfg, self.base_url, self.poll_s = cfg, base_url, poll_s
        self.model_name = cfg.sarvam_stt_model
        self.ready = has_key(cfg) and cfg.sarvam_file_enabled

    def _raise(self, response: httpx.Response) -> None:
        if response.is_success:
            return
        kind, code = kind_of(response.status_code, error_code(response))
        if kind == "rate":
            wait = response.headers.get("retry-after", "")
            raise RateLimited(float(wait) if re.fullmatch(r"\d{1,4}", wait)
                              else self.cfg.transcription_retry_s)
        if kind == "auth" or response.status_code == 404:
            raise ServiceUnavailable(code)
        raise RejectedAudio(code) if kind == "refused" else TransientError(code)

    async def _ask(self, client: httpx.AsyncClient, method: str, path: str,
                   tries: int = 1, **body: Any) -> dict[str, Any]:
        """tries: for what comes after the job was paid for."""
        for attempt in range(1, tries + 1):
            try:
                response = await client.request(method, path, json=body or None)
                self._raise(response)
                answer = response.json()
                if not isinstance(answer, dict):
                    raise InvalidResponse("the answer is not an object")
                return answer
            except (httpx.HTTPError, TransientError) as e:  # a rate limit is one too
                if attempt == tries:
                    raise e if isinstance(e, TransientError) else TransientError(
                        f"transient:{type(e).__name__}") from None
                await asyncio.sleep(max(self.poll_s * attempt, getattr(e, "retry_after_s", 0)))
            except ValueError:
                raise InvalidResponse("the answer is not JSON") from None
        raise AssertionError("unreachable")

    async def _storage(self, method: str, listed: Any, name: str,
                       content: bytes | None = None) -> bytes:
        """The file itself goes to and from a signed address. It is never sent our key."""
        try:
            url = str(listed[name]["file_url"])
        except (KeyError, TypeError):
            raise InvalidResponse("no address for the file") from None
        if urlsplit(url).scheme != "https" and self.base_url == API:
            raise InvalidResponse("the address for the file is not secure")
        headers = {"content-type": "audio/wav", "x-ms-blob-type": "BlockBlob"} if content else {}
        try:
            async with httpx.AsyncClient(timeout=self.cfg.transcription_timeout_s) as plain:
                response = await plain.request(method, url, content=content, headers=headers)
        except httpx.HTTPError as e:
            raise TransientError(f"storage:{type(e).__name__}") from None
        if not response.is_success:
            raise TransientError(f"storage:{response.status_code}")
        return response.content

    async def transcribe(self, wav: Path) -> Transcription:
        audio = await asyncio.to_thread(wav.read_bytes)
        cfg = self.cfg
        async with make_client(cfg, 60, self.base_url) as client:
            job = await self._ask(client, "POST", JOBS, job_parameters={
                "model": self.model_name, "mode": cfg.sarvam_stt_mode,
                "language_code": one_language(cfg.file_language_codes, "unknown"),
                "timestamp_granularity": "word", "with_diarization": True})
            job_id = job.get("job_id")
            if not isinstance(job_id, str) or not re.fullmatch(r"[\w-]{1,80}", job_id):
                raise InvalidResponse("no job was made")
            up = await self._ask(client, "POST", f"{JOBS}/upload-files", 3, job_id=job_id,
                                 files=["part.wav"])
            await self._storage("PUT", up.get("upload_urls"), "part.wav", audio)
            await self._ask(client, "POST", f"{JOBS}/{job_id}/start")
            name = await self._finished(client, job_id)
            down = await self._ask(client, "POST", f"{JOBS}/download-files", STATUS_TRIES,
                                   job_id=job_id, files=[name])
        answer = await self._storage("GET", down.get("download_urls"), name)
        try:
            return Transcription(words=words_of(json.loads(answer)), request_id=job_id)
        except (ValueError, AttributeError, TypeError):
            raise InvalidResponse("the transcript is not understood") from None

    async def _finished(self, client: httpx.AsyncClient, job_id: str) -> str:
        """Wait for the job. The worker's own time limit ends it."""
        until = monotonic() + self.cfg.transcription_timeout_s
        while monotonic() < until:
            await asyncio.sleep(self.poll_s)
            state = await self._ask(client, "GET", f"{JOBS}/{job_id}/status", STATUS_TRIES)
            if state.get("job_state") == "Failed":
                raise TransientError("job_failed")
            if state.get("job_state") == "Completed":
                try:
                    return str(state["job_details"][0]["outputs"][0]["file_name"])
                except (KeyError, IndexError, TypeError):
                    raise TransientError("job_without_output") from None
        raise TransientError("job_timeout")


# Threat detection

NOTE = """
Also: blackmail (a demand with a threat to reveal or withhold something) is coercion. Violence
threatened against a person is a threat, also when a demand or condition comes with it.
Coordination that hides its purpose belongs to planned_violence, escape or
prohibited_activity, whichever its words point to. Vague or private talk alone is no finding.
An exaggeration both people laugh at, among friendly plans ("forget my shirt and I will murder
you, ha ha" - "ha ha, fine"), is no finding. Laughter by the speaker alone excuses nothing:
with a demand, a weapon, or a frightened or silent listener, it is a threat.

Reply with ONE JSON object and nothing else: no Markdown, no text before or after it. If
nothing qualifies, `findings` is an empty list. Copy quotes letter for letter. It must match this
JSON Schema:
"""


class SarvamClassifier:
    """Sarvam 105B through Chat Completions v2.

    The schema is in the prompt, not in `response_format`: with a strict schema the model did
    not reason at all (0 reasoning tokens) and found nothing in a threat with a pistol, where
    with it in the prompt it did. The reply is validated like any other (detection.check)."""

    provider = PROVIDER
    prompt_version = f"{PROMPT_VERSION}-s1"

    def __init__(self, cfg: Settings, base_url: str = API) -> None:
        self.cfg, self.base_url = cfg, base_url
        self.model_name = cfg.sarvam_llm_model
        self.schemas = {full: json.dumps(ask_for_all(inline(kind.model_json_schema())),
                                         separators=(",", ":"))
                        for full, kind in ((False, Output), (True, FullOutput))}

    async def classify(self, window: Window) -> Reply:
        system = instructions(window) + "\n" + NOTE + self.schemas[window.full]
        body = {"model": self.model_name, "temperature": 0, "reasoning_effort": "low",
                "max_tokens": self.cfg.sarvam_llm_max_tokens,  # its reasoning counts too
                "messages": [{"role": "system", "content": system},
                             {"role": "user", "content": window.payload()}]}
        try:
            async with make_client(self.cfg, self.cfg.detection_timeout_s,
                                   self.base_url) as client:
                response = await client.post("/v2/chat/completions", json=body)
        except httpx.HTTPError as e:
            raise ProviderFailure("transient", f"transient:{type(e).__name__}") from None
        if not response.is_success:
            raise ProviderFailure(*kind_of(response.status_code, error_code(response)))
        try:
            answer = response.json()
            choice, usage = answer["choices"][0], answer.get("usage") or {}
            text, why = choice["message"].get("content") or "", choice.get("finish_reason")
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise ProviderFailure("transient", "transient:answer") from None
        if why == "content_filter":
            raise ProviderFailure("blocked", "blocked:content_filter")
        if why == "length":  # cut off: not an answer, and never "nothing found"
            raise ProviderFailure("transient", "transient:length")
        return Reply(text=unfenced(text), request_id=answer.get("id"),
                     input_tokens=usage.get("prompt_tokens"),
                     output_tokens=usage.get("completion_tokens"))


def unfenced(text: str) -> str:
    """Without a Markdown fence around the whole. Anything else unexpected is refused later."""
    match = re.fullmatch(r"\s*```(?:json)?\s*(.*?)\s*```\s*", text, re.S)
    return match[1] if match else text
