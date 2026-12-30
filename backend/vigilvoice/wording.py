"""The sentences that our own code writes, in another language. No model is asked for these.

kannada.py and hindi.py hold the words, by the English. This finds the right one and puts the
numbers in.
"""
from __future__ import annotations

import re
from types import ModuleType

from . import hindi, kannada

WORDS: dict[str, ModuleType] = {"kn": kannada, "hi": hindi}
REST = "|".join(re.escape(x) for x in (
    "The analysis is still running.",
    "Part of the transcript could not be analysed, so this may be too low."))
# The overall risk: the count, the reason, what is not counted and what is unfinished.
HIGHEST = re.compile(r"The highest of (?P<n>\d+) findings?: (?P<why>.+?)\."
                     r"(?: (?P<aside>\d+) called a false alarm by an officer (?:is|are) not "
                     rf"counted\.)?(?: (?P<rest>{REST}))?")
NOT_ASSESSED = re.compile(rf"Not assessed\. (?P<rest>{REST})")
COUNTS = (
    ("missing", re.compile(r"Words are missing in (\d+) places?\.")),
    ("dropped", re.compile(r"(\d+) further findings? (?:was|were) dropped because the words quoted "
                           r"are not in the transcript\.")),
)


def reason(text: str, language: str) -> str | None:
    """Why a severity was given, without its full stop."""
    w = WORDS[language]
    found: str | None = w.REASONS.get(text)
    if found:
        return found
    for level, shape in (("medium", "held"), ("high", "held_high")):
        first, held, doubt = text.partition(f". Held at {level} because ")
        if held and first in w.REASONS and doubt in w.DOUBTS:
            return str(w.SHAPES[shape]).format(reason=w.REASONS[first], doubt=w.DOUBTS[doubt])
    return None


def fixed(text: str, language: str) -> str | None:
    """A sentence that our own code wrote, in this language. None: it is not one of them."""
    w = WORDS[language]
    found: str | None = w.SENTENCES.get(text)
    if found:
        return found
    if text.endswith(".") and (why := reason(text[:-1], language)):
        return why + str(w.SHAPES["stop"])
    if (m := HIGHEST.fullmatch(text)) and (why := reason(m["why"], language)):
        parts = [w.SHAPES["only" if m["n"] == "1" else "highest"].format(n=m["n"], reason=why)]
        if m["aside"]:
            parts.append(w.SHAPES["aside"].format(n=m["aside"]))
        return " ".join([*parts, *([w.SENTENCES[m["rest"]]] if m["rest"] else [])])
    if m := NOT_ASSESSED.fullmatch(text):
        return f"{w.SENTENCES['Not assessed.']} {w.SENTENCES[m['rest']]}"
    for shape, pattern in COUNTS:
        if m := pattern.fullmatch(text):
            return str(w.SHAPES[shape]).format(n=m[1])
    return None


def part_of(language: str, i: str, n: str) -> str:
    """The start of one part of a long call's summary."""
    return str(WORDS[language].SHAPES["part"]).format(i=i, n=n)
