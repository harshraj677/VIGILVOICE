# Recorded audio workflow

*Specification: Sections 3 and 5.*

```mermaid
sequenceDiagram
  actor O as Officer
  participant A as API
  participant S as Object store
  participant R as Redis Stream
  participant U as Upload worker
  participant G as Gemini
  participant D as Detection worker
  O->>A: File, authority, declaration
  A->>A: Check type and size
  A->>S: Store original, record SHA-256
  A->>R: Add job
  A-->>O: Call ID, status queued
  R->>U: Take job
  U->>U: Scan, convert, split
  U->>G: Transcribe each part
  G-->>U: Text, speakers, word times
  U->>U: Save segments
  U->>R: Queue detection, confirm job
  R->>D: Whole transcript
```

The specification does not say which process scans and hashes the file. This split is **proposed**.

## Call status

| Status | Meaning |
|---|---|
| `queued` | Stored and waiting |
| `transcribing` | Being converted or sent to Gemini |
| `analysing` | Transcript saved, detection running |
| `complete` | Finished |
| `partial` | Some parts could not be transcribed |
| `failed` | Nothing usable was produced |

A worker confirms a job only after saving its result. If it crashes, another worker takes the job, so every step must be safe to repeat. Replace a call's segments in one transaction instead of adding to them.
