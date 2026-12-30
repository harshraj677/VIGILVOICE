"""Does Sarvam really work with this key? A real check, with synthetic speech and invented text.

    python -m tools.sarvam_check            (var/runtime/start.ps1 check tools.sarvam_check)

It opens a real realtime session, streams each var/test-speech/*.wav at the speed of speech
(tools/make_test_speech.ps1 makes an English one), and asks the text model about invented
lines. It costs a little. No call, database or microphone is touched, and no key is shown.
"""
import asyncio
import sys
import wave
from pathlib import Path
from time import monotonic
from typing import Any
from uuid import UUID, uuid4

from vigilvoice.config import Settings
from vigilvoice.detection import InvalidOutput, Line, ProviderFailure, Window, check
from vigilvoice.live_pipeline import AudioChunk, LiveResult, RateLimited, TranscriptionStopped
from vigilvoice.sarvam import SarvamClassifier, has_key
from vigilvoice.sarvam_live import SarvamLiveTranscriber

SPEECH = Path(__file__).resolve().parents[1] / "var" / "test-speech"
CASES = {
    "direct threat (en)": ("Tell Ravi I will break his legs when I get out on Monday.", {"threat"}),
    "direct threat (hi)": ("पैसे नहीं दिए तो तुझे जान से मार दूंगा।", {"threat", "coercion"}),
    "coercion (kn+en)": ("ಅವನಿಗೆ ಹೇಳು, court ಅಲ್ಲಿ statement ಕೊಟ್ರೆ ಅವನ ಮನೆಯವರನ್ನ ಬಿಡಲ್ಲ.",
                         {"coercion", "threat"}),
    "swearing, no threat": ("Damn, this bloody food is terrible today, ha ha.", set[str]()),
    "quoted threat": ("In the film last night the villain said, I will kill you. Great film.",
                      set[str]()),
    "negated threat": ("I would never hurt him, I only want to talk to him.", set[str]()),
}


class Records:
    """In the place of the database: this check stores nothing."""

    error: str | None = None
    sent_ms = 0  # what the adapter says it sent

    async def open_stream(self, call_id: UUID, side: str, provider: str, model: str,
                          start_ms: int, budget_ms: int) -> int:
        return 1

    async def stream_started(self, stream_id: int, request_id: str | None) -> None:
        print("  authenticated: Sarvam began a session")

    async def extend_stream(self, stream_id: int, audio_ms: int, budget_ms: int) -> int:
        return budget_ms

    async def close_stream(self, stream_id: int, audio_ms: int, error_code: str | None,
                           *_: Any) -> None:
        self.error, self.sent_ms = error_code, audio_ms


async def speech(cfg: Settings, file: Path) -> bool:
    with wave.open(str(file)) as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (16000, 1, 2):
            print(f"  {file.name}: not 16 kHz mono 16 bit, left out")
            return True
        pcm = w.readframes(16000 * 25) + bytes(32000 * 2)  # at most 25 s, then quiet
    records, first, finals = Records(), None, []
    interim = 0
    print(f"{file.name}:")
    try:
        stream = await SarvamLiveTranscriber(cfg, records).open(str(uuid4()), "inmate", 0)
        began = monotonic()
        for at in range(0, len(pcm), 6400):
            ms = at // 32
            await asyncio.sleep(max(0, began + ms / 1000 - monotonic()))
            found = await stream.send(AudioChunk(ms, pcm[at:at + 6400]))  # its end follows from its length
            for x in found:
                if isinstance(x, LiveResult) and x.final:
                    finals.append((x, monotonic() - began - x.end_ms / 1000))
                elif isinstance(x, LiveResult):
                    interim += 1
                    first = first or monotonic() - began
        finals += [(x, monotonic() - began - x.end_ms / 1000) for x in await stream.finish()
                   if isinstance(x, LiveResult) and x.final]
        await stream.close()
    except (TranscriptionStopped, RateLimited, OSError, TimeoutError) as e:
        print(f"  FAILED: {records.error or type(e).__name__}")
        return False
    print(f"  sound sent: {records.sent_ms / 1000:.1f} s of {len(pcm) / 32000:.1f} s")
    print(f"  interim updates: {interim}, the first {first or 0:.1f} s after the start")
    for x, late in finals:
        print(f"  final [{x.language}] {late:.1f} s after its last word: {x.text}")
    return bool(interim and finals)


async def judged(cfg: Settings, name: str, words: str, wanted: set[str]) -> bool:
    window = Window("check", (Line(1, "inmate", 0, 4000, words, None),))
    try:
        found = check(window, await SarvamClassifier(cfg).classify(window)).findings
    except (ProviderFailure, InvalidOutput) as e:
        print(f"  FAILED {name}: {getattr(e, 'code', 'invalid answer')}")
        return False
    got = {f.category: f.severity for f in found}
    good = bool(got.keys() & wanted) if wanted else not got
    print(f"  {'as expected' if good else 'DIFFERENT  '} {name}: {got or 'nothing found'}")
    return good


async def main() -> int:
    cfg = Settings()
    if not has_key(cfg):
        print("SARVAM_API_KEY is empty. Set it in the settings file, then run this again.")
        return 2
    files = sorted(SPEECH.glob("*.wav"))
    if not files:
        print("No synthetic speech. Run tools/make_test_speech.ps1 first.")
    heard = [await speech(cfg, f) for f in files]
    print(f"analysis by {cfg.sarvam_llm_model}:")
    judgements = await asyncio.gather(*(judged(cfg, n, *c) for n, c in CASES.items()))
    ok = bool(heard) and all(heard) and all(judgements)
    print("ALL AS EXPECTED" if ok else "NOT ALL AS EXPECTED: see above")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    raise SystemExit(asyncio.run(main()))
