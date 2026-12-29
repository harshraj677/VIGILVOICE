"""Speak into a local test call with synthetic or acted audio. Development only.

    python -m vigilvoice.dev_publish --officer TEST-001 --session <id> --side inmate
    python -m vigilvoice.dev_publish ... --side outside --wav acted.wav

Without --wav it sends a tone. Never use real prison communications.
"""

import argparse
import asyncio
import json
import math
import struct
import urllib.request
import wave
from collections.abc import Iterator
from urllib.parse import urlsplit

from livekit import rtc


def tone(hz: int, rate: int = 48_000) -> Iterator[bytes]:
    """10 ms frames, without end."""
    size, at = rate // 100, 0
    while True:
        yield struct.pack(f"<{size}h", *(int(9000 * math.sin(2 * math.pi * hz * (at + i) / rate))
                                         for i in range(size)))
        at += size


def wav_frames(path: str) -> tuple[int, Iterator[bytes]]:
    with wave.open(path, "rb") as source:
        if source.getnchannels() != 1 or source.getsampwidth() != 2:
            raise SystemExit("Use a 16-bit mono WAV file.")
        rate, data = source.getframerate(), source.readframes(source.getnframes())
    size = rate // 100 * 2
    return rate, (data[i:i + size] for i in range(0, len(data) - size + 1, size))


async def publish(url: str, token: str, frames: Iterator[bytes], rate: int = 48_000,
                  seconds: float | None = None) -> bool:
    """Join, send the frames at real speed and leave. False: the server cut us off."""
    room, cut_off = rtc.Room(), asyncio.Event()
    room.on("disconnected", lambda *_: cut_off.set())
    await room.connect(url, token)
    try:
        source = rtc.AudioSource(rate, 1)
        track = rtc.LocalAudioTrack.create_audio_track("microphone", source)
        await room.local_participant.publish_track(
            track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE))
        for count, frame in enumerate(frames):
            if cut_off.is_set() or (seconds is not None and count >= seconds * 100):
                break
            await source.capture_frame(rtc.AudioFrame(frame, rate, 1, len(frame) // 2))
        if not cut_off.is_set():
            await source.wait_for_playout()
        return not cut_off.is_set()
    finally:
        await room.disconnect()


def fetch_token(api: str, officer: str, session: str, side: str) -> dict[str, str]:
    if urlsplit(api).hostname not in ("127.0.0.1", "localhost"):
        raise SystemExit("This tool talks to a local API only.")
    request = urllib.request.Request(
        f"{api}/v1/live-sessions/{session}/tokens", data=json.dumps({"role": side}).encode(),
        headers={"x-dev-officer": officer, "content-type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as response:
        answer: dict[str, str] = json.load(response)
    return answer


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--officer", required=True)
    parser.add_argument("--session", required=True)
    parser.add_argument("--side", required=True, choices=["inmate", "outside"])
    parser.add_argument("--wav")
    parser.add_argument("--seconds", type=float, default=20)
    args = parser.parse_args()
    token = fetch_token(args.api, args.officer, args.session, args.side)
    rate, frames = (wav_frames(args.wav) if args.wav
                    else (48_000, tone(440 if args.side == "inmate" else 880)))
    if not asyncio.run(publish(token["url"], token["token"], frames, rate, args.seconds)):
        raise SystemExit("The server ended the call.")


if __name__ == "__main__":
    main()
