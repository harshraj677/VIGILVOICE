# AI detection workflow

*Specification: Sections 6 and 11.*

```mermaid
flowchart TD
  S[Final segments] --> W[Build window]
  W --> G[Ask Gemini]
  G --> V{Valid JSON?}
  V -- no --> R[Retry twice, then send to a person]
  V -- yes --> Q{Every quote exists?}
  Q -- no --> X[Drop and count]
  Q -- yes --> P[Apply severity table]
  P --> M{Overlaps an open alert?}
  M -- yes --> U[Update that alert]
  M -- no --> A[Create alert]
```

## When it runs

| Case | Rule |
|---|---|
| Live | After every final segment, at most once every 5 seconds per call, over the last 40 segments from both sides |
| End of call | Once over the whole transcript, to catch meaning that builds up slowly |
| Recorded file | Once over the whole transcript |

If a segment arrives during the 5 second wait, run again when the wait ends. Otherwise the last words before a silence would not be checked until someone spoke again.

## Merging

A finding updates an open alert, instead of creating a new one, when the category is the same and the times are within 60 seconds. **Proposed:** if the new severity is higher, raise the alert's severity and notify again. Never lower it automatically.

## Checking the answer

```python
import unicodedata
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

Category = Literal["threat", "abuse", "coercion", "planned_violence",
                   "escape", "prohibited_activity", "distress"]
Severity = Literal["review", "medium", "high", "critical"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Segment(Strict):
    id: str
    channel: Literal["inmate", "outside", "unknown"]
    text: str
    start_ms: int
    end_ms: int


class Evidence(Strict):
    segment_id: str
    quote: str = Field(min_length=3)


class Finding(Strict):
    category: Category
    evidence: list[Evidence] = Field(min_length=1)
    innocent_reading: str                          # the best harmless explanation
    rationale: str
    specificity: Literal["none", "some", "high"]   # named person, place, time, means
    immediacy: Literal["none", "days", "now"]


def norm(s: str) -> str:
    """Keep letters, digits and vowel signs. Python's \\w would drop Kannada signs."""
    out = []
    for ch in unicodedata.normalize("NFC", s).casefold():
        kind = unicodedata.category(ch)
        if kind[0] in "LMN":
            out.append(ch)
        elif kind != "Cf":          # Cf: invisible joiners, removed without a space
            out.append(" ")
    return " ".join("".join(out).split())


def verify_evidence(f: Finding, segments: dict[str, Segment]) -> bool:
    """Keep a finding only if every quote really occurs in the segment it cites."""
    for e in f.evidence:
        seg, quote = segments.get(e.segment_id), norm(e.quote)
        if seg is None or not quote or f" {quote} " not in f" {norm(seg.text)} ":
            return False
    return True
```

The check compares whole words after normalising Unicode, case and punctuation. Python's `\w` leaves out many Kannada vowel signs and would make different words look the same, so the code checks Unicode categories instead.

Run on the Kannada example, it accepts the exact quote, and rejects both part of a word and a word with a different vowel sign.

A quote must come from a single segment. If a sentence runs across two, the model has to cite each part separately.

## Failures

| Failure | Response |
|---|---|
| Gemini is slow or down | Keep the job and retry later. Dashboards show degraded |
| Invalid output | Retry twice, then put the window in the queue for a person. This needs a place to store it, [G9](../PROJECT_STATUS.md#known-gaps-in-the-specification) |
| Quote check fails | Drop the finding and count it. A rising count raises a system warning |
| Worker crashes | Another worker takes the job. A unique key on call, category and start time prevents duplicates |
