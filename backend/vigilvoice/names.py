"""Finding a name however it is written: Ravi, रवि and ರವಿ are one name.

A word is read as a row of sounds, from Latin, Hindi or Kannada letters, and written back as
one pattern that matches those sounds in all three. Spellings that sound alike are matched too
(Suresh, Sooresh), and Kannada endings (ರವಿಗೆ). It is a help for searching, never a proof that
two names are one person: every result says whether the letters themselves were found.

The pattern means the same to PostgreSQL and to Python, so what the database finds can be
marked here. Nothing is stored, and no text leaves the database for it.
"""
from __future__ import annotations

import re
import unicodedata

LETTER = "a-z0-9\u00c0-\u024f\u0900-\u097f\u0c80-\u0cff\u200c\u200d"
MIN_SOUNDS = 3  # shorter words sound like too much else. They are found by their letters
MAX_SOUNDS = 24

# Sound: (Latin spellings, Hindi letters, Kannada letters)
CONSONANTS = {
    "k": ("kh|ck|k|c|q", "कखक़ख़", "ಕಖ"), "g": ("gh|g", "गघग़", "ಗಘ"),
    "c": ("chh|ch", "चछ", "ಚಛ"), "j": ("jh|j|z", "जझज़", "ಜಝ"),
    "t": ("th|t", "टठतथ", "ಟಠತಥ"), "d": ("dh|d", "डढदधड़ढ़", "ಡಢದಧ"),
    "n": ("n", "नणञङ", "ನಣಞಙ"), "p": ("ph|p|f", "पफफ़", "ಪಫ"), "b": ("bh|b", "बभ", "ಬಭ"),
    "m": ("m", "म", "ಮ"), "y": ("y", "य", "ಯ"), "r": ("r", "र", "ರ"), "l": ("l", "लळ", "ಲಳ"),
    "v": ("v|w", "व", "ವ"), "s": ("sh|s", "शषस", "ಶಷಸ"), "h": ("h", "ह", "ಹ"),
}
# Sound: (Latin spellings, Hindi letters, Hindi signs, Kannada letters, Kannada signs)
VOWELS = {
    "a": ("a", "अआ", "ा", "ಅಆ", "ಾ"), "i": ("ee|i|y", "इई", "िी", "ಇಈ", "ಿೀ"),
    "u": ("oo|u", "उऊ", "ुू", "ಉಊ", "ುೂ"), "e": ("ai|ay|ei|ey|e", "एऐ", "ेै", "ಎಏಐ", "ೆೇೈ"),
    "o": ("au|ou|o", "ओऔ", "ोौ", "ಒಓಔ", "ೊೋೌ"),
}
VIRAMA, NASAL, NUKTA, JOIN = "्್", "ंँಂ", "़", "\u200c\u200d"
ENDINGS = "ಗೆ|ಿಗೆ|ಕ್ಕೆ|ನ|ಯ|ಳ|ರ|ದ|ಿನ|ಿಂದ"  # what Kannada joins to a name


def _latin(word: str) -> list[str]:
    """The sounds of a word in Latin letters, longest spelling first."""
    spelled = sorted(((s, sound) for table in (CONSONANTS, VOWELS)
                      for sound, row in table.items() for s in row[0].split("|")),
                     key=lambda x: -len(x[0]))
    found: list[str] = []
    at = 0
    while at < len(word):
        for letters, sound in spelled:
            if word.startswith(letters, at):
                # At the start of a word or before a vowel, y is a consonant.
                if letters == "y" and (at == 0 or word[at + 1:at + 2] in tuple("aeiou")):
                    sound = "y"
                if not found or found[-1] != sound:  # a letter written twice is one sound
                    found.append(sound)
                at += len(letters)
                break
        else:
            if word[at] == "x":
                found += ["k", "s"]
            elif unicodedata.category(word[at])[0] != "M":
                return []  # digits, or letters of a script that is not known here
            at += 1
    return found


def _indic(word: str) -> list[str]:
    """`?` is the short a that a consonant has when nothing else is written."""
    found: list[str] = []
    for ch in word:
        if ch in JOIN + NUKTA:
            continue
        consonant = next((s for s, row in CONSONANTS.items() if ch in row[1] + row[2]), None)
        letter = next((s for s, row in VOWELS.items() if ch in row[1] + row[3]), None)
        sign = next((s for s, row in VOWELS.items() if ch in row[2] + row[4]), None)
        if consonant:
            if found and found[-1] == consonant:  # doubled: ರಮ್ಮ
                found.pop()
            found += [consonant, "?"]
        elif letter:
            found.append(letter)
        elif sign or ch in VIRAMA or ch in "ृೃ":
            if found and found[-1] == "?":
                found.pop()
            found += [sign] if sign else ["r", "i"] if ch in "ृೃ" else []
        elif ch in NASAL:
            found.append("N")
        else:
            return []
    return found


def sounds(word: str) -> list[str]:
    plain = "".join(c for c in unicodedata.normalize("NFD", word.casefold())
                    if not ("\u0300" <= c <= "\u036f"))
    plain = unicodedata.normalize("NFC", plain)
    return _latin(plain) if plain.isascii() else _indic(plain)


def _write(row: list[str], script: int) -> str:
    """The same sounds in one script. 0: Latin, 1: Hindi, 2: Kannada."""
    out: list[str] = []
    halant = VIRAMA[script - 1] if script else ""
    after_consonant = False
    for i, sound in enumerate(row):
        after = row[i + 1] if i + 1 < len(row) else ""
        if sound == "?":
            out.append("[ae]?" if script == 0 else "")  # Mohammad, Mohammed
            continue
        if script == 0:
            if sound == "N":
                out.append("[nm]")
            else:
                spelled = (CONSONANTS.get(sound) or VOWELS[sound])[0]
                out.append(f"(?:{spelled}){'+' if sound != 'a' else '{1,2}'}")
            continue
        if sound in VOWELS:
            letters, signs = VOWELS[sound][1 + 2 * (script - 1)], VOWELS[sound][2 * script]
            if not after_consonant:
                out.append(f"[{letters}]")
            elif sound == "a" or (sound == "e" and row[i + 1:] == ["d"]):
                # Written, or only heard: Ravi, Ahmed.
                out.append(f"[{signs}]?")
            elif sound == "i" and row[i - 1] == "r":
                # Krishna is written with a sign of its own: कृ, ಕೃ
                own = "ृೃ"[script - 1]
                out[-1] = f"(?:{out[-1]}[{signs}]|{own})"
            else:
                out.append(f"[{signs}]")
            after_consonant = False
        elif sound == "N" or (sound in "nm" and after in CONSONANTS):
            both = CONSONANTS["n"][script] + CONSONANTS["m"][script]
            out.append(f"(?:[{NASAL}]|[{both}]{halant}?)")
            after_consonant = False
        else:
            letters = CONSONANTS[sound][script]
            letters = "".join(dict.fromkeys(c for c in letters if c != NUKTA))
            double = f"(?:[{letters}]{halant})?"
            out.append(f"{double}[{letters}]{NUKTA}?(?:{halant}[{JOIN}]?)?" if script == 1
                       else f"{double}[{letters}](?:{halant}[{JOIN}]?)?")
            after_consonant = True
    return "".join(out)


def pattern(words: str) -> str | None:
    """A pattern for these words as they sound. None: they are too short, or not a name."""
    parts = []
    for word in words.split():
        row = sounds(word)
        heard = [s for s in row if s != "?"]
        if not MIN_SOUNDS <= len(heard) <= MAX_SOUNDS or not any(s in CONSONANTS for s in heard):
            return None
        end = f"(?![{LETTER}])"
        parts.append(f"(?:{_write(row, 0)}{end}|{_write(row, 1)}{end}|{_write(row, 2)}"
                     f"(?:(?:{ENDINGS})[{LETTER}]*)?{end})")
    return f"(?<![{LETTER}])" + f"[^{LETTER}]+".join(parts) if parts else None


def says(words: str, text: str) -> bool:
    """Do these letters, or a name that sounds like them, stand in the text? In a file name
    the words may be joined by signs: ravi_call-2.wav."""
    if words.casefold() in text.casefold():
        return True
    sound = pattern(words)
    return bool(sound and re.search(sound, text, re.IGNORECASE))


def marks(words: str, text: str) -> list[tuple[int, int]]:
    """Where `text` says these words or sounds, in UTF-16 units as JavaScript counts."""
    def units(at: int) -> int:
        return len(text[:at].encode("utf-16-le")) // 2

    found = [m.span() for m in re.finditer(re.escape(words), text, re.IGNORECASE)]
    if not found and (sound := pattern(words)):
        found = [m.span() for m in re.finditer(sound, text, re.IGNORECASE)]
    return [(units(a), units(b)) for a, b in found]
