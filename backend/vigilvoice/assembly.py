"""Turn the words of each part into the segments of one recording.

Pure functions. All numbers here are PROPOSED and have not been tried on real
speech.
"""

from collections import Counter
from dataclasses import dataclass, field

from .transcribe import InvalidResponse, Word

PAUSE_MS = 1000  # a longer silence starts a new segment
MAX_SEGMENT_MS = 15_000
SAME_WORD_MS = 500  # how far apart two copies of an overlap word may start
TOLERANCE_MS = 1000  # how far a time may pass the end of its part


@dataclass(frozen=True)
class PartResult:
    index: int
    start_ms: int
    end_ms: int
    words: list[Word] | None  # None: the part failed


@dataclass
class Segment:
    part_index: int
    speaker_label: str | None
    provider_speaker: str | None
    words: list[Word] = field(default_factory=list)

    @property
    def start_ms(self) -> int:
        return self.words[0].start_ms

    @property
    def end_ms(self) -> int:
        return max(w.end_ms for w in self.words)

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def lang(self) -> str | None:
        counts = Counter(w.language for w in self.words if w.language)
        return counts.most_common(1)[0][0] if counts else None


def check_words(words: list[Word], length_ms: int) -> None:
    for w in words:
        if not 0 <= w.start_ms <= w.end_ms <= length_ms + TOLERANCE_MS:
            raise InvalidResponse("a word time is outside its part")
        if "\x00" in w.text or "\x00" in (w.speaker or "") + (w.language or ""):
            raise InvalidResponse("a word holds a character that cannot be stored")


def _shift(part: PartResult) -> list[Word]:
    """Times in the whole recording, clipped to the part, in order."""
    words = [w.model_copy(update={
        "text": w.text.strip(),
        "start_ms": min(part.start_ms + w.start_ms, part.end_ms),
        "end_ms": min(part.start_ms + w.end_ms, part.end_ms)})
        for w in part.words or [] if w.text.strip()]
    return sorted(words, key=lambda w: (w.start_ms, w.end_ms))


def _match_speakers(before: list[tuple[Word, str | None]], after: list[Word]) -> dict[str, str]:
    """Map the next part's labels to ours, using words heard in both."""
    votes: dict[str, Counter[str]] = {}
    for word in after:
        if not word.speaker:
            continue
        for other, label in before:
            if (label and other.text == word.text
                    and abs(other.start_ms - word.start_ms) <= SAME_WORD_MS):
                votes.setdefault(word.speaker, Counter())[label] += 1
                break
    matched: dict[str, str] = {}
    for speaker, counts in sorted(votes.items(), key=lambda v: -sum(v[1].values())):
        for label, _ in counts.most_common():
            if label not in matched.values():  # two speakers never become one
                matched[speaker] = label
                break
    return matched


def assemble(parts: list[PartResult]) -> list[Segment]:
    """Remove overlap repeats, name speakers and group words into segments.

    Neighbouring parts overlap. The earlier one gives the words up to the middle
    of the overlap, and the later one the rest.
    """
    parts = sorted(parts, key=lambda p: p.index)
    kept: list[tuple[int, Word, str | None]] = []
    speakers = 0
    previous: tuple[PartResult, list[tuple[Word, str | None]]] | None = None
    for part in parts:
        if part.words is None:
            previous = None
            continue
        words = _shift(part)
        labels = _match_speakers(previous[1], words) if previous else {}
        for word in words:
            if word.speaker and word.speaker not in labels:
                speakers += 1
                labels[word.speaker] = f"Speaker {speakers}"
        named = [(w, labels[w.speaker] if w.speaker else None) for w in words]
        if previous and previous[0].end_ms > part.start_ms:
            middle = (part.start_ms + previous[0].end_ms) // 2
            kept = [k for k in kept if not (k[0] == previous[0].index and k[1].start_ms >= middle)]
            kept += [(part.index, w, label) for w, label in named if w.start_ms >= middle]
        else:
            kept += [(part.index, w, label) for w, label in named]
        previous = (part, named)

    segments: list[Segment] = []
    for index, word, label in sorted(kept, key=lambda k: (k[1].start_ms, k[1].end_ms)):
        last = segments[-1] if segments else None
        if (last is None or last.part_index != index or last.speaker_label != label
                or word.start_ms - last.end_ms > PAUSE_MS
                or word.end_ms - last.start_ms > MAX_SEGMENT_MS):
            segments.append(Segment(index, label, word.speaker))
        segments[-1].words.append(word)
    return segments


def gaps(parts: list[PartResult]) -> list[dict[str, int]]:
    """Time ranges that no successful part covers."""
    covered = sorted((p.start_ms, p.end_ms) for p in parts if p.words is not None)
    end = max((p.end_ms for p in parts), default=0)
    found, reached = [], 0
    for start, stop in [*covered, (end, end)]:
        if start > reached:
            found.append({"startMs": reached, "endMs": start})
        reached = max(reached, stop)
    return found
