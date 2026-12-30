"""Module 3: word patterns that point to a possible threat, in several languages.

The patterns are data, in threat_cues.json. They do two things and no more:

- they are sent to the model beside the lines, as hints to look at a phrase; and
- `armed` finds one combination that must not be lost: a speaker who says they will
  bring or use a weapon, beside words that intimidate or promise harm. detection.py
  uses it to keep the weapon in a finding, and to ask a person to look when the model
  found nothing.

A prison can add its own code words (CODE_WORDS_FILE). They are sent as hints too, with what
they mean there, as an innocent phrase tells the model nothing by itself.

A weapon alone, a harsh word alone or a code word alone does nothing. Meaning is the model's work.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from functools import cache
from pathlib import Path

SOURCE = Path(__file__).with_name("threat_cues.json")
HINTS = ("weapon", "harm", "intimidation", "code_word")
APART = 6  # words between a weapon and bringing or using it
NASAL = str.maketrans("", "", "\u0901\u0902\u093c")  # candrabindu, anusvara, nukta
SHORT = str.maketrans({"ऊ": "उ", "ू": "ु", "ई": "इ", "ी": "ि",
                       "ಊ": "ಉ", "ೂ": "ು", "ಈ": "ಇ", "ೀ": "ಿ", "ೇ": "ೆ", "ೋ": "ೊ"})
ROMAN = (("ee", "i"), ("oo", "u"), ("th", "t"), ("dh", "d"), ("w", "v"), ("q", "k"), ("z", "j"))


def norm(s: str) -> str:
    """Letters, digits and vowel signs, case-folded. Python's \\w would drop
    Kannada and Hindi vowel signs and make different words look alike."""
    out = []
    for ch in unicodedata.normalize("NFC", s).casefold():
        kind = unicodedata.category(ch)
        if kind[0] in "LMN":
            out.append(ch)
        elif kind != "Cf":  # invisible joiners go without a space
            out.append(" ")
    return " ".join("".join(out).split())


def fold(word: str) -> str:
    """One form for the usual ways of spelling a word. For finding cues only: a quote is
    always checked with `norm`, which keeps these differences."""
    word = word.translate(NASAL).translate(SHORT)
    if word.isascii():
        for a, b in ROMAN:
            word = word.replace(a, b)
        word = re.sub(r"(.)\1+", r"\1", word)
    return word


@dataclass(frozen=True)
class Cue:
    kind: str
    quote: str  # the words as they stand in the line
    first: int  # word numbers, both included
    last: int
    meaning: str = ""  # of a code word


@dataclass(frozen=True)
class Armed:
    """A weapon the speaker says they will bring or use, as said in one line."""

    quote: str
    cues: tuple[Cue, ...]  # everything else found in that line


Pattern = tuple[tuple[str, bool], ...]  # folded words, and whether any ending is allowed


CODE_WORDS: dict[Pattern, str] = {}  # set once, when a detection worker starts


def pattern_of(phrase: str) -> Pattern:
    return tuple((fold(norm(w.rstrip("*"))), w.endswith("*")) for w in phrase.split())


def use_code_words(file: str) -> None:
    """Read the prison's own list. Without a file there are none; a bad file is an error, as
    a list that is silently not used would be worse."""
    CODE_WORDS.clear()
    if not file:
        return
    data = json.loads(Path(file).read_text("utf-8-sig"))
    if not isinstance(data, dict) or not all(
            isinstance(m, str) and m.strip() and len(m) <= 200 and pattern_of(p)
            and all(word for word, _ in pattern_of(p)) for p, m in data.items()):
        raise ValueError('CODE_WORDS_FILE must hold {"words": "what they mean"}, with a meaning '
                         "of up to 200 characters for each")
    CODE_WORDS.update((pattern_of(p), m.strip()) for p, m in data.items())


@cache
def patterns() -> dict[str, tuple[Pattern, ...]]:
    data = json.loads(SOURCE.read_text("utf-8"))
    found: dict[str, tuple[Pattern, ...]] = {}
    for kind, languages in data.items():
        if kind == "about":
            continue
        phrases = {pattern_of(phrase) for listed in languages.values() for phrase in listed}
        found[kind] = tuple(sorted(phrases, key=lambda p: (-len(p), p)))
    return found


def words_of(text: str) -> list[tuple[str, int, int]]:
    """Each word folded, with where it stands in the text."""
    words, start = [], None
    for i, ch in enumerate([*text, " "]):
        inside = unicodedata.category(ch)[0] in "LMN" or unicodedata.category(ch) == "Cf"
        if inside and start is None:
            start = i
        elif not inside and start is not None:
            if plain := fold(norm(text[start:i])):
                words.append((plain, start, i))
            start = None
    return words


def cues(text: str) -> list[Cue]:
    """Every cue in a line, the longest at each place, in order."""
    words = words_of(text)
    found = []
    own = tuple(sorted(CODE_WORDS, key=lambda p: (-len(p), p)))
    for kind, listed in [*patterns().items(), ("code_word", own)]:
        at = 0
        while at < len(words):
            for pattern in listed:
                here = words[at:at + len(pattern)]
                if len(here) == len(pattern) and all(
                        w.startswith(p) if any_ending else w == p
                        for (w, _, _), (p, any_ending) in zip(here, pattern)):
                    found.append(Cue(kind, text[here[0][1]:here[-1][2]], at,
                                     at + len(pattern) - 1,
                                     CODE_WORDS[pattern] if kind == "code_word" else ""))
                    at += len(pattern) - 1
                    break
            at += 1
    return sorted(found, key=lambda c: (c.first, c.last, c.kind))


def armed(text: str) -> Armed | None:
    """None too if the line itself speaks of a film, the news, the kitchen and so on."""
    found = cues(text)
    if any(c.kind == "neutral" for c in found):
        return None
    words = words_of(text)
    for weapon in (c for c in found if c.kind == "weapon"):
        for use in (c for c in found if c.kind == "use"):
            if max(weapon.first, use.first) - min(weapon.last, use.last) - 1 <= APART:
                first, last = min(weapon.first, use.first), max(weapon.last, use.last)
                return Armed(text[words[first][1]:words[last][2]],
                             tuple(c for c in found if c not in (weapon, use)))
    return None


def scripts(text: str) -> list[str]:
    """The scripts used, so that Roman Hindi or Kannada can be told from English text."""
    names = {name for ch in text if ch.isalpha()
             for name in ("DEVANAGARI", "KANNADA", "LATIN")
             if unicodedata.name(ch, "").startswith(name)}
    return sorted(n.capitalize() for n in names)
