"""The fixed sentences of a report in Kannada. No model is asked for these.

Our own code writes them in English (detection.py: why a severity was given; intelligence.py:
notes, checks, the overall risk), always in the same words. They are looked up here by those
words, so nothing in the rules changes. tests/test_translation.py fails when one is missing.

WRITTEN BY A MACHINE AND NOT YET CHECKED BY A PERSON WHO SPEAKS KANNADA.
"""
from __future__ import annotations

import re
from collections.abc import Callable

# Why a severity was given (detection.rule and detection.assess)
REASONS = {
    "Someone may be in danger now": "ಯಾರಾದರೂ ಈಗ ಅಪಾಯದಲ್ಲಿರಬಹುದು",
    "A possible request for care always reaches a person quickly":
        "ನೆರವಿನ ಕೋರಿಕೆ ಇರಬಹುದಾದಾಗ ಅದು ಯಾವಾಗಲೂ ಬೇಗನೆ ಒಬ್ಬ ಅಧಿಕಾರಿಯನ್ನು ತಲುಪುತ್ತದೆ",
    "Said in plain words and expected within a day":
        "ನೇರ ಮಾತುಗಳಲ್ಲಿ ಹೇಳಲಾಗಿದೆ ಮತ್ತು ಒಂದು ದಿನದೊಳಗೆ ನಡೆಯಬಹುದೆಂಬ ನಿರೀಕ್ಷೆಯಿದೆ",
    "Expected within a day, but only implied":
        "ಒಂದು ದಿನದೊಳಗೆ ನಡೆಯಬಹುದೆಂಬ ನಿರೀಕ್ಷೆಯಿದೆ, ಆದರೆ ನೇರವಾಗಿ ಹೇಳಿಲ್ಲ, ಪರೋಕ್ಷವಾಗಿ ಮಾತ್ರ ಸೂಚಿಸಲಾಗಿದೆ",
    "Names who, where, when or how": "ಯಾರು, ಎಲ್ಲಿ, ಯಾವಾಗ ಅಥವಾ ಹೇಗೆ ಎಂಬುದನ್ನು ಹೇಳಲಾಗಿದೆ",
    "Some detail, or a time is given": "ಸ್ವಲ್ಪ ವಿವರವನ್ನು ಅಥವಾ ಸಮಯವನ್ನು ಹೇಳಲಾಗಿದೆ",
    "Said in plain words, without detail or a time":
        "ನೇರ ಮಾತುಗಳಲ್ಲಿ ಹೇಳಲಾಗಿದೆ, ಆದರೆ ವಿವರವೂ ಇಲ್ಲ, ಸಮಯವೂ ಇಲ್ಲ",
    "Vague: no detail and no time": "ಅಸ್ಪಷ್ಟವಾಗಿದೆ: ವಿವರವೂ ಇಲ್ಲ, ಸಮಯವೂ ಇಲ್ಲ",
    "Set when the passage was first read. It is never lowered automatically":
        "ಈ ಭಾಗವನ್ನು ಮೊದಲ ಬಾರಿ ಪರಿಶೀಲಿಸಿದಾಗ ನಿಗದಿಯಾದ ಮಟ್ಟ. ಅದನ್ನು ತಾನಾಗಿಯೇ ಎಂದಿಗೂ ಇಳಿಸಲಾಗುವುದಿಲ್ಲ",
}
DOUBTS = {
    "words are missing beside it or the transcript is unfinished":
        "ಅದರ ಪಕ್ಕದಲ್ಲಿ ಪದಗಳು ಕಾಣೆಯಾಗಿವೆ ಅಥವಾ ಪ್ರತಿಲಿಪಿ ಅಪೂರ್ಣವಾಗಿದೆ",
    "the reading is uncertain": "ಈ ಅರ್ಥೈಸುವಿಕೆ ಖಚಿತವಾಗಿಲ್ಲ",
    "the words could mean something else": "ಈ ಪದಗಳಿಗೆ ಬೇರೆ ಅರ್ಥ ಇರಬಹುದು",
}

# Whole sentences (intelligence.py)
SENTENCES = {
    # What is uncertain about a finding
    "The translation is uncertain. Rely on the original words.":
        "ಅನುವಾದ ಖಚಿತವಾಗಿಲ್ಲ. ಮೂಲ ಪದಗಳನ್ನೇ ಅವಲಂಬಿಸಿ.",
    "Found by an earlier version of the analysis, which gave no translation.":
        "ವಿಶ್ಲೇಷಣೆಯ ಹಿಂದಿನ ಆವೃತ್ತಿ ಇದನ್ನು ಗುರುತಿಸಿದೆ. ಅದು ಅನುವಾದ ನೀಡಿರಲಿಲ್ಲ.",
    "The AI was not sure of this reading.": "ಈ ಅರ್ಥೈಸುವಿಕೆಯ ಬಗ್ಗೆ AI ಗೆ ಖಚಿತತೆ ಇರಲಿಲ್ಲ.",
    "Words are missing near this passage, or the transcript is unfinished.":
        "ಈ ಭಾಗದ ಹತ್ತಿರ ಪದಗಳು ಕಾಣೆಯಾಗಿವೆ, ಅಥವಾ ಪ್ರತಿಲಿಪಿ ಅಪೂರ್ಣವಾಗಿದೆ.",
    "The time is an estimate for the whole line, not for the quoted words.":
        "ಇದು ಇಡೀ ಸಾಲಿನ ಅಂದಾಜು ಸಮಯ, ಉಲ್ಲೇಖಿಸಿದ ಪದಗಳದ್ದಲ್ಲ.",
    "The time is that of the whole line: the words have no times of their own.":
        "ಇದು ಇಡೀ ಸಾಲಿನ ಸಮಯ: ಪದಗಳಿಗೆ ಪ್ರತ್ಯೇಕ ಸಮಯ ಇಲ್ಲ.",
    "Who spoke was not identified.": "ಯಾರು ಮಾತನಾಡಿದರು ಎಂದು ಗುರುತಿಸಲಾಗಿಲ್ಲ.",
    "The speaker label comes from the speech service and names no one.":
        "ಮಾತನಾಡಿದವರ ಗುರುತು ಧ್ವನಿ ಸೇವೆ ನೀಡಿದ್ದು. ಅದು ಯಾವ ವ್ಯಕ್ತಿಯನ್ನೂ ಹೆಸರಿಸುವುದಿಲ್ಲ.",
    "The newest analysis of the whole call did not find this again. It stays open until an officer "
    "decides.": "ಇಡೀ ಕರೆಯ ಇತ್ತೀಚಿನ ವಿಶ್ಲೇಷಣೆಯಲ್ಲಿ ಇದು ಮತ್ತೆ ಕಂಡುಬಂದಿಲ್ಲ. ಅಧಿಕಾರಿ ನಿರ್ಧರಿಸುವವರೆಗೆ ಇದು ತೆರೆದಿರುತ್ತದೆ.",
    # What to check
    "Listen to the passage, with what comes before and after it.":
        "ಈ ಭಾಗವನ್ನು, ಅದರ ಹಿಂದಿನ ಮತ್ತು ಮುಂದಿನ ಮಾತುಗಳೊಂದಿಗೆ ಆಲಿಸಿ.",
    "Check now that the person is safe and well.":
        "ಆ ವ್ಯಕ್ತಿ ಸುರಕ್ಷಿತವಾಗಿ ಮತ್ತು ಆರೋಗ್ಯವಾಗಿ ಇದ್ದಾರೆಯೇ ಎಂದು ಈಗಲೇ ಪರಿಶೀಲಿಸಿ.",
    "Have someone who speaks the language confirm the translation.":
        "ಆ ಭಾಷೆ ಬಲ್ಲವರಿಂದ ಅನುವಾದವನ್ನು ದೃಢಪಡಿಸಿಕೊಳ್ಳಿ.",
    # The overall risk
    "Officers called every finding a false alarm.":
        "ಪ್ರತಿಯೊಂದು ಪತ್ತೆಯನ್ನೂ ಅಧಿಕಾರಿಗಳು ತಪ್ಪು ಎಚ್ಚರಿಕೆ ಎಂದು ಹೇಳಿದ್ದಾರೆ.",
    "The analysis found no potential threat. It can miss things.":
        "ವಿಶ್ಲೇಷಣೆಯಲ್ಲಿ ಯಾವುದೇ ಸಂಭವನೀಯ ಬೆದರಿಕೆ ಕಂಡುಬಂದಿಲ್ಲ. ಅದು ಕೆಲವನ್ನು ಗುರುತಿಸದೆ ಇರಬಹುದು.",
    "Not assessed.": "ಮೌಲ್ಯಮಾಪನ ಮಾಡಿಲ್ಲ.",
    "The analysis is still running.": "ವಿಶ್ಲೇಷಣೆ ಇನ್ನೂ ನಡೆಯುತ್ತಿದೆ.",
    "Part of the transcript could not be analysed, so this may be too low.":
        "ಪ್ರತಿಲಿಪಿಯ ಒಂದು ಭಾಗವನ್ನು ವಿಶ್ಲೇಷಿಸಲು ಆಗಲಿಲ್ಲ, ಆದ್ದರಿಂದ ಈ ಮಟ್ಟ ವಾಸ್ತವಕ್ಕಿಂತ ಕಡಿಮೆ ಇರಬಹುದು.",
    "A private call is never analysed.": "ಖಾಸಗಿ ಕರೆಯನ್ನು ಎಂದಿಗೂ ವಿಶ್ಲೇಷಿಸಲಾಗುವುದಿಲ್ಲ.",
    "There is no transcript to assess yet.": "ಮೌಲ್ಯಮಾಪನ ಮಾಡಲು ಇನ್ನೂ ಪ್ರತಿಲಿಪಿ ಇಲ್ಲ.",
    # Limits of the transcript and the analysis
    "Part of this call was not transcribed.": "ಈ ಕರೆಯ ಒಂದು ಭಾಗದ ಪ್ರತಿಲಿಪಿ ಆಗಿಲ್ಲ.",
    "This recording does not show which voice is the prisoner's. Speaker numbers are the speech "
    "service's guess. Where the AI's text says who spoke, listen before relying on it.":
        "ಯಾವ ಧ್ವನಿ ಕೈದಿಯದು ಎಂದು ಈ ಧ್ವನಿಮುದ್ರಣ ತೋರಿಸುವುದಿಲ್ಲ. ಮಾತನಾಡಿದವರ ಸಂಖ್ಯೆಗಳು ಧ್ವನಿ ಸೇವೆಯ ಊಹೆ. ಯಾರು "
        "ಮಾತನಾಡಿದರು ಎಂದು AI ಬರೆದಿದ್ದರೆ, ಅದನ್ನು ಅವಲಂಬಿಸುವ ಮೊದಲು ಆಲಿಸಿ.",
    "The times of the lines are estimates: the speech service gave none.":
        "ಸಾಲುಗಳ ಸಮಯಗಳು ಅಂದಾಜು: ಧ್ವನಿ ಸೇವೆ ಸಮಯ ನೀಡಿಲ್ಲ.",
    "Part of the transcript could not be analysed. Ask for it again.":
        "ಪ್ರತಿಲಿಪಿಯ ಒಂದು ಭಾಗವನ್ನು ವಿಶ್ಲೇಷಿಸಲು ಆಗಲಿಲ್ಲ. ಮತ್ತೆ ವಿಶ್ಲೇಷಣೆ ಕೇಳಿ.",
    "An earlier transcript of this call was analysed too. Its alerts are in the alert list and not in "
    "this report.": "ಈ ಕರೆಯ ಹಿಂದಿನ ಪ್ರತಿಲಿಪಿಯನ್ನೂ ವಿಶ್ಲೇಷಿಸಲಾಗಿದೆ. ಅದರ ಎಚ್ಚರಿಕೆಗಳು ಎಚ್ಚರಿಕೆಗಳ ಪಟ್ಟಿಯಲ್ಲಿವೆ, ಈ ವರದಿಯಲ್ಲಿಲ್ಲ.",
}


def reason(text: str) -> str | None:
    """Why a severity was given, without its full stop."""
    if text in REASONS:
        return REASONS[text]
    first, held, doubt = text.partition(". Held at medium because ")
    if held and first in REASONS and doubt in DOUBTS:
        return f"{REASONS[first]}. ಮಧ್ಯಮ ಮಟ್ಟದಲ್ಲೇ ಇರಿಸಲಾಗಿದೆ, ಏಕೆಂದರೆ {DOUBTS[doubt]}"
    return None


def _highest(m: re.Match[str]) -> str | None:
    """The overall risk: the count, the reason, what is not counted and what is unfinished."""
    why = reason(m["why"])
    if why is None:
        return None
    out = (f"{m['n']} ಪತ್ತೆಗಳಲ್ಲಿ ಅತಿ ಹೆಚ್ಚಿನ ಮಟ್ಟ: {why}." if m["n"] != "1"
           else f"ಇರುವ 1 ಪತ್ತೆಯ ಮಟ್ಟ: {why}.")
    if m["aside"]:
        out += f" ಅಧಿಕಾರಿ ತಪ್ಪು ಎಚ್ಚರಿಕೆ ಎಂದು ಹೇಳಿದ {m['aside']} ಪತ್ತೆಯನ್ನು ಎಣಿಸಿಲ್ಲ."
    return out + (f" {SENTENCES[m['rest']]}" if m["rest"] else "")


REST = "|".join(re.escape(x) for x in (
    "The analysis is still running.",
    "Part of the transcript could not be analysed, so this may be too low."))
PATTERNS: tuple[tuple[re.Pattern[str], Callable[[re.Match[str]], str | None]], ...] = (
    (re.compile(r"The highest of (?P<n>\d+) findings?: (?P<why>.+?)\."
                r"(?: (?P<aside>\d+) called a false alarm by an officer (?:is|are) not counted\.)?"
                rf"(?: (?P<rest>{REST}))?"), _highest),
    (re.compile(rf"Not assessed\. (?P<rest>{REST})"),
     lambda m: f"{SENTENCES['Not assessed.']} {SENTENCES[m['rest']]}"),
    (re.compile(r"Words are missing in (\d+) places?\."),
     lambda m: f"{m[1]} ಕಡೆ ಪದಗಳು ಕಾಣೆಯಾಗಿವೆ."),
    (re.compile(r"(\d+) further findings? (?:was|were) dropped because the words quoted are not in "
                r"the transcript\."),
     lambda m: f"ಉಲ್ಲೇಖಿಸಿದ ಪದಗಳು ಪ್ರತಿಲಿಪಿಯಲ್ಲಿ ಇಲ್ಲದ ಕಾರಣ ಇನ್ನೂ {m[1]} ಪತ್ತೆಯನ್ನು ಕೈಬಿಡಲಾಗಿದೆ."),
)


def fixed(text: str) -> str | None:
    """A sentence that our own code wrote, in Kannada. None: it is not one of them."""
    if found := SENTENCES.get(text):
        return found
    if text.endswith(".") and (why := reason(text[:-1])):
        return f"{why}."
    for pattern, write in PATTERNS:
        if m := pattern.fullmatch(text):
            return write(m)
    return None
