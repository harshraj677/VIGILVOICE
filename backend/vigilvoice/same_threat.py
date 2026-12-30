"""Is a finding about the same statement as one that is already stored?

A live call is read in windows that overlap, and a finished call is read once more, so the
same words come back many times. Those belong to one finding and one alert. But two threats
in the same minute are two findings, each with its own words, target and explanation: being
near in time is never enough. In doubt a finding stays separate, as a second alert costs an
officer a minute and a hidden threat may cost far more.

Pure functions. docs/THREAT_DETECTION.md, "Duplicates", has the rules in words.
"""
from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from .detection import locate, norm

EXTRA_WORDS = 4  # this many words that nobody has judged are a statement of their own ...
JUDGED_SHARE = 0.5  # ... unless at least this share of the quote was judged. PROPOSED

# They name nobody, so they never show that two findings mean different people.
PRONOUNS = frozenset(norm("""
    i me my mine we us our you your yours he him his she her hers they them their theirs it its
    this that these those the a an who someone somebody anyone everyone
    main mai mujhe mera meri hum tum tu tera teri tujhe aap woh wo uska uski uske usko use unka
    unki unke unko unhe unhen ise isko iska iski
    मैं मुझे मेरा मेरी हम तुम तू तेरा तेरी तेरे तुझे आप वह वो उसका उसकी उसके उसको उसे उनका उनकी
    उनके उनको उन्हें इसे इसको इसका इसकी
    ನಾನು ನನ್ನ ನನಗೆ ನೀನು ನಿನ್ನ ನಿನಗೆ ನೀವು ನಿಮ್ಮ ನಿಮಗೆ ಅವನು ಅವನ ಅವನಿಗೆ ಅವನನ್ನು ಅವಳು ಅವಳ ಅವಳಿಗೆ
    ಅವಳನ್ನು ಅವರು ಅವರ ಅವರಿಗೆ ಅವರನ್ನು ಅದು ಇವನು ಇವನ ಇವನಿಗೆ ಇವನನ್ನು
    """).split())


@dataclass(frozen=True)
class Said:
    """One quote: which words of which line."""

    segment_id: int
    channel: str
    words: str  # as norm() writes them
    span: tuple[int, int] | None  # its letters in the line. None: the line does not say it
    start_ms: int
    end_ms: int


def said(segment_id: int, channel: str, quote: str, line: str, start_ms: int, end_ms: int) -> Said:
    return Said(segment_id, channel, norm(quote), locate(quote, line), start_ms, end_ms)


def shares_words(a: Said, b: Said) -> bool:
    """The same words of the same line, at least in part. By letters and not by time: a line
    whose words have no times of their own would make every quote in it look the same."""
    if a.segment_id != b.segment_id:
        return False
    if a.span is None or b.span is None:
        return a.words == b.words
    return max(a.span[0], b.span[0]) < min(a.span[1], b.span[1])


def _names(target: str | None) -> set[str]:
    return {w for w in norm(target or "").split() if w not in PRONOUNS and len(w) > 1}


def _same_name(a: str, b: str) -> bool:
    if a == b:
        return True
    # Kannada and Hindi join endings to a name: ರವಿ and ರವಿಗೆ are one person. In Latin
    # letters a common beginning proves nothing: Ram and Ramesh are two.
    short, long = sorted((a, b), key=len)
    return not short.isascii() and long.startswith(short) and (
        len(long) == len(short) or unicodedata.category(long[len(short)])[0] in "LM")


def different_targets(a: str | None, b: str | None) -> bool:
    """Both name somebody, and no name is in both."""
    first, second = _names(a), _names(b)
    return bool(first and second) and not any(_same_name(x, y) for x in first for y in second)


def _names_its_target(target: str | None, quotes: Sequence[Said]) -> bool:
    return any(_same_name(n, w) for q in quotes for w in q.words.split() for n in _names(target))


@dataclass(frozen=True)
class Statement:
    """What a finding is about."""

    target: str | None
    quotes: tuple[Said, ...]


def overlap(new: Statement, old: Statement) -> int:
    """How many of the new quotes share words with the old ones."""
    return sum(any(shares_words(n, o) for o in old.quotes) for n in new.quotes)


def same_statement(new: Statement, old: Statement, near_ms: int, one_reply: bool) -> bool:
    """`one_reply`: both came from one answer of the model, which had already told them
    apart. They are one only if every word quoted for the one is quoted for the other."""
    apart = different_targets(new.target, old.target)
    shared = overlap(new, old)
    if shared:
        if one_reply:
            return not apart and (shared == len(new.quotes)
                                  or overlap(old, new) == len(old.quotes))
        # Read again, the same words may get another name ("Ravi", "the witness"). They are
        # about two people only if each name was said in the finding's own words.
        return not (apart and _names_its_target(new.target, new.quotes)
                    and _names_its_target(old.target, old.quotes))
    # Said again a moment later, word for word, by the same side.
    return not apart and all(any(
        n.words == o.words and n.channel == o.channel
        and n.start_ms <= o.end_ms + near_ms and n.end_ms >= o.start_ms - near_ms
        for o in old.quotes) for n in new.quotes)


def already_judged(new: Statement, judged: Sequence[Statement]) -> bool:
    """Every quote is made of words that an officer has decided on, for the same target. A
    quote that goes on for a statement's length beyond them says something new."""
    fit = [q for j in judged if not different_targets(new.target, j.target) for q in j.quotes]

    def covered(q: Said) -> bool:
        if q.span is None:
            return False
        known = [(max(q.span[0], j.span[0]), min(q.span[1], j.span[1])) for j in fit
                 if j.span is not None and shares_words(q, j)]
        if not known:
            return False
        letters = q.span[1] - q.span[0]
        seen = {i for a, b in known for i in range(a, b)}
        share = len(seen) / letters
        extra = round((1 - share) * len(q.words.split()))
        return share >= JUDGED_SHARE or extra < EXTRA_WORDS

    return bool(new.quotes) and all(covered(q) for q in new.quotes)
