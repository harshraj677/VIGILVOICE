# Error handling

*Specification: Sections 8 and 11.*

> **Built, 29 December.** One set of handlers in `api.py` covers every route. A `422` list holds only `type`, `loc` and `msg`, never what was sent.

## Status codes

| Code | Meaning | Dashboard response |
|---|---|---|
| 401 | Not signed in, or expired | Go to login, and return to the same place afterwards |
| 403 | The role cannot do this | Explain, without a retry |
| 404 | Does not exist, or belongs to another prison | "Not found". Never hint that it exists elsewhere |
| 409 | Someone else changed it first | Load it again and keep typed text |
| 413, 415 | File too large, or wrong type | Explain the limit |
| 422 | Missing or invalid input, or clip not played | Explain what is needed |
| 503 | A required service is down | Say so, and offer a retry |

FastAPI returns `{ "detail": ... }`. The value is text for our own errors, but a **list** when FastAPI rejects the input itself. Both can come with 422, so the client must handle both.

## System failures

| Failure | What happens |
|---|---|
| Gemini is slow or down | Call and recording continue. Dashboard shows degraded. Audio is processed later |
| Model returns invalid output | Retry twice, then put the window in the queue for a person |
| Quote check fails | Finding dropped and counted. A rising count raises a system warning |
| Worker crashes | Another worker claims the job. A unique key prevents duplicate alerts |
| Database down | No new monitored calls start |
| Disk nearly full | Warning at 80%. New recordings stop at 95%, with an alert |

## Principles

- **The call gate fails closed.** If a check cannot finish, the call does not start.
- **Transcription fails open.** The call and recording continue.
- **Failures are visible.** Never show a normal screen while something is broken.
- **Logs hold IDs, not content.** No transcript text, names, tokens or keys in application logs or error messages.
