"""What an interim line may turn out to be: shown at once beside the words, and never stored.

An interim line changes several times a second and is replaced by its final line, so nothing
here raises an alert or can repeat one. Exact matches with the officers' code words and the
word patterns of threat_cues.py are looked up, no model is asked, and no meaning is claimed.
Findings and alerts come from the final lines only (detection_worker.py).
"""
from time import monotonic
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .code_words import CATEGORY, Entry, entry_of, find
from .models import CodeWord
from .threat_cues import armed, cues

KEEP_S = 5.0  # a changed list counts after this at the latest


class Listed:
    """The active code words of one officer's prison: row-level security picks them."""

    def __init__(self) -> None:
        self.at, self.entries = float("-inf"), list[Entry]()

    async def of(self, s: AsyncSession) -> list[Entry]:
        if monotonic() - self.at > KEEP_S:
            self.entries = [entry_of(r) for r in await s.scalars(
                select(CodeWord).where(CodeWord.active))]
            self.at = monotonic()
        return self.entries


def look(words: list[Entry], text: str) -> list[dict[str, Any]]:
    found = [(CATEGORY, m.quote) for m in find(words, [(0, text)])]
    noticed = cues(text)
    if not any(c.kind == "neutral" for c in noticed):  # a film, the news, a kitchen
        found += [(c.kind, c.quote) for c in noticed if c.kind in ("harm", "intimidation")]
        if weapon := armed(text):
            found.append(("weapon", weapon.quote))
    return [{"kind": kind, "words": quote} for kind, quote in dict.fromkeys(found)]
