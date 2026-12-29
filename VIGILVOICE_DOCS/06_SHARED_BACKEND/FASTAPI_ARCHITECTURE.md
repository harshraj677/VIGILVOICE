# FastAPI architecture

*Specification: Sections 3 and 12.*

> **What is built, 29 December.** Start each worker with `python -m vigilvoice.worker live`, `detection` or `upload`, or everything with `python -m vigilvoice.dev`. The job queue is a folder until Redis is used. See [the Module 06 report](MODULE_06_FINAL_REPORT.md).

The backend is one Python package, started as four kinds of process. They share models and settings, and scale separately.

```sh
uvicorn vigilvoice.api:app --workers 4      # HTTP and WebSocket
python -m vigilvoice.audio_worker           # live calls
python -m vigilvoice.upload_worker          # recorded files
python -m vigilvoice.detection_worker       # Gemini analysis, alerts
```

| Process | Work |
|---|---|
| API | HTTP, WebSocket, the call gate, permissions |
| Audio worker | Live tracks, recording, live transcription |
| Upload worker | Scan, convert and transcribe files |
| Detection worker | Gemini analysis, quote check, alerts |

The escalation timer also needs a home. **Proposed:** run it in the detection worker, with an advisory lock.

## Modules

**Proposed** layout, using the names in the specification:

```text
backend/vigilvoice/
  api.py               routes and WebSocket
  gate.py              call gate
  live.py              LiveLeg and pump
  upload.py            file checks and conversion
  classify.py          prompt and Gemini request
  detect.py            quote check, severity, merging
  audio_worker.py  upload_worker.py  detection_worker.py
backend/migrations/    Alembic
backend/tests/
```

## Rules

- **Long work never runs inside a request** or a FastAPI background task, because a restart would lose it. The API adds a job to a Redis Stream.
- **A worker confirms a job only after saving the result.** Every job must be safe to run twice.
- **Async code must not block.** Run ffmpeg with `asyncio.create_subprocess_exec`, and move CPU-heavy work to a separate process.
- **Pydantic models define every request, response and Gemini result.**
- **Every query is limited to the officer's prison.**

## Job queue

**Proposed** streams and jobs:

| Stream | Job | Taken by |
|---|---|---|
| `jobs:upload` | `callId` | Upload worker |
| `jobs:detect` | `callId`, `mode` (`live` or `full`) | Detection worker |

Use a consumer group per stream. Read with `XREADGROUP`, confirm with `XACK`, and take over abandoned jobs with `XAUTOCLAIM`. Jobs carry IDs only, never transcript text.

The call gate starts live calls directly. A live call cannot move to another audio worker without a gap, so if a worker crashes, mark the gap and join again.

## Checks before every merge

```sh
mypy --strict vigilvoice
pytest                          # needs PostgreSQL and Redis, simulates Gemini
```
