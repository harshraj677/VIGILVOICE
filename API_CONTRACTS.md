# VIGILVOICE shared API contracts

*29 December 2026. Read from the code in `backend/vigilvoice/`.*

This page has two parts:

- **Implemented** describes what the backend does today. Every endpoint and event
  there exists in the code and has tests.
- **Planned** describes what has not been built. It comes from the specification
  (`VIGILVOICE_DOCS/06_SHARED_BACKEND/`) and is marked `PROPOSED` where the team has
  not agreed it.

Changing anything under *Implemented* breaks another module. Agree it with the team
first (see [CONTRIBUTING.md](CONTRIBUTING.md)).

> **AI detections are preliminary indicators, not proof.** No endpoint or event
> acts on a detection automatically. An authorised officer must review the
> evidence. Every detection response carries this notice in `notice`.

---

## 1. Shared values (implemented)

### Identifiers

| Identifier | Type in the database | Type in JSON | Example | Notes |
|---|---|---|---|---|
| Prison ID | `text` | string | `"prison-a"` | Always comes from the signed-in officer's row, never from the request |
| Call ID | `uuid` | string | `"3f2a…"` | One per recorded upload or live call |
| Live session ID | `uuid` | string | Same as the call ID | `sessionId` and `callId` are the same value |
| Officer ID | `uuid` | string | | `reviewedBy` in a review |
| Transcript ID | `uuid` | string | | One per transcription attempt (`version`) |
| Segment ID | `bigint` | **string** | `"1042"` | Sent as text so JavaScript keeps it exact |
| Detection ID | `uuid` | string | | Stable; Module 4 should keep it on each alert |
| Detection job ID | `bigint` | string | | |
| Event ID | `bigint` | **number** | `5812` | Ordered within the whole database; used to resume the event feed |

Times are ISO 8601 with a time zone (`2026-12-29T10:15:00.123456+00:00`). Positions in a
call are integer milliseconds from the start of that call (`startMs`, `endMs`).

### Severity

`low`, `medium`, `high`, `critical`. These are set by fixed rules in
`backend/vigilvoice/detection.py`, never by the model. `low` is the specification's
`review`, renamed. **Module 4 must use these four values**, not the specification's
`review` (see `VIGILVOICE_DOCS/06_SHARED_BACKEND/DATABASE_SCHEMA.md`).

### Detection categories

`threat`, `abuse`, `coercion`, `planned_violence`, `escape`, `prohibited_activity`,
`distress`.

### Channels (sides of a call)

`inmate` and `outside`. Each side is transcribed separately, which is how speakers are
told apart.

### Errors

Every refusal is JSON:

```json
{ "detail": "This finding has already been reviewed.", "code": "already_reviewed" }
```

`code` appears where a client may need to tell cases apart. Database or provider
failures return `503` without saying what failed.

### Authentication (implemented: password sign-in, no second factor)

Officer sign-in exists since migration 0009 (gap G7, partly closed):

| Method and path | Request | Response |
|---|---|---|
| `POST /v1/auth/login` | JSON `{ staffNo, password }` | `200 { officer: { id, staffNo, name, role, prisonId }, expiresAt, idleMinutes }` and an `HttpOnly; SameSite=Strict` cookie `vv_session` (`Secure` unless `APP_ENV=development`). The token is never in the body. Every failure is the same `401` |
| `POST /v1/auth/logout` | | `204`. The session ends for good |
| `GET /v1/auth/me` | | `{ id, staffNo, name, role, prisonId }`, for any active role |

- A session ends after `SESSION_IDLE_MINUTES` (15) without a request, after
  `SESSION_HOURS` (12) in all, at sign-out, when the officer is made inactive, or when
  a new password is set. Only the SHA-256 of the token is stored.
- After `LOGIN_MAX_FAILURES` (5) wrong passwords the account is locked for
  `LOGIN_LOCK_MINUTES` (15). Every sign-in, failure, lock and sign-out is audited.
- A request that changes something and carries the cookie must come from this
  service's own origin or `DASHBOARD_ORIGIN`, or it gets `403`.
- Passwords are set only by an operator: `python -m vigilvoice.officers set-password
  STAFF_NO` (scrypt, 12 characters or more). The API cannot set or change one.
- **Not done:** a second factor (TOTP), limits by network address, officer
  management screens, and device sign-in for the mobile app.
- Without a session every request gets `401 "Sign in again"`.
- **Development stand-in.** With `APP_ENV=development` and `DEV_AUTH=true`, a request
  made on the same machine (`127.0.0.1`, no proxy headers) may instead send
  `x-dev-officer: <staff number>`. **That header is a claim nobody checks. It is not
  authentication** and is refused in production.
- Roles: `monitor` and `supervisor` may use every endpoint below, except where a row
  says supervisors only. `auditor` and `admin` can sign in but get `403`.
- The prison always comes from the officer's database row. PostgreSQL row-level
  security also limits every query to that prison.

---

## 2. REST endpoints (implemented)

Base URL in development: `http://127.0.0.1:8000`. FastAPI also serves
`/openapi.json`.

### Module 1: recorded audio

| Method and path | Request | Response |
|---|---|---|
| `POST /v1/recordings` | `multipart/form-data`: `file`, `authorityRef`, `notLegalCall=true`, optional `recordedAt`, `confirmSeparate=true`. Header `Idempotency-Key: <uuid>` | `202 { "callId", "status" }`. `409` for a repeated key with different content, or for audio this prison already holds |
| `GET /v1/recordings/{callId}/transcript/status` | | `{ callId, callStatus, currentVersion, transcription: { status, version, errorCode, waitingToRetry } \| null }` |
| `GET /v1/recordings/{callId}/transcript` | | `{ callId, transcriptId, version, status, machineTranscript, provider, modelName, detectedLanguages, durationMs, segmentCount, gaps, text, completedAt }` |
| `GET /v1/recordings/{callId}/transcript/segments?limit=&cursor=&fromMs=&toMs=&version=` | Send `cursor` or `version`, not both | `{ transcriptId, version, segments: [{ id, index, startMs, endMs, speaker, channel, language, text, words }], … }` with a cursor for the next page |
| `GET /v1/recordings/{callId}/audio` | Optional `Range: bytes=…` | The original as uploaded, or the recording of an ended live call (stereo WAV, inmate left): `200`, or `206` for a range. `Accept-Ranges: bytes`, `Repr-Digest: sha-256=:…:` (the stored hash of the whole file), `Cache-Control: no-store`. Each request is audited before any byte is sent. `404 no_audio` or `audio_missing` |
| `GET /v1/recordings/{callId}/integrity` | | Hashes the stored file again: `{ callId, intact, problem: null \| "changed" \| "missing", storedSha256, computedSha256, checkedAt }`. Audited |
| `POST /v1/recordings/{callId}/reprocess` | | **Supervisors only.** `202 { callId, status: "queued" }`. Only for an upload whose transcription failed (`failureReason` `transcription_failed` or `queue_unavailable`). `409 not_failed`, `not_upload`, or `cannot_retry` (an unreadable or damaged file: upload it again). The worker makes the next transcript version; earlier versions are kept |

With `GEMINI_FILE_ENABLED=true` and `GEMINI_API_KEY`, the worker sends recordings to
`gemini-transcribe-1` in parts of at most 235 s. Otherwise they are checked and
converted, and wait as `queued`.

### Module 2: live calls

| Method and path | Request | Response |
|---|---|---|
| `POST /v1/live-sessions` | `{ inmateId, contactId, authorityRef }` | `201` session summary (below). Refusals: `unknown_inmate` 404, `not_a_contact` 422, `contact_not_verified` 422, `no_authority` 422, `no_worker` 503, `storage_full` 503, `already_in_call` 409 |
| `GET /v1/live-sessions?limit=&cursor=` | | `{ sessions: [summary], nextCursor }` |
| `GET /v1/live-sessions/{callId}` | | Summary plus `recorded` (then `/v1/recordings/{callId}/audio` plays it), `participants: [{ side, connected, joins }]`, `tracks: [{ side, startedMs, endedMs, audioMs, invalidFrames }]` |
| `POST /v1/live-sessions/{callId}/tokens` | `{ role: "inmate" \| "outside" \| "listener" }` | `{ token, url, room, identity, expiresInSeconds }`. The officer hands a party's token to that person, normally as the link `/call#<token>`. 2 minutes, one call, one side |
| `POST /v1/live-sessions/{callId}/notice` | `{ side: "inmate" \| "outside" }` | Summary. The officer states that this side heard the notice. It does not prove it |
| `POST /v1/live-sessions/{callId}/end` | | Summary. Safe to repeat |
| `GET /v1/live-sessions/{callId}/events?after=&limit=` | | `{ events: [event] }`, the stored events of one call |
| `GET /v1/live-sessions/{callId}/transcript?afterIndex=&limit=` | | `{ callId, machineTranscript, status, segments: [{ id, index, startMs, endMs, channel, language, text }], gaps, nextAfterIndex }`. `404` for a private call |
| `GET /v1/live/contacts` | | `{ contacts: [{ inmateId, prisonerNo, inmateName, contactId, relation, phoneEnd, private }] }`, verified contacts of this prison only. Audited |
| `POST /v1/live/ws-tickets` | | `201 { ticket, expiresInSeconds }`, one use |
| `GET /v1/live/health` | | `{ captureAvailable, workers, lastHeartbeatAt, storageFull }` |

**A party's device.** `Authorization: Bearer <the party's token>`; an officer's cookie is
ignored. `401` when the token is not valid or older than 2 minutes, `409` when the call is over.

| Method and path | Request | Response |
|---|---|---|
| `GET /v1/device/call` | | `{ callId, side, monitored, url, recorder, secondsLeft }`. `recorder` is the LiveKit participant that must be in the room before the parties may hear each other, or `null` |
| `POST /v1/device/notice-ack` | | `204`. Records the notice for this device's own side |

The specification's `/v1/device/calls/:id/…` paths need a device sign-in (G7), which does
not exist. These two take the call and side from the token instead.

`GET /call` is the browser page that uses all of this. `endReason` is one of
`ended_by_officer`, `party_left`, `expired`, `room_closed` or a failure code.

Session summary:

```json
{
  "sessionId": "…", "callId": "…", "status": "waiting|ready|active|ending|ended",
  "monitored": true, "inmateId": "…", "createdAt": "…", "expiresAt": "…",
  "notice": { "inmate": "… or null", "outside": "… or null" },
  "captureStartedAt": null, "endedAt": null, "endReason": null,
  "transcription": "…", "monitoring": "…", "failure": null, "failedAt": null,
  "missingAudio": []
}
```

A call to a privileged contact (an advocate) is `monitored: false`. It has no
listener token, no notice, no transcript and no analysis.

### Module 3: detections

| Method and path | Request | Response |
|---|---|---|
| `GET /v1/detections?category=&severity=&status=&callId=&limit=&cursor=` | | `{ notice, detections: [detection], nextCursor }`, newest first |
| `GET /v1/detections/{detectionId}` | | `{ notice, …detection, evidence: [evidence] }` |
| `GET /v1/detections/{detectionId}/evidence?context=0..10` | | `{ notice, detectionId, callId, evidence: [evidence], context: [{ segmentId, index, channel, startMs, endMs, text, language, timing, quoted }] }` |
| `POST /v1/detections/{detectionId}/review` | `{ outcome: "concern" \| "no_concern", note: "3 to 2000 characters" }` | `{ notice, …detection }`. `409 already_reviewed` if done before. **Starts nothing** |
| `GET /v1/calls/{callId}/analysis` | | `{ callId, monitored, callStatus, analysis, jobs: [job], jobCounts, detections: { pendingReview, reviewed } }` |

`analysis` is one of `not_analysed` (a private call), `not_started`, `in_progress`,
`incomplete` (a job failed or needs a person; **never shown as "nothing found"**) and
`done`.

**The detection object.** This is the stable structure Module 4 consumes:

```json
{
  "detectionId": "uuid",
  "callId": "uuid",
  "prisonId": "prison-a",
  "category": "coercion",
  "severity": "medium",
  "explanation": "What was said and why it may matter",
  "innocentReading": "The most likely harmless meaning",
  "startMs": 4000, "endMs": 7500,
  "channels": ["inmate"], "languages": ["kn"],
  "certainty": "low|medium|high",
  "specificity": "none|some|high",
  "immediacy": "none|days|now",
  "transcriptIncomplete": false,
  "timesSeen": 1,
  "model": { "provider": "google", "name": "gemini-3.5-flash-lite", "promptVersion": "v1" },
  "status": "pending_review",
  "requiresHumanReview": true,
  "review": null,
  "createdAt": "…", "updatedAt": "…"
}
```

After a review, `status` is `reviewed` and `review` is
`{ outcome, reviewedBy, reviewedAt, note }`. The worker may raise `severity` and
`timesSeen` while a detection is `pending_review` (merging overlapping live windows).
It never changes a reviewed detection.

**Evidence:**
`{ segmentId, quote, channel, startMs, endMs, language, timing: "provider|estimated" }`.
Every quote has been checked to occur, as whole words, in the stored line it cites.

---

## 3. WebSocket events (implemented)

```text
WS /v1/live/events?after=<eventId>
```

1. Get a ticket: `POST /v1/live/ws-tickets`. Nothing secret goes in the URL.
2. Connect, and send `{"type": "auth", "ticket": "…"}` as the first message within
   5 seconds.
3. A browser's `Origin` must be this service's own or equal `DASHBOARD_ORIGIN` (set it
   also when a proxy ends TLS). Refusals close with `1008`.
   After `WS_MAX_MINUTES` the server closes with `4001`: get a new ticket.

Every stored event has `type`, `eventId`, `callId` and `at`, plus the fields below.
Events of other prisons are never sent. Reconnect with `?after=<last eventId>` to
receive what was missed.

| `type` | Fields | Stored |
|---|---|---|
| `hello` | `eventId`, the point the feed resumes from | Sent once |
| `session.started` | `monitored` | Yes |
| `session.status_changed` | `status`, and `monitoring` or `transcription` | Yes |
| `session.participant_joined`, `session.participant_left` | `side` | Yes |
| `session.error` | `code` | Yes |
| `session.ended` | `reason`, `callStatus`, `recorded` | Yes |
| `transcript.final` | `segmentId`, `channel`, `startMs`, `endMs`; on the WebSocket also `text`, `language` | Yes |
| `transcript.gap` | `channel`, `startMs`, `endMs`, `reason` | Yes |
| `transcript.partial` | `callId`, `channel`, `startMs`, `text`. No `eventId`; may still change | No |
| `ping` | | After 10 s of quiet |

Clients must ignore types they do not know.

**Differences from the specification's page** (`WEBSOCKET_CONTRACTS.md`): the path is
`/v1/live/events`, not `/v1/events`; sign-in is a one-use ticket, not a cookie; events
come from PostgreSQL, not Redis Streams; `transcript.final` is the specification's
`segment.final`, `transcript.partial` its `caption.interim`, and `transcript.gap` its
`call.gap`. **`alert.created`, `alert.updated` and `system.health` are not sent yet.**

---

## 4. Planned contracts (not built)

### Module 4: alerts (consumes detections)

`PROPOSED`, from the specification's alert schema, adapted to the detection data that
exists:

- An alert is created **from a detection**, by the Module 4 code, never by the model.
  Keep `detectionId` on the alert so evidence and review history stay linked.
- `alertId`: `uuid`.
- `severity`: the four values above, copied from the detection.
- `state`: `new`, `acknowledged`, `in_review`, `escalated`, `closed` (specification).
- `outcome` when closed: `confirmed`, `false_alarm`, `unclear` (specification).
- Events, sent on `/v1/live/events` with an `eventId`:
  - `alert.created { alertId, detectionId, callId, category, severity, startMs }`
  - `alert.updated { alertId, state, assignedTo }`
- Endpoints (specification): `GET /v1/alerts`, `POST /v1/alerts/{id}/acknowledge`,
  `/playback`, `/close`, `/escalate`.
- Open decisions before building: G3 (automatic actions have no officer), G4
  (reopening), G5 (play before acknowledging), G6 (help-button alerts), G9 (blind
  samples and invalid output), G17 (who is on duty), G21 (reliable events). See
  `VIGILVOICE_DOCS/PROJECT_STATUS.md`.
- **To decide:** whether `POST /v1/detections/{id}/review` stays once alerts exist,
  or the alert workflow replaces it.

### Incidents

The specification has **no separate incident entity**: an alert's lifecycle
(`VIGILVOICE_DOCS/04_MODULE_4_ALERT_INCIDENT/INCIDENT_LIFECYCLE.md`) is the incident.
An `incidentId` should not be introduced without a team decision.

### Module 5: dashboard (displays)

The dashboard reads the endpoints and events above. It does not exist yet. Planned
endpoints in the specification and not built:
`GET /v1/dashboard/summary`, `GET /v1/calls?status=live`,
`GET /v1/search`, `GET /v1/reports`, `GET /v1/audit`, `/v1/admin/*`.

### Mobile app (device API)

Not built. Planned in `VIGILVOICE_DOCS/06_SHARED_BACKEND/REST_API_CONTRACTS.md`
(`/v1/device/*`). Device sign-in does not exist (G7). Until it does, a signed-in officer
hands each party a 2-minute link, and `/v1/device/call` and `/v1/device/notice-ack` work
with it (section 2).

---

## 5. Changing a contract

1. Open an issue or a pull request that changes this page first.
2. Get agreement from the owners of the modules that use it.
3. Add fields rather than renaming or removing them. Clients ignore what they do not
   know.
4. Update the tests that cover the endpoint or event.
