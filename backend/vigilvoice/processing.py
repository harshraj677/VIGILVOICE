"""Convert and split a recording (docs: AUDIO_PROCESSING.md).

Uploaded files are not trusted: ffmpeg may read only local files, is told the
container format found by our own check, and is given a time limit.

PENDING: malware scan and an isolated container (M1-04), and telling a
two-sided stereo file from ordinary stereo (M1-05). Audio is mixed to mono.
"""

import asyncio
import re
import wave
from dataclasses import dataclass
from pathlib import Path

from .upload import AudioKind

DEMUXER: dict[AudioKind, str] = {"wav": "wav", "mp3": "mp3", "m4a": "mov", "ogg": "ogg"}


class ToolMissing(Exception):
    """ffmpeg is not installed. The recording is fine, so do not fail it."""


class AudioDecodeError(Exception):
    """ffmpeg could not read the recording."""


@dataclass(frozen=True)
class Part:
    start_s: float
    end_s: float


async def run_ffmpeg(ffmpeg: str, args: list[str], timeout_s: float) -> str:
    try:
        process = await asyncio.create_subprocess_exec(
            ffmpeg, "-nostdin", "-hide_banner", *args,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    except FileNotFoundError:
        raise ToolMissing("ffmpeg was not found. Set FFMPEG_PATH.") from None
    try:
        _, err = await asyncio.wait_for(process.communicate(), timeout_s)
    except TimeoutError:
        process.kill()
        await process.wait()
        raise AudioDecodeError("ffmpeg took too long") from None
    if process.returncode != 0:
        raise AudioDecodeError(f"ffmpeg exit code {process.returncode}")
    return err.decode("utf-8", "replace")


async def convert(ffmpeg: str, source: Path, kind: AudioKind, target: Path,
                  timeout_s: float) -> float:
    """Write 16 kHz mono WAV and return its length in seconds."""
    await run_ffmpeg(ffmpeg, [
        "-protocol_whitelist", "file,pipe", "-f", DEMUXER[kind], "-i", str(source),
        "-vn", "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(target)], timeout_s)
    with wave.open(str(target)) as f:
        duration: float = f.getnframes() / f.getframerate()
    if duration <= 0:
        raise AudioDecodeError("no audio")
    return duration


async def find_silences(ffmpeg: str, wav: Path, timeout_s: float) -> list[float]:
    """Return the middle of every pause, in seconds."""
    log = await run_ffmpeg(ffmpeg, [
        "-i", str(wav), "-af", "silencedetect=noise=-35dB:d=0.5", "-f", "null", "-"], timeout_s)
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", log)]
    ends = [float(x) for x in re.findall(r"silence_end: (-?[\d.]+)", log)]
    return [(max(a, 0) + b) / 2 for a, b in zip(starts, ends)]


def plan_parts(duration_s: float, silences: list[float], max_s: float,
               overlap_s: float) -> list[Part]:
    """Parts no longer than max_s, cut at a pause where one exists.

    Each part after the first starts overlap_s before the previous cut. A
    pause is used only in the second half of a part, to avoid tiny parts.
    """
    if not 0 <= overlap_s < max_s / 2:
        raise ValueError("overlap must be under half of the part length")
    parts: list[Part] = []
    start = 0.0
    while duration_s - start > max_s:
        limit = start + max_s
        pauses = [s for s in silences if start + max_s / 2 <= s <= limit]
        cut = max(pauses) if pauses else limit
        parts.append(Part(start, cut))
        start = cut - overlap_s
    parts.append(Part(start, duration_s))
    return parts


async def cut(ffmpeg: str, wav: Path, part: Part, target: Path, timeout_s: float) -> None:
    await run_ffmpeg(ffmpeg, [
        "-ss", f"{part.start_s:.3f}", "-i", str(wav), "-t", f"{part.end_s - part.start_s:.3f}",
        "-c:a", "pcm_s16le", str(target)], timeout_s)
