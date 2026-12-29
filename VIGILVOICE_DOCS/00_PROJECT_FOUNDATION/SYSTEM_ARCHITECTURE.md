# System architecture

*Specification: Section 3. Reviewed 29 December 2026.*

**Status labels.** Anything without a label comes from the specification. `CONFIRMED` was decided by the team. `PROPOSED` still needs team approval. `PENDING VERIFICATION` needs a test or an outside answer.

## Overview

VIGILVOICE is one backend, one database and two clients. The dashboard and the calling app talk only to FastAPI and LiveKit. Only backend workers talk to Gemini.

```mermaid
flowchart LR
  subgraph CP[Calling point]
    APP[Prisoner app<br/>React Native, Expo]
  end
  PHONE[Outside party<br/>phone or second browser]
  subgraph NET[Department network]
    API[FastAPI<br/>REST, WebSocket, call gate]
    LK[LiveKit server<br/>one audio track per side]
    subgraph AI[AI engine: Python workers]
      AW[Audio worker]
      UW[Upload worker]
      DW[Detection worker]
    end
    RD[(Redis Streams<br/>jobs and events)]
    PG[(PostgreSQL)]
    ST[(Audio storage)]
  end
  GEM[Gemini API]
  DASH[Officer dashboard<br/>Next.js]

  APP -->|1. request call, HTTPS| API
  API -->|2. room and token| LK
  APP <-->|3. audio, WebRTC| LK
  PHONE <-->|audio, SIP or WebRTC| LK
  LK -->|4. tracks, monitored calls only| AW
  AW <-->|live audio and text| GEM
  AW -->|recording| ST
  AW -->|segments| PG
  AW -->|jobs, events| RD
  DASH -->|upload, actions, HTTPS| API
  API -->|original file| ST
  API <--> PG
  API -->|jobs, events| RD
  RD -->|upload jobs| UW
  UW <-->|file and text| GEM
  UW <--> ST
  UW -->|segments| PG
  UW -->|detection jobs| RD
  RD -->|detection jobs| DW
  DW <-->|text and findings| GEM
  DW -->|alerts| PG
  DW -->|events| RD
  RD -->|events| API
  API -->|live events, WebSocket| DASH
```

Audio and data stay inside the department network, except for the calls to Gemini. Those need formal approval before any real use. See [Open decisions](../PROJECT_STATUS.md#open-decisions).

## Components

| Part | Job | Document |
|---|---|---|
| Prisoner app | Check identity, choose an approved contact, play the notice, carry audio | [Mobile app overview](../07_MOBILE_APPLICATION/APP_OVERVIEW.md) |
| Media server | Join the app and an ordinary phone line, with one audio track per side | [LiveKit and WebRTC](../02_MODULE_2_LIVE_MONITORING/LIVEKIT_WEBRTC.md) |
| Call gate | Decide whether a call may start, be recorded and be analysed | [Below](#the-call-gate) |
| Audio worker | Convert audio, stream it to Gemini, keep the audio clock, store the recording | [Audio streaming](../02_MODULE_2_LIVE_MONITORING/AUDIO_STREAMING.md) |
| Upload service | Check, hash and convert files, then queue them | [Audio processing](../01_MODULE_1_RECORDED_AUDIO/AUDIO_PROCESSING.md) |
| Detection worker | Build windows, call Gemini, verify quotes, apply the severity table | [AI detection workflow](../03_MODULE_3_AI_DETECTION/AI_WORKFLOW.md) |
| API and WebSocket | Dashboard data, alert actions, live events | [FastAPI architecture](../06_SHARED_BACKEND/FASTAPI_ARCHITECTURE.md) |
| Dashboard | The ten officer screens | [Dashboard overview](../05_MODULE_5_OFFICER_DASHBOARD/DASHBOARD_OVERVIEW.md) |
| Storage | Records, job queue, encrypted audio | [Database schema](../06_SHARED_BACKEND/DATABASE_SCHEMA.md) |

"AI engine" means the three Python workers together. It is not a separate service and has no API of its own.

## How the parts communicate

| From | To | How | What is sent | Access check |
|---|---|---|---|---|
| Prisoner app | FastAPI | HTTPS, `/v1/device/*` | PIN sign-in, call request, notice, help, end | Device session token |
| Prisoner app | LiveKit | WebRTC | Audio only | Room token: one call, one room, 2 minutes to join |
| Outside party | LiveKit | SIP phone line, or a second browser for the demo | Audio only | Number dialled by the server, or a room token |
| FastAPI | LiveKit | LiveKit server API | Create room, issue token, dial, end call | LiveKit API key and secret |
| LiveKit | Audio worker | WebRTC subscription | One track per side | Worker token, listen only |
| Audio worker | Gemini | WebSocket | 16 kHz PCM, one session per side | API key, server only |
| Upload worker | Gemini | HTTPS | Converted recording | API key, server only |
| Detection worker | Gemini | HTTPS | Transcript text as JSON | API key, server only |
| Dashboard | FastAPI | HTTPS, `/v1/*` | Uploads, queries, alert actions | Session cookie and role |
| FastAPI | Dashboard | WebSocket, `/v1/events` | Captions, segments, alerts, health | Session cookie, role and `Origin` |
| FastAPI and workers | PostgreSQL | SQLAlchemy | All permanent records | Database user, prison filter |
| FastAPI and workers | Redis | Redis Streams | Job IDs and events | Private network only |

Three rules follow:

- **The clients never reach Gemini, PostgreSQL or Redis.**
- **Workers never call each other.** They pass job IDs through Redis and data through PostgreSQL.
- **PostgreSQL is the only source of truth.** If Redis is emptied, live updates and waiting jobs are lost, but no records are. `PROPOSED`: at start-up, workers look for unfinished calls in PostgreSQL and queue them again.

## Data flow

### Recorded call (Modules 1, 3, 4)

1. An officer uploads a file, with an authority reference and a declaration that it is not a legal call.
2. FastAPI checks it, stores the original with its SHA-256, creates the `calls` row and adds a job.
3. The upload worker converts a copy, sends it to Gemini and saves the segments.
4. The detection worker reads the whole transcript, asks Gemini for findings, checks every quote and applies the severity rules.
5. It saves alerts and publishes `alert.created`.
6. The dashboard shows the alert. An officer acknowledges it, plays the clip and decides.
7. The decision, its history and its audit entry are saved together.

### Live monitored call (Modules 2, 3, 4)

1. The app requests a call. The call gate runs.
2. FastAPI creates the room and returns a token. Both sides join and hear the notice.
3. Only then does the audio worker subscribe, record and open one Gemini session per side.
4. Interim text goes to the dashboard only. Final text is saved and queued for detection.
5. Detection runs on the last 40 segments. Alerts follow the same path as above.
6. After the call, the recording is transcribed again to get exact times.

### Private legal call

1. The gate sees that the contact is privileged.
2. LiveKit connects both sides. No worker joins the room.
3. Only the fact of the call, its time and its length are stored. Nothing reaches Gemini.

## The call gate

The gate is a Python module inside the API. It runs when a call is requested, before any audio track is subscribed. It fails closed: if a check cannot be completed, the call does not start.

1. **Is the number an approved contact of this prisoner, verified by an officer?** If not, refuse the call.
2. **Is the contact privileged?** If so, connect with recording and analysis off. Log only that a private call took place, its time and its length.
3. **Does an authority reference permit monitoring at this prison?** If not, refuse to monitor.
4. **Has the notice finished playing to both sides?** Only then subscribe the recorder and the audio worker.

The database repeats two of these rules as constraints. A bug in the gate cannot store a monitored call without an authority, or a recording of a private call. It can still store transcript segments for a private call, which [G15](../PROJECT_STATUS.md#known-gaps-in-the-specification) covers.

`PENDING VERIFICATION`: rule 3 does not say whether an unmonitored call may continue without an authority. The safe reading for the prototype is to refuse the call.

## Shared services

These belong to no single module. Build them once, before Module 1.

| Service | Used by |
|---|---|
| Database models, migrations and session handling | All modules |
| Officer sign-in, roles and prison filter | All modules |
| Audit log | All modules |
| Job queue | Modules 1, 2, 3 |
| Audio storage and short-lived links | Modules 1, 2, 4, 5 |
| Event publishing and WebSocket | Modules 2, 3, 4, 5 |
| Gemini client, settings and retries | Modules 1, 2, 3 |

## Module dependencies

```mermaid
flowchart LR
  F[Shared foundation] --> M1[1 Recorded audio]
  F --> M4[4 Alerts and incidents]
  F --> M5[5 Dashboard]
  M1 -->|segments| M3[3 AI detection]
  F --> M2[2 Live monitoring]
  M3 -->|alerts| M4
  M2 -->|segments| M3
  M4 -->|alert API and events| M5
  M2 -->|call page, device API| APP[Mobile app]
```

| Module | Needs finished first | Can start early using |
|---|---|---|
| 1 Recorded audio | Shared foundation | Nothing else needed |
| 2 Live monitoring | Shared foundation, call gate, LiveKit running | Two browsers instead of a phone line |
| 3 AI detection | `segments` table | Typed transcripts |
| 4 Alerts and incidents | `alerts` table, sign-in, audit log | Alerts inserted by hand |
| 5 Dashboard | API contracts | Sample JSON responses |

## Connecting an existing call system

If the prison already has a calling system, keep it and take audio through the vendor's supported feed, ideally with each side on its own channel. The gate still needs each contact's privileged status. If the feed cannot supply that, do not connect it.

## Replacing Gemini with local models

Only the audio worker, the upload worker's transcription step and one function in the detection worker change. The gate, quote check, severity table, database and dashboard stay as they are. Live speed on local hardware would need testing.
