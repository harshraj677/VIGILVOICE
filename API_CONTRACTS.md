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
| Alert, incident ID | `uuid` | string | | |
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

`GET /v1/ready` needs no sign-in: `200 { "ready": true }`, or `503`. A `422` for invalid
fields holds a list of `{ type, loc, msg }` instead, without the values sent.

`code` appears where a client may need to tell cases apart. Database or provider
failures return `503` without saying what failed.

### Authentication (implemented as a stand-in)

**Real sign-in does not exist yet (gap G7).** Until it does:

- The API works only with `APP_ENV=development` and `DEV_AUTH=true`, for requests
  made on the same machine (`127.0.0.1`, no proxy headers). Otherwise every request
  gets `503 "Sign-in is not built yet."`.
- The client sends `x-dev-officer: <staff number>`. The officer must exist and be
  active. **This header is a claim that nobody checks. It is not authentication.**
- Roles: `monitor` and `supervisor` may use every endpoint below. `auditor` and
  `admin` get `403`.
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

Recordings are **not sent to Gemini**: the worker checks and converts them, and they
wait as `queued`.

### Module 2: live calls

| Method and path | Request | Response |
|---|---|---|
| `POST /v1/live-sessions` | `{ inmateId, contactId, authorityRef }` | `201` session summary (below). Refusals: `unknown_inmate` 404, `not_a_contact` 422, `contact_not_verified` 422, `no_authority` 422, `no_worker` 503, `already_in_call` 409 |
| `GET /v1/live-sessions?limit=&cursor=` | | `{ sessions: [summary], nextCursor }` |
| `GET /v1/live-sessions/{callId}` | | Summary plus `participants: [{ side, connected, joins }]`, `tracks: [{ side, startedMs, endedMs, audioMs, invalidFrames }]` |
| `POST /v1/live-sessions/{callId}/tokens` | `{ role: "inmate" \| "outside" \| "listener" }` | `{ token, url, room, identity, expiresInSeconds }`. Device roles work only in development (G7) |
| `POST /v1/live-sessions/{callId}/notice` | `{ side: "inmate" \| "outside" }` | Summary. The officer states that this side heard the notice. It does not prove it |
| `POST /v1/live-sessions/{callId}/end` | | Summary. Safe to repeat |
| `GET /v1/live-sessions/{callId}/events?after=&limit=` | | `{ events: [event] }`, the stored events of one call |
| `GET /v1/live-sessions/{callId}/transcript?afterIndex=&limit=` | | `{ callId, machineTranscript, status, segments: [{ id, index, startMs, endMs, channel, language, text }], gaps, nextAfterIndex }`. `404` for a private call |
| `POST /v1/live/ws-tickets` | | `201 { ticket, expiresInSeconds }`, one use |
| `GET /v1/live/health` | | `{ captureAvailable, workers, lastHeartbeatAt }` |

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

### Module 4: alerts and incidents

Every endpoint needs a `monitor` or `supervisor` (see [Authentication](#authentication-implemented-as-a-stand-in)),
and answers only about that officer's prison. Something in another prison gives the
same `404` as something that does not exist. Reads, changes and refusals (`403`,
`404`) are written to the audit log. Bodies are JSON; unknown fields are refused.
Notes and reasons are 3 to 2000 characters.

| Method and path | Request | Response |
|---|---|---|
| `GET /v1/alerts` | Filters below | `{ notice, alerts: [alert], nextCursor }` |
| `GET /v1/alerts/assignees` | | `{ officers: [{ officerId, name, role }] }`: who an alert here can go to |
| `POST /v1/alerts/process-detections` | `{ detectionIds?: [uuid], up to 200 }` | `{ created: [alertId], skipped }`. For findings older than Module 4: new findings get an alert by themselves. Safe to repeat. Without IDs, takes up to 200 findings at a time |
| `GET /v1/alerts/{alertId}` | | Alert plus `finding` (the whole detection object, or `null`), `transcriptId`, `evidence: [{ segmentId, channel, startMs, endMs }]`, `incidentIds` |
| `GET /v1/alerts/{alertId}/evidence?context=0..10` | | `{ notice, alertId, callId, detectionId, evidence, context }`, in Module 3's shapes. **Opening it is recorded, and required before a decision** |
| `GET /v1/alerts/{alertId}/history` | | `{ alertId, history: [entry] }`, oldest first |
| `POST /v1/alerts/{alertId}/acknowledge` | | Alert. Assigns it to the officer if nobody has it |
| `POST /v1/alerts/{alertId}/assign` | `{ officerId, note? }` | Alert |
| `POST /v1/alerts/{alertId}/start-review` | | Alert |
| `POST /v1/alerts/{alertId}/notes` | `{ note }` | Alert |
| `POST /v1/alerts/{alertId}/escalate` | `{ reason }` | Alert |
| `POST /v1/alerts/{alertId}/resolve` | `{ assessment: "confirmed" \| "unclear", reason }` | Alert |
| `POST /v1/alerts/{alertId}/dismiss` | `{ reason }` | Alert, with assessment `false_alarm` |
| `POST /v1/live-sessions/{callId}/help` | `{ eventId: uuid }` | `201` alert; `200` if this event already raised it. **Development stand-in**, see below |
| `POST /v1/incidents` | `{ title, description, alertIds: [1 to 50], category?, severity?, assignedTo? }` | `201` incident detail |
| `GET /v1/incidents` | Filters below | `{ incidents: [incident], nextCursor }`, newest first |
| `GET /v1/incidents/{incidentId}` | | Incident plus `notice`, `alerts: [alert]`, `callIds`, `evidence: [{ detectionId, segmentId, channel, startMs, endMs }]` |
| `GET /v1/incidents/{incidentId}/history` | | `{ incidentId, history: [entry] }` |
| `POST /v1/incidents/{incidentId}/update` | Any of `{ title, description, category, severity }` | Incident detail |
| `POST /v1/incidents/{incidentId}/alerts` | `{ alertIds: [1 to 50] }` | Incident detail. Linking twice changes nothing |
| `POST /v1/incidents/{incidentId}/assign` | `{ officerId, note? }` | Incident detail |
| `POST /v1/incidents/{incidentId}/notes` | `{ note }` | Incident detail; the note is in the history |
| `POST /v1/incidents/{incidentId}/status` | `{ status: "in_progress" \| "resolved" \| "closed", reason? }` | Incident detail |

**Filters and pages.** Alerts: `severity` and `status` (repeat for several), `category`,
`source`, `callId`, `detectionId`, `assignedTo` (an officer ID, `me` or `none`),
`prisonId` (only the officer's own; any other gives `403 other_prison`), `limit` (1 to
200, default 50), `sort=newest` (default) or `urgent` (most severe, then newest).
Incidents: `severity`, `status`, `category`, `alertId`, `assignedTo` (ID or `me`),
`prisonId`, `limit`. Send `nextCursor` back as `cursor`, URL-encoded, with the same
filters and sort.

**The alert object:**

```json
{
  "alertId": "uuid", "prisonId": "prison-a", "callId": "uuid",
  "source": "ai", "detectionId": "uuid",
  "category": "threat", "severity": "high", "startMs": 4000, "endMs": 7500,
  "sourceAt": "…", "status": "resolved", "requiresHumanReview": false,
  "assignedTo": "officer uuid or null", "assignedAt": "…", "acknowledgedAt": "…",
  "reviewStartedAt": "…", "escalatedAt": null,
  "closure": { "assessment": "confirmed", "reason": "…", "closedBy": "officer uuid", "closedAt": "…" },
  "createdAt": "…", "updatedAt": "…"
}
```

`closure` is `null` until the alert is closed. `sourceAt` is when the finding was stored
or help was asked for; `startMs` is the place in the call. `category` is a detection
category or `help_request`. `source` is `ai` or `help_button`; a help alert has no
`detectionId`, `startMs`, `endMs` or `finding`. `confirmed` means an officer agrees the
passage needs attention. **It is not a finding of guilt.**

**The incident object:**

```json
{
  "incidentId": "uuid", "prisonId": "prison-a", "title": "…", "description": "…",
  "category": "threat", "severity": "high", "status": "open",
  "assignedTo": "officer uuid", "createdBy": "officer uuid",
  "closureReason": null, "resolvedAt": null, "closedAt": null,
  "createdAt": "…", "updatedAt": "…"
}
```

`category` may also be `help_request` or `other`. Left out, category and severity come from the most
severe alert. An officer may change an incident's severity; an alert's always follows
the rules in Module 3.

**A history entry:**
`{ historyId, action, actor, officerId, fromStatus, toStatus, note, detail, at }`.
`officerId` is `null` when the system acted. Assignments are the entries with action
`assigned`, with `detail.assignedFrom` and `detail.assignedTo`.

**Alert lifecycle.** The database refuses any other change.

| From | To | Who |
|---|---|---|
| `open` | `acknowledged` | Any officer, or only the assigned one if it has one |
| `acknowledged` | `under_review` | The assigned officer |
| `open`, `acknowledged`, `under_review` | `escalated` | The assigned officer, or a supervisor |
| `escalated` | `under_review` | A supervisor, who then has the alert |
| `under_review` | `resolved`, `dismissed` | The assigned officer, after opening the evidence |
| `escalated` | `resolved`, `dismissed` | A supervisor, after opening the evidence |

`resolved` and `dismissed` are final. There is no reopening (G4).

**Incident lifecycle.** `open` → `in_progress` → `resolved` → `closed`. `open` and
`in_progress` can also go straight to `resolved` or `closed`. A supervisor can take
`resolved` back to `in_progress`. `closed` is final. `resolved`, `closed` and reopening
need a `reason`.

**Who may do what:**

| Action | Monitor | Supervisor |
|---|---|---|
| Read alerts and incidents | Yes | Yes |
| Assign an alert | To themselves, if nobody has it | To any active monitor or supervisor here. An escalated one only to a supervisor |
| Add notes to an alert | Their own | Any |
| Open an incident | Yes, for themselves | Yes, for anyone here |
| Change, link, note, start or resolve an incident | Their own | Any |
| Assign, close or reopen an incident | No | Yes |

**Refusals** use the shape in [Errors](#errors):

```json
{ "detail": "This alert is open. Refresh and try again.", "code": "invalid_transition" }
```

| Status | `code` |
|---|---|
| `403` | `not_assigned`, `needs_supervisor`, `other_prison` |
| `409` | `invalid_transition`, `alert_closed`, `incident_closed`, `already_assigned`, `alert_not_acknowledged`, `alert_dismissed`, `event_reused`, `call_ended` |
| `422` | `evidence_not_reviewed`, `unknown_officer`, `needs_supervisor`, `unknown_alert`, `reason_required`, `too_many_alerts`; or FastAPI's list of invalid fields, without a `code` |

`401` (not signed in), `404` and `503` have no `code`.

**Example:**

```text
POST /v1/alerts/3f2a…/dismiss
x-dev-officer: TEST-001
{ "reason": "A figure of speech; the next line is a joke." }

200 { "alertId": "3f2a…", "status": "dismissed", "closure": { "assessment": "false_alarm", … }, … }
```

**How it fits Module 3.** The detection worker raises the alert in the transaction that
stores the finding, so there is one alert per finding. While the alert is not closed, it follows the
finding if a later window raises the severity. Closing an alert as `confirmed` or
`false_alarm` also records Module 3's own review (`concern` or `no_concern`) unless
someone already did. `unclear` does not, because Module 3 has no such outcome: the
finding stays `pending_review`. `POST /v1/detections/{id}/review` still works and does
**not** close the alert. The dashboard should use the alert endpoints.

**Help requests.** Implemented for the backend only. **No calling app exists.** When it
does, it should send one `eventId` per press and repeat it on retry. The alert is
`critical`, is marked `help_button`, and says only that help was asked for, also on a
private call. Until devices can sign in (G7) a development officer stands in for the
device, and the endpoint gives `503` outside development.

---

## 3. WebSocket events (implemented)

```text
WS /v1/live/events?after=<eventId>
```

1. Get a ticket: `POST /v1/live/ws-tickets`. Nothing secret goes in the URL.
2. Connect, and send `{"type": "auth", "ticket": "…"}` as the first message within
   5 seconds.
3. A browser's `Origin` must equal `DASHBOARD_ORIGIN`. Refusals close with `1008`.
   After `WS_MAX_MINUTES` the server closes with `4001`: get a new ticket.

Every stored event has `type`, `eventId` and `at`, plus the fields below. All but
incident events have `callId`.
Events of other prisons are never sent. Reconnect with `?after=<last eventId>` to
receive what was missed.

| `type` | Fields | Stored |
|---|---|---|
| `hello` | `eventId`, the point the feed resumes from | Sent once |
| `session.started` | `monitored` | Yes |
| `session.status_changed` | `status`, and `monitoring` or `transcription` | Yes |
| `session.error` | `code` | Yes |
| `session.ended` | `reason`, `callStatus` | Yes |
| `transcript.final` | `segmentId`, `channel`, `startMs`, `endMs`; on the WebSocket also `text`, `language` | Yes |
| `transcript.gap` | `channel`, `startMs`, `endMs`, `reason` | Yes |
| `transcript.partial` | `callId`, `channel`, `startMs`, `text`. No `eventId`; may still change | No |
| `alert.created` | The alert fields below | Yes |
| `alert.assigned`, `alert.acknowledged`, `alert.escalated` | `change` and the alert fields | Yes |
| `alert.updated` | `change`: `review_started`, `resolved`, `dismissed` or `severity_raised`; and the alert fields | Yes |
| `incident.created`, `incident.status_changed` | `change` and the incident fields below | Yes |
| `incident.updated` | `change`: `updated`, `alert_linked` or `assigned`; and the incident fields | Yes |
| `ping` | | After 10 s of quiet |

Alert fields: `alertId`, `callId`, `detectionId`, `source`, `category`, `severity`,
`startMs`, `status`, `assignedTo`. Incident fields: `incidentId`, `category`, `severity`,
`status`, `assignedTo`. They never carry names, notes, reasons, titles or transcript
words. Notes send no event. Alert and incident events are not in
`GET /v1/live-sessions/{callId}/events`.

```json
{ "type": "alert.created", "eventId": 5813, "at": "…", "alertId": "uuid", "callId": "uuid",
  "detectionId": "uuid", "source": "ai", "category": "threat", "severity": "high",
  "startMs": 4000, "status": "open", "assignedTo": null }
```

Clients must ignore types they do not know.

**Differences from the specification's page** (`WEBSOCKET_CONTRACTS.md`): the path is
`/v1/live/events`, not `/v1/events`; sign-in is a one-use ticket, not a cookie; events
come from PostgreSQL, not Redis Streams; `transcript.final` is the specification's
`segment.final`, `transcript.partial` its `caption.interim`, and `transcript.gap` its
`call.gap`. **`system.health` is not sent yet.**

---

## 4. Planned contracts (not built)

### Module 4: what is left

Alerts and incidents are [implemented](#module-4-alerts-and-incidents). They follow the
Module 4 brief, which differs from the specification. **The team should confirm these:**

| Specification | Built |
|---|---|
| States `new`, `in_review`, `closed` | `open`, `under_review`, and `resolved` or `dismissed` |
| No separate incident: an alert is the incident | An incident entity that groups alerts |
| Play the audio before closing | Open the transcript evidence before closing. Audio playback does not exist (M1-12) |
| Escalates by itself when nobody acknowledges in time | **Not built.** Needs the team's answer on who is on duty (G17) |
| Reopen a closed alert | **Not built** (G4). An incident can be reopened before it is closed |

Also not built: blind samples and windows whose AI output was invalid (G9).

### Module 5: dashboard (displays)

The dashboard is built. Its own endpoints are under `/v1/dashboard`: see
[its report](VIGILVOICE_DOCS/05_MODULE_5_OFFICER_DASHBOARD/MODULE_05_FINAL_REPORT.md#endpoints).
Sign-in and playback are on `feature/recorded-audio`. Planned
endpoints in the specification and not built: `POST /v1/auth/login`,
`GET /v1/dashboard/summary`, `GET /v1/calls?status=live`, `GET /v1/calls/{id}/audio`,
`GET /v1/search`, `GET /v1/reports`, `GET /v1/audit`, `/v1/admin/*`.

### Mobile app (device API)

Not built. Planned in `VIGILVOICE_DOCS/06_SHARED_BACKEND/REST_API_CONTRACTS.md`
(`/v1/device/*`). Device sign-in does not exist (G7). Today, device tokens are issued
only in development through `POST /v1/live-sessions/{id}/tokens`.

---

## 5. Changing a contract

1. Open an issue or a pull request that changes this page first.
2. Get agreement from the owners of the modules that use it.
3. Add fields rather than renaming or removing them. Clients ignore what they do not
   know.
4. Update the tests that cover the endpoint or event.
