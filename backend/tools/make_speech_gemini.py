"""Makes synthetic Hindi and Kannada test recordings with Gemini text-to-speech, for
tests/test_gemini_real.py. The scripts below are invented; no real call is used.

    .venv\\Scripts\\python tools\\make_speech_gemini.py

Reads GEMINI_API_KEY from .env and never prints it. On the free tier Google may use
what is sent to improve its products; these scripts are synthetic, so that is
acceptable here. Model and request shape: aistudio.google.com/docs/speech-generation,
read 29 December 2026 (gemini-3.8-flash-tts, Interactions API, v1beta).
"""
from __future__ import annotations

import asyncio
import base64
import sys
from pathlib import Path

from google import genai
from google.genai.interactions import Interaction

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from vigilvoice.config import Settings  # noqa: E402

MODEL = "gemini-3.8-flash-tts"
OUT = Path(__file__).resolve().parents[1] / "var" / "test-speech"
SCRIPTS = {
    "hi": ("नमस्ते, मैं जेल से बात कर रहा हूँ। सोमवार को सुबह दस बजे वकील से मिलना है। "
           "कृपया माँ को बताना कि मैं ठीक हूँ और दवाई समय पर ले रहा हूँ।", "Kore"),
    "kn": ("ನಮಸ್ಕಾರ, ನಾನು ಜೈಲಿನಿಂದ ಮಾತನಾಡುತ್ತಿದ್ದೇನೆ. ಸೋಮವಾರ ಬೆಳಿಗ್ಗೆ ಹತ್ತು ಗಂಟೆಗೆ "
           "ವಕೀಲರನ್ನು ಭೇಟಿ ಮಾಡಬೇಕು. ದಯವಿಟ್ಟು ಅಮ್ಮನಿಗೆ ನಾನು ಚೆನ್ನಾಗಿದ್ದೇನೆ ಎಂದು ಹೇಳು.",
           "Puck"),
}


async def speak(client: genai.Client, text: str, voice: str) -> bytes:
    interaction = await client.aio.interactions.create(
        model=MODEL, input=text,
        # The default, 24 kHz WAV. Asking for sample_rate 16000 was refused with 400
        # on 29 December 2026, though the page lists it; the test converts the rate.
        response_format={"type": "audio"},
        generation_config={"speech_config": [{"voice": voice}]})
    if not isinstance(interaction, Interaction):  # not streamed, so never a stream
        raise RuntimeError("an unexpected answer type")
    audio = interaction.output_audio
    if audio is None or not audio.data:
        raise RuntimeError(f"no audio returned (status {interaction.status})")
    return base64.b64decode(audio.data)


async def main() -> int:
    cfg = Settings()
    key = cfg.gemini_api_key.get_secret_value()
    if not key:
        print("GEMINI_API_KEY is not set in .env")
        return 1
    client = genai.Client(api_key=key, http_options={"api_version": "v1beta"})
    OUT.mkdir(parents=True, exist_ok=True)
    wanted = sys.argv[1:] or list(SCRIPTS)
    for lang in wanted:
        text, voice = SCRIPTS[lang]
        try:
            wav = await speak(client, text, voice)
        except Exception as e:  # report the kind, never the request
            print(f"{lang}: failed: {type(e).__name__}: {str(e)[:200]}")
            return 1
        (OUT / f"{lang}.wav").write_bytes(wav)
        (OUT / f"{lang}.txt").write_text(text, "utf-8")
        print(f"{lang}: wrote {len(wav)} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
