"""Which AI provider does what. Everything that starts a worker or reports on one asks here.

AI_PROVIDER names one for everything. TRANSCRIPTION_PROVIDER and DETECTION_PROVIDER choose
apart. AI_FALLBACK_PROVIDER, empty unless set, names one to turn to when the first fails: it
means that call audio and text may go to both companies.

A provider is used only if it is set up: its key, and its own switches.
"""

import logging
from dataclasses import replace
from time import monotonic
from typing import Literal

from .config import Settings
from .detection import Classifier, GeminiClassifier
from .detection import detection_configured as gemini_detects
from .gemini_file import GeminiFileTranscriber, file_configured
from .gemini_live import GeminiLiveTranscriber, StreamRecords, gemini_configured
from .live_pipeline import (AudioChunk, LiveResult, LiveStream, LiveTranscriber, Output,
                            PendingLiveTranscriber, RateLimited, TranscriptionStopped)
from .sarvam import SarvamClassifier, SarvamFileTranscriber, has_key
from .sarvam_live import SarvamLiveTranscriber, live_configured
from .threat_cues import use_code_words
from .transcribe import PendingTranscriber, Transcriber

log = logging.getLogger(__name__)
Task = Literal["live", "file", "detection"]
STAND_IN = "stand-in"


def configured(cfg: Settings, name: str, task: Task) -> bool:
    if name == "SARVAM":
        return {"live": live_configured(cfg), "file": has_key(cfg) and cfg.sarvam_file_enabled,
                "detection": has_key(cfg) and cfg.detection_enabled}[task]
    return {"live": gemini_configured, "file": file_configured,
            "detection": gemini_detects}[task](cfg)


def chosen(cfg: Settings, task: Task) -> str:
    own = cfg.detection_provider if task == "detection" else cfg.transcription_provider
    return own or cfg.ai_provider


def usable(cfg: Settings, task: Task) -> list[str]:
    """The provider to use, then the one to fall back on, without any that is not set up."""
    names = [chosen(cfg, task)]
    if cfg.ai_fallback_provider and cfg.ai_fallback_provider not in names:
        names.append(cfg.ai_fallback_provider)
    return [n for n in names if configured(cfg, n, task)]


def switched_on(cfg: Settings, task: Task) -> bool:
    """What the settings ask for, even if a key is missing. A screen that called that
    "switched off" would hide the mistake."""
    if chosen(cfg, task) == "SARVAM":
        on = {"live": cfg.sarvam_live_enabled, "file": cfg.sarvam_file_enabled,
              "detection": cfg.detection_enabled}
    else:
        on = {"live": cfg.gemini_live_enabled, "file": cfg.gemini_file_enabled,
              "detection": cfg.detection_enabled}
    return on[task] or bool(usable(cfg, task))


def model_of(cfg: Settings, task: Task, name: str | None = None) -> str:
    if (name or next(iter(usable(cfg, task)), chosen(cfg, task))) == "SARVAM":
        return cfg.sarvam_llm_model if task == "detection" else cfg.sarvam_stt_model
    return {"live": cfg.gemini_live_model, "file": cfg.gemini_file_model,
            "detection": cfg.detection_model}[task]


def stand_ins(cfg: Settings) -> bool:
    """Do local stand-ins answer instead of a real AI? Demos and tests name their models so.
    The name is stored with each transcript and finding, and the dashboard marks them by it."""
    tasks: tuple[Task, ...] = ("live", "detection")
    return any(STAND_IN in model_of(cfg, task) for task in tasks)


def detector_identity(cfg: Settings) -> tuple[str, str, str]:
    """(provider, model, prompt version) a job is queued for. Needs no key."""
    name = next(iter(usable(cfg, "detection")), chosen(cfg, "detection"))
    kind = SarvamClassifier if name == "SARVAM" else GeminiClassifier
    return kind.provider, model_of(cfg, "detection", name), kind.prompt_version


def make_classifiers(cfg: Settings) -> list[Classifier]:
    use_code_words(cfg.code_words_file)
    return [SarvamClassifier(cfg) if n == "SARVAM" else GeminiClassifier(cfg)
            for n in usable(cfg, "detection")]


def make_file_transcribers(cfg: Settings) -> list[Transcriber]:
    return [SarvamFileTranscriber(cfg) if n == "SARVAM" else GeminiFileTranscriber(cfg)
            for n in usable(cfg, "file")] or [PendingTranscriber()]


def make_live(cfg: Settings, records: StreamRecords) -> LiveTranscriber:
    found: list[LiveTranscriber] = [
        SarvamLiveTranscriber(cfg, records) if n == "SARVAM"
        else GeminiLiveTranscriber(cfg, records) for n in usable(cfg, "live")]
    if not found:
        return PendingLiveTranscriber("no_key" if switched_on(cfg, "live") else "switched_off")
    return FallbackLive(found[0], found[1], cfg.live_cooldown_s) if len(found) > 1 else found[0]


class StreamLost(Exception):
    """The first provider gave up in the middle. The pipeline opens a new session, which
    hears again what was not answered, and that one may be with the other provider."""


OPEN_TRIES = 2  # failures in a row to open a session before the other provider is asked


class FallbackLive:
    """Two live providers as one. Each new session asks the first one again, so a call goes
    back to it once it works. What the database refuses (a call that may not be transcribed,
    a spent budget) is final and is never tried with the other."""

    ready = True

    def __init__(self, first: LiveTranscriber, second: LiveTranscriber, rest_s: float) -> None:
        self.first, self.second, self.rest_s = first, second, rest_s
        self.provider, self.model_name = first.provider, first.model_name
        self._failures = 0
        self._rest_until = 0.0

    async def open(self, call_id: str, side: str, start_ms: int) -> LiveStream:
        if monotonic() >= self._rest_until:
            try:
                stream = await self.first.open(call_id, side, start_ms)
                self._failures = 0
                return FallbackStream(stream)
            except TranscriptionStopped as e:
                if e.reason != "transcription_unavailable":
                    raise
            except RateLimited:
                pass
            except Exception:
                self._failures += 1
                if self._failures < OPEN_TRIES:
                    raise
                self._failures, self._rest_until = 0, monotonic() + self.rest_s
        log.warning("live transcription: %s instead of %s", self.second.provider,
                    self.first.provider)
        return NamedStream(await self.second.open(call_id, side, start_ms),
                           self.second.provider, self.second.model_name)


class Wrapped:
    def __init__(self, inner: LiveStream) -> None:
        self.inner = inner

    @property
    def expired(self) -> bool:
        return self.inner.expired

    @expired.setter
    def expired(self, value: bool) -> None:
        self.inner.expired = value

    @property
    def cut_off(self) -> bool:
        return self.inner.cut_off

    @cut_off.setter
    def cut_off(self, value: bool) -> None:
        self.inner.cut_off = value

    async def send(self, chunk: AudioChunk) -> list[Output]:
        return await self.inner.send(chunk)

    async def finish(self) -> list[Output]:
        return await self.inner.finish()

    async def close(self) -> None:
        await self.inner.close()


class FallbackStream(Wrapped):
    """Of the first provider: its refusal ends this session, not the transcription."""

    async def send(self, chunk: AudioChunk) -> list[Output]:
        try:
            return await self.inner.send(chunk)
        except (TranscriptionStopped, RateLimited) as e:
            raise lost(e) from None

    async def finish(self) -> list[Output]:
        try:
            return await self.inner.finish()
        except (TranscriptionStopped, RateLimited) as e:
            raise lost(e) from None


def lost(e: Exception) -> Exception:
    final = isinstance(e, TranscriptionStopped) and e.reason != "transcription_unavailable"
    return e if final else StreamLost()


class NamedStream(Wrapped):
    """Of the second provider: each line says who heard it."""

    def __init__(self, inner: LiveStream, provider: str, model_name: str) -> None:
        super().__init__(inner)
        self.provider, self.model_name = provider, model_name

    def _named(self, results: list[Output]) -> list[Output]:
        return [replace(r, provider=self.provider, model_name=self.model_name)
                if isinstance(r, LiveResult) else r for r in results]

    async def send(self, chunk: AudioChunk) -> list[Output]:
        return self._named(await self.inner.send(chunk))

    async def finish(self) -> list[Output]:
        return self._named(await self.inner.finish())
