"""Start a real worker with the addresses of Google and Sarvam replaced by local FAKES.

    python -m tests.local_ai_worker live | detection      (from backend/)

For test_sip_ai.py. Everything else is what `python -m vigilvoice.worker` runs: the choice of
the provider, its adapter and SDK, the limits, the retries and the database.
"""

import asyncio
import logging
import os
import sys
from functools import partial
from pathlib import Path
from typing import Any

from google.genai import live as genai_live
from websockets.asyncio.client import connect

from vigilvoice import providers
from vigilvoice.config import Settings
from vigilvoice.sarvam_live import SarvamLiveTranscriber
from vigilvoice.worker import run


def without_tls(uri: str, **options: Any) -> Any:
    options.pop("ssl", None)
    assert "127.0.0.1" in uri  # never the real service
    return connect(uri.replace("wss://", "ws://", 1), **options)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    # Not a copy installed from another folder.
    assert Path(providers.__file__).parents[1] == Path(__file__).parents[1]
    kind = sys.argv[1]
    os.environ["GOOGLE_GEMINI_BASE_URL"] = os.environ[f"FAKE_GOOGLE_{kind.upper()}"]
    setattr(genai_live, "ws_connect", without_tls)
    setattr(providers, "SarvamLiveTranscriber",
            partial(SarvamLiveTranscriber, url=os.environ["FAKE_SARVAM"]))
    # Whatever these servers answer is stored as a stand-in's, never as a real model's.
    raise SystemExit(asyncio.run(run(kind, Settings(
        gemini_live_model="stand-in-speech", sarvam_stt_model="stand-in-speech",
        detection_model="stand-in-judge", sarvam_llm_model="stand-in-judge"))))
