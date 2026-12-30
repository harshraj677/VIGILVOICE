"""Module 3: the emotion in the sound of a voice, told by a model on this machine.

emotion2vec+ large (Ziyang Ma and others, FunASR Model License) listens to the sound and not to the
words. As published it is good at English and poor at Kannada and Hindi, so lines in any language but
English go through a small layer that was fitted to acted Kannada and Hindi speech, over a phone line
too (tools/fit_emotion_calibration.py). docs/VOICE_EMOTION.md has the measured accuracy.

It is a guess for a person to check, never proof. When the model is not sure, no emotion is named.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

import numpy as np
from numpy.typing import NDArray

RATE = 16_000
Sound = NDArray[np.float32]  # one channel, 16 kHz, from -1 to 1
Scores = NDArray[np.float64]

Emotion = Literal["anger", "fear", "distress", "sadness", "disgust", "happiness", "surprise", "calm"]
Unsure = Literal["short", "quiet", "mixed"]

# What the model tells apart, in the order of the calibration. "calm" is its "neutral": it cannot
# tell a calm voice from a neutral one, and neither do we. "distress" is no label of the model: it is
# a voice that is clearly strained while the kind of strain stays open.
CLASSES: tuple[Emotion, ...] = ("anger", "disgust", "fear", "happiness", "calm", "sadness", "surprise")
LABELS = ("angry", "disgusted", "fearful", "happy", "neutral", "sad", "surprised")
_STRAINED = [0, 1, 2, 5]

# An emotion is named from `name` up, and distress from `strained` up. Chosen on speakers the
# calibration had not heard; the published English scores run higher than the calibrated ones.
CALIBRATED = {"name": 0.6, "strained": 0.75}
PUBLISHED = {"name": 0.8, "strained": 0.85}
# The calibrated scores alone never tell calm from sad. Calm is named when the published ones are
# all but certain of it and the calibrated ones do not speak against it. Set high: a strained voice called calm is the worst mistake here.
CALM = {"published": 0.98, "calibrated": 0.35}

SHORTEST_S = 0.8
PART_S = 10.0  # a longer line is heard in parts, and the parts count by their length
QUIET = 0.003  # the loudest tenth of the line stays below -50 dB: there is no voice to judge
CALIBRATION = Path(__file__).with_name("emotion_calibration.npz")


class ModelProblem(RuntimeError):
    """The model cannot be used. The message says what to do."""


@dataclass(frozen=True)
class Heard:
    emotion: Emotion | None  # None: it could not be told, and `unsure` says why
    unsure: Unsure | None
    confidence: float  # the model's own, from 0 to 1. Not a chance of being right
    scores: dict[str, float]

    def stored(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def read(cls, stored: dict[str, Any]) -> Heard:
        return cls(stored["emotion"], stored["unsure"], stored["confidence"], stored["scores"])


class Listener(Protocol):
    @property
    def name(self) -> str: ...

    def listen(self, sound: Sound) -> Scores:
        """How much the sound is like each of CLASSES, in two rows: as published and calibrated.
        A row sums to 1. The first is less when the sound is like none of them."""
        ...


def is_english(language: str | None) -> bool:
    return (language or "").lower().split("-")[0] == "en"


def judge(heard: Scores, english: bool) -> Heard:
    published, corrected = heard
    p, limits = (published, PUBLISHED) if english else (corrected, CALIBRATED)
    scores: dict[str, float] = {name: round(float(x), 3) for name, x in zip(CLASSES, p, strict=True)}
    best, strained = int(p.argmax()), float(p[_STRAINED].sum())
    if p[best] >= limits["name"]:
        return Heard(CLASSES[best], None, round(float(p[best]), 3), scores)
    if strained >= limits["strained"]:
        return Heard("distress", None, round(strained, 3), scores)
    calm = CLASSES.index("calm")
    if published[calm] >= CALM["published"] and corrected[calm] >= CALM["calibrated"]:
        return Heard("calm", None, round(float(corrected[calm]), 3), scores)
    return Heard(None, "mixed", round(float(p[best]), 3), scores)


def _loudness(sound: Sound) -> float:
    """Of the loudest tenth of the line, so that pauses do not count."""
    frame = RATE // 50
    frames = sound[:len(sound) // frame * frame].reshape(-1, frame)
    return float(np.quantile(np.sqrt((frames.astype(np.float64) ** 2).mean(axis=1)), 0.9))


def hear(listener: Listener, sound: Sound, language: str | None) -> Heard:
    if len(sound) < SHORTEST_S * RATE:
        return Heard(None, "short", 0.0, {})
    if _loudness(sound) < QUIET:
        return Heard(None, "quiet", 0.0, {})
    parts = np.array_split(sound, int(np.ceil(len(sound) / (PART_S * RATE))))
    heard = [listener.listen(part) for part in parts]
    return judge(np.average(heard, axis=0, weights=[len(x) for x in parts]), is_english(language))


class Emotion2vec:
    """The published model, and the calibration for the languages it is poor at."""

    def __init__(self, session: Any, labels: list[str], weights: NDArray[np.float32],
                 bias: NDArray[np.float32], name: str) -> None:
        self.session, self.name = session, name
        self.order = [labels.index(x) for x in LABELS]
        self.weights, self.bias = weights, bias

    def listen(self, sound: Sound) -> Scores:
        scores, heard = self.session.run(["scores", "heard"], {"sound": sound[None]})
        return np.stack([scores[0][self.order].astype(np.float64),  # without "other" and "unknown"
                         calibrated(heard[0], self.weights, self.bias)])


def calibrated(heard: NDArray[np.float32], weights: NDArray[np.float32],
               bias: NDArray[np.float32]) -> Scores:
    x = np.asarray(heard, dtype=np.float64)
    z = weights @ (x / np.linalg.norm(x) * 10) + bias
    z = np.exp(z - z.max())
    return np.asarray(z / z.sum(), dtype=np.float64)


def load(folder: Path, threads: int) -> Emotion2vec:
    make = "Run: python tools/make_emotion_model.py"
    file = folder / "model.onnx"
    try:
        about = json.loads((folder / "model.json").read_text())
        with file.open("rb") as f:
            found = hashlib.file_digest(f, "sha256").hexdigest()
    except (OSError, ValueError):
        raise ModelProblem(f"The emotion model is not in {folder}. {make}") from None
    if found != about.get("sha256"):
        raise ModelProblem(f"{file} is not the file that was made. Delete it. {make}")
    with np.load(CALIBRATION, allow_pickle=False) as c:
        weights, bias, fitted_to = c["weights"], c["bias"], str(c["source_sha256"])
    if fitted_to != about["source_sha256"]:
        raise ModelProblem(f"The calibration belongs to another version of the model. {make}")
    try:
        import onnxruntime
    except ImportError:
        raise ModelProblem("onnxruntime is missing. Run: pip install -e .") from None
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads, options.inter_op_num_threads = threads, 1
    session = onnxruntime.InferenceSession(str(file), options, providers=["CPUExecutionProvider"])
    return Emotion2vec(session, about["labels"], weights, bias,
                       f"{about['name']}+calibration-{hashlib.sha256(weights.tobytes()).hexdigest()[:8]}")
