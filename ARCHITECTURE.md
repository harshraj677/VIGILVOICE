# VIGILVOICE architecture

*29 December 2026. What is built today, and how the planned parts attach to it. The
specification's full design is in
[System architecture](VIGILVOICE_DOCS/00_PROJECT_FOUNDATION/SYSTEM_ARCHITECTURE.md).*

## The three components

| Component | Purpose | State |
|---|---|---|
| **Calling app** | A prisoner calls an approved contact from a fixed device owned by the department | Built in `mobile/`, tested in a browser only; the backend has no device sign-in. A browser page (`/call`) also connects two sides, with a link the officer hands out |
| **Backend** | FastAPI API, background workers, PostgreSQL, LiveKit, Gemini or Sarvam AI | Partly built: Modules 1 to 6 |
| **Officer dashboard** | Next.js screens for live calls, transcripts, alerts and reports | Built in `dashboard/` |

## Built today

```text
                 Recorded file                          Live call (two sides)
                      |                                        |
          POST /v1/recordings                         LiveKit room (Docker)
                      |                                        |
                      v                                        v
              upload_worker                             live_worker
   (checks, converts, transcribes with          (one audio track per side, after
       gemini-transcribe-1)                  the notice; records both as one stereo WAV)
                      |                                        |
                      |                          Gemini Live API, one session per side
                      |                            (gemini-transcribe-live-1)
                      v                                        v
   +-------------------------------- PostgreSQL 16 ---------------------------------+
   | calls, transcripts, transcript_segments, live_sessions, live_events, ...       |
   | row-level security by prison; hash-chained audit_log                           |
   +--------------------------------------------------------------------------------+
                      |                                        ^
                      v                                        |
               detection_worker  --- final lines of monitored calls only --->
               Gemini (gemini-3.5-flash-lite, JSON schema) ---> checked findings
                      |
                      v
   detections + detection_evidence + one alert each   ---->  REST API + WebSocket
                                                              (/v1/..., /v1/live/events)
                                                                       |
                                                        officer dashboard (not built)
```

The model names above are the defaults. `providers.py` chooses Gemini or Sarvam AI (`saaras:v4`,
`sarvam-105b`) from the settings, apart for transcription and detection, with an optional fallback. Everything
after the provider is shared: checks, limits, tables, alerts and review. See
[AI_PROVIDERS.md](backend/docs/AI_PROVIDERS.md).

### Processes

| Process | Command (from `backend/`) | Does |
|---|---|---|
| API | `python -m vigilvoice.serve` | REST, WebSocket and the call page `/call` on `127.0.0.1:8000` |
| Upload worker | `python -m vigilvoice.worker upload` | Checks, converts and transcribes uploaded recordings |
| Live worker | `python -m vigilvoice.worker live` | Joins live rooms, captures and records each side, transcribes with the chosen provider, records gaps, sends heartbeats |
| Detection worker | `python -m vigilvoice.worker detection` | Analyses transcripts of monitored calls into findings for review, and raises an alert for each |

The live and detection workers coordinate through PostgreSQL: leases on job rows,
`FOR UPDATE SKIP LOCKED`, and heartbeats in `live_workers`. Upload jobs use a file
queue when `REDIS_URL` is empty; Redis code exists but has not been tested against a
real server.

### Database

Migrations in `backend/migrations/versions/`. They run in the order `0001` to `0007`, `0009` to `0011`, then `0008`,
because Module 4 joined after the others, then `0013` and `0014`:


| Migration | Adds |
|---|---|
| `0001` | `officers`, `inmates`, `approved_contacts`, `calls`, `audit_log`; row-level security on `calls` |
| `0002` | Idempotency keys, narrower grants, same-prison references, audit hardening |
| `0003` | `transcripts`, `transcript_segments`, `transcription_parts`; no transcript for an unmonitored call |
| `0004` | `live_sessions`, `live_participants`, `live_tracks`, `live_events` |
| `0005` | `live_workers` (heartbeats), `live_partials` and `ws_tickets` behind row-level security |
| `0006` | `transcription_streams`; provider sessions refused for calls that may not be transcribed |
| `0007` | `detection_jobs`, `detections`, `detection_evidence`; jobs only for monitored calls |
| `0008` | `alerts`, `alert_history`, `incidents`, `incident_alerts`, `incident_history`; alert and incident events in `live_events` |
| `0009` | `officer_credentials` (scrypt hashes, lockout) and `officer_sessions` (token hashes); the API cannot set a password |
| `0010` | `calls.reprocess_requested_at`: a supervisor's request to transcribe a failed recording again |
| `0011` | The live worker may store a call's recording and its SHA-256, once; nobody can change them |
| `0013` | `detections.details`: what a finding is made of |
| `0014` | Rights only: the worker may correct which AI provider did the work |

Two database roles: `vigilvoice_api` (sees only the signed-in officer's prison) and
`vigilvoice_worker` (all prisons, narrow write rights). Migrations run as the owner.

## Rules built into the design

- **Calls to an advocate are never monitored.** No listener, transcript or analysis.
  The database refuses a transcript for such a call, and refuses an analysis job.
- **The two sides are transcribed separately.** That is how speakers are told apart;
  no voice recognition is used.
- **A finding must quote the transcript.** Every quote is checked against the stored
  line it cites, in Kannada, Hindi and English scripts.
- **Severity comes from fixed rules,** not from the model's confidence.
- **AI detections are preliminary indicators, not proof.** They wait as
  `pending_review` for an authorised officer. Nothing acts on them automatically.
- Each read of transcript content is written to the audit log in the same
  transaction.

- **Officers decide about alerts.** The worker can raise an alert and follow its finding;
  its database role cannot assign, review or close one. No code opens an incident by
  itself.

## Planned parts

| Part | Attaches to |
|---|---|
| Module 5: dashboard | Reads the REST endpoints and WebSocket events |
| Calling app | Joins the LiveKit room as the browser page does (needs device sign-in, G7) |
| Phone line | A SIP trunk joins the outside party's phone to the room. Blocked: [what it needs](backend/docs/LIVE_MONITORING.md#the-phone-line-sip-not-built-and-what-it-needs) |

Interfaces between modules: [API_CONTRACTS.md](API_CONTRACTS.md).
