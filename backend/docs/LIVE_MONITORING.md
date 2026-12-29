# Module 2: live monitoring

## Stage 1: assessment and plan (29 December 2026)

### Reused from Module 1

Sign-in stand-in and roles, `calls` (already has `source = 'live'`, `monitored`,
`notice_played_at`, `inmate_id`, `contact_id`), prison row-level security,
`transcripts` and `transcript_segments` (`channel` already allows `inmate` and
`outside`), the audit chain, checked database roles, and the migration pattern.

### Missing, and how this module handles it

| Missing | Handling |
|---|---|
| Device sign-in for the prisoner's app (G7) | An officer requests both participant tokens, in development only |
| Notice audio and the phone line (M2-05, M2-06) | An officer records that each side heard the notice. This is a statement, not proof |
| Screens to manage inmates and contacts (G8) | A development command adds synthetic ones |
| Authority orders table (G8) | Free text, as approved for uploads |
| Redis (never tested here) | Events are stored in PostgreSQL; interim text uses `NOTIFY` |
| Speech-to-text provider | Gemini Live (`gemini-transcribe-live-1`) since Stage 8, off unless configured. **Not yet tried against Google**: see [LIVE_TRANSCRIPTION.md](LIVE_TRANSCRIPTION.md) |

### How audio reaches the server

| Option | Verdict |
|---|---|
| **A server-side participant using LiveKit's Python SDK** | **Chosen.** One process, one track per side, 16 kHz mono 100 ms frames, and we decide when it joins |
| LiveKit Agents framework | Adds dispatch and a job runtime that nothing here needs yet |
| Egress | Writes recordings or streams out. A separate service that needs Redis, and not meant for low-delay frames |

FastAPI never carries audio. A trial on 29 December published synthetic audio
from two participants to a local LiveKit 1.14.1 and received each as a
separate track on the server.

The trial also showed clients being sent to public STUN servers. The server
configuration now overrides that.

### Process layout

```text
FastAPI  -- sessions, tokens, notice, history, WebSocket --> officer
   |  PostgreSQL (sessions, events, segments)
live_worker -- watches sessions, joins rooms --> LiveKit <-- two participants
```

## What was built (29 December 2026)

**Speech is transcribed only when Gemini is configured** (Stage 8,
[LIVE_TRANSCRIPTION.md](LIVE_TRANSCRIPTION.md)). Otherwise audio reaches the
server and is chunked, then dropped with a `transcription_not_connected` gap.
No audio is stored either way.

| Part | File |
|---|---|
| Sessions, events, failure and health rules | `vigilvoice/live.py`, migrations `0004_live`, `0005_live_safety` |
| Room tokens and the LiveKit server API | `vigilvoice/livekit_service.py` |
| REST, WebSocket tickets and health | `vigilvoice/live_api.py` |
| Event WebSocket | `vigilvoice/live_ws.py` |
| Server-side participant, supervisor and heartbeat | `vigilvoice/live_worker.py` |
| The API's watchdog | `vigilvoice/live_watch.py` |
| Chunking, retries, gaps and provider interface | `vigilvoice/live_pipeline.py` |
| Synthetic audio publisher | `vigilvoice/dev_publish.py` |

### REST

All need a monitor or supervisor, and see one prison only. Responses are not cached.

| Request | Body or query | Does |
|---|---|---|
| `POST /v1/live-sessions` | `inmateId`, `contactId`, `authorityRef` | Gate, room and session. A privileged contact makes a private call: never joined, no transcript, no authority needed. A monitored call is refused (503, `no_worker`) when no worker is alive |
| `GET /v1/live-sessions` | `limit`, `cursor` | History, newest first |
| `GET /v1/live-sessions/{id}` | | Status, monitoring, failure, notice, participants and tracks |
| `POST /v1/live-sessions/{id}/tokens` | `role`: `inmate`, `outside` or `listener` | A token for one room, 2 minutes to join. Party tokens only in development. A listener is hidden, cannot speak and needs the notice on a monitored call. Refused for a monitored call when no worker is alive |
| `POST /v1/live-sessions/{id}/notice` | `side` | The officer states that this side heard the notice |
| `POST /v1/live-sessions/{id}/end` | | Ends the call and deletes the room. Safe to repeat |
| `GET /v1/live-sessions/{id}/events` | `after`, `limit` | Stored events, without words |
| `GET /v1/live-sessions/{id}/transcript` | `afterIndex`, `limit` | Lines so far and gaps |
| `POST /v1/live/ws-tickets` | | A one-use ticket for the event WebSocket, valid 30 seconds |
| `GET /v1/live/health` | | `captureAvailable`, the number of live workers and the newest heartbeat |

A finished transcript is also readable through `/v1/recordings/{id}/transcript`.
Its lines are numbered in the order they were saved; order them by `startMs`.

`status` goes `waiting`, `ready` (notice complete), `active` (capture claimed),
`ending` and `ended`. An inmate has at most one session that is not `ending` or
`ended`.

**`monitoring` is what a dashboard may claim.** Do not work it out from `status`.

| `monitoring` | Means |
|---|---|
| `private` | A privileged call. Never captured |
| `pending` | Monitored, waiting for the notice, and a worker is alive |
| `monitored` | A live worker holds the call, is in the room and receives audio from every party present |
| `unmonitored` | A monitored call whose audio is not, or not fully, being captured now. `missingAudio` names the parties. It is ended, or becomes `monitored`, within seconds |
| `failed` | Capture failed. `failure` gives the code, and the call is ended |
| `ended` | Over, without a failure |

### Events: `WS /v1/live/events?after=N`

**Signing in.** A browser cannot set headers on a WebSocket, so it:

1. Calls `POST /v1/live/ws-tickets` over HTTP, signed in as usual.
2. Opens the WebSocket with no credential in the URL.
3. Sends `{"type": "auth", "ticket": "..."}` as its first message, within 5 seconds.

A ticket works once, for 30 seconds. Only its SHA-256 hash is stored. The
officer's role, prison and active flag are read again when it is redeemed, every
30 seconds after that, and the connection is closed after 15 minutes with code
4001: get a new ticket and reconnect with `after`. A browser's `Origin` must equal
`DASHBOARD_ORIGIN`. A client that sends no `Origin`, such as a server, is allowed;
it still needs a ticket. **The `x-dev-officer` header no longer signs anyone in
here.**

The first message after signing in is `hello` with the current `eventId`. After a
reconnect, send the last `eventId` seen as `after` and nothing stored is missed.
Without `after`, only new events arrive. Every stored event has `type`, `eventId`,
`callId` and `at`.

| `type` | Also carries |
|---|---|
| `session.started` | `monitored` |
| `session.participant_joined`, `session.participant_left` | `side` |
| `session.status_changed` | `status`, and, when they change, `monitoring`, `missingAudio`, `transcription` (`ok`, `degraded`, `down`) |
| `session.ended` | `reason`, `callStatus` |
| `session.error` | `code`, from the table below. Sent once per call |
| `transcript.final` | `segmentId`, `channel`, `startMs`, `endMs`, `text`, `language` |
| `transcript.gap` (added to the requested list) | `channel`, `startMs`, `endMs`, `reason` |
| `transcript.partial` | `callId`, `channel`, `startMs`, `text`. No `eventId`. See below |
| `ping` | Nothing. Sent after 10 idle seconds |

Close codes: 1008 not allowed, 4001 sign in again, 1011 a server fault.

**Interim text** (`transcript.partial`) is the newest line of each side that may
still change. It is held in `live_partials`, not in the event log:

- Only the worker can write it. The API role can read only its own prison's rows,
  through row-level security. It used to pass through PostgreSQL `NOTIFY`, which
  any database login can read or send, and which ignores row-level security.
  Nothing uses `NOTIFY` now.
- It is deleted when that side's final line is saved and when the call ends. It
  is never replayed: a reconnecting client gets the current line, if it is under
  10 seconds old.
- Each connection reads it about three times a second. A line changed twice in
  that time is sent once, with the newest text.
- The table is `UNLOGGED`: not in the write-ahead log, not replicated, and emptied
  if PostgreSQL crashes.

### Worker health, and failure

Each worker writes a heartbeat to `live_workers` every 2 seconds, apart from its
work, and holds the calls it captures with a 20 second lease renewed by that
heartbeat. A worker with no heartbeat for 10 seconds is treated as gone. A
running API also checks every 2 seconds, so a dead worker's calls are still ended.

**A monitored call whose audio cannot be captured is ended and the failure
recorded.** It is never handed to another worker, so it cannot quietly continue
unmonitored.

| `failure` code | Found by | When |
|---|---|---|
| `no_worker` | API | A monitored call is open and no worker is alive |
| `worker_lost` | API, or another worker | The worker holding the call stopped its heartbeat or its lease ran out |
| `capture_not_started` | API | 15 seconds after the notice, no worker has joined the room |
| `capture_start_failed` | Worker | It could not join the room within 15 seconds |
| `capture_lost` | Worker | Its connection to the room, or its audio processing, failed |
| `no_audio` | Worker | A party has been in the room for 15 seconds with no audio: no track, a muted microphone or a dead stream. After 3 seconds the call shows `unmonitored` |
| `database_lost` | Worker | It could not reach the database for 10 seconds. It closes the rooms at once and records this when the database is back |
| `worker_stopped` | Worker | It was shut down while capturing |

On failure, in one transaction: the code and time are saved on the session,
`session.error` and `session.status_changed` (`monitoring: failed`) are sent, and
`live_capture_failed` is audited. The room is then deleted, which disconnects
everyone; if LiveKit is unreachable, that is retried every few seconds. Finally
the worker, or a later one, closes the record: each side gets a
`capture_failed` gap from its last saved line to the failure, the transcript is
`partial`, and the call is `partial` (or `failed` with the code, when nothing was
captured). Reporting the same failure again, from the API and a worker or twice,
changes nothing: one error event and one audit entry.

The other ends, `expired` and `room_closed`, are not failures.

### Rules the worker applies

- It joins only a monitored call with the notice recorded for both sides, and
  subscribes only to the microphones of `inmate` and `outside`.
- A passing provider error is retried 3 times for a chunk. After 3 lost chunks
  in a row that side waits, longer each time, then tries again; an invalid key,
  50 sessions or an unavailable service stop it, and the rest is a gap. This is a
  transcription gap: the call goes on, because audio is still captured. The rules
  are in [LIVE_TRANSCRIPTION.md](LIVE_TRANSCRIPTION.md).
- At most 60 seconds of audio wait for transcription. More becomes a gap.
- A call is also ended at its time limit, or when its room is gone. The API ends
  expired calls too.

### Security review and limitations

Fixed on 29 December: interim text through `NOTIFY` (read or forged across
prisons by any database login); no browser sign-in for the WebSocket and no
CORS; calls left `ready` with no worker; a dead worker's call silently resumed by
another; a party with no audio not noticed; the API able to write
`transcript.final` and `transcript.gap` events.

| Remaining limitation | Effect |
|---|---|
| **Development sign-in is not authentication** | As in Module 1. Anyone on this machine can act as any officer, so can obtain a ticket or a party's token. Tickets are only as strong as the HTTP sign-in behind them. Production sign-in (G7) is not built: there, tickets and every endpoint return 503 |
| **Up to about 15 seconds of conversation can go uncaptured before a call is ended** | 10 seconds after a worker dies, 15 seconds of a party's silence on the line. During that time the call shows `unmonitored` |
| **If the API and every worker are down together, nothing ends a call** | Parties already in the room keep talking until they leave or LiveKit's empty-room timeout. No new token can be issued |
| Muting a microphone for 15 seconds ends a monitored call | The policy chosen. A muted track cannot be told apart from lost audio |
| An issued token cannot be withdrawn | A joined listener stays until the room ends, even if switched off. The event feed closes within 30 seconds |
| A room holds 5 participants, listeners included | A third officer listening could keep a party or the worker out |
| A second join with the same identity replaces the first | Whoever holds a party token can displace that party |
| Each WebSocket queries the database about three times a second | Load is untested |
| `live_open_prisons()` runs with the owner's rights | The API role can list which prisons have open calls, and nothing more |
| The database owner or a superuser can read `live_partials` | As with every table |
| Presence is polled each second | A shorter drop is not recorded. The audio gap still is |
| One worker handles calls in turn | A slow flush, up to 30 seconds, delays the others |
| Signalling and media are unencrypted on this machine | `wss://` and TURN are needed anywhere else |
| No rate limits on requests, tickets or WebSockets | Add with real sign-in |
| All times are `PROPOSED` | Untried on real devices or networks |

No threat assessment is made. When Module 3 adds one, a person must review it.

### Checked

288 tests pass and `mypy --strict` is clean over 47 files, tests included.

| Kind | Real | Fake |
|---|---|---|
| `test_live_pipeline.py` | The pipeline | Transcriber, frames |
| `test_live.py` | PostgreSQL, API, WebSocket, roles, migrations, supervisor and watchdog code | LiveKit, audio, transcriber, crashes (tasks cancelled, heartbeats aged) |
| `test_livekit_integration.py` | LiveKit 1.14.1, WebRTC audio, PostgreSQL, the API's watchdog | Transcriber (measures pitch), tones for speech |

The real LiveKit tests cover separate channels, a dropped and rejoined party, a
private call never joined, a party with no track, a muted party, and a worker
that dies, whose room the API closes and whose parties are cut off.

They are skipped if the server is not running. A further run used real
processes on a throwaway database: after the worker process was killed in the
middle of a call, the failure was recorded and both publishers were disconnected
10.2 seconds later, a new monitored call was refused, and a new worker closed the
record.

**Tested with Google on 29 December** (synthetic speech, `test_gemini_real.py`):
English, Hindi and Kannada transcribed, two sides at once, session rollover, an
invalid key, and a full call through LiveKit, the worker, Gemini and PostgreSQL.
Results and latency are in [LIVE_TRANSCRIPTION.md](LIVE_TRANSCRIPTION.md).

**Not tested:** browsers, mobile devices, a phone line, another network, long
calls, many calls at once, real (not synthetic) speech, and Google's timeouts and
rate limits, which cannot be caused on demand.

### Module 2 checklist (29 December 2026)

| Requirement | Verified by | State |
|---|---|---|
| No private call reaches Gemini | `test_a_private_call_never_reaches_gemini` (real LiveKit and transcriber: no connection, no stream row), `test_a_private_call_is_never_joined`, database gate tests | Verified |
| No unmonitored call reaches Gemini | Same: an unmonitored call is a private call; the trigger on `transcription_streams` refuses it | Verified |
| Both notices and authority enforced | `test_the_gate_refuses_and_audits`, the `transcription_streams` trigger tests (unnoticed, failed) | Verified |
| Capture failures make gaps and audit entries | `capture_failed` gap and `live_capture_failed` audit tests, the killed-worker LiveKit test | Verified |
| Final lines stored correctly | Real end-to-end test: both sides stored on their own channel with language and `estimated` timing; idempotent line tests | Verified with real speech |
| WebSocket reconnect | `test_events_arrive_and_resume_after_reconnecting` | Verified, server side only: no browser |
| Worker failure | Killed-worker tests, real LiveKit | Verified |
| Real and mocked tests told apart | `test_gemini_real.py` runs only with `VIGILVOICE_REAL_GEMINI=1`; file headers say what is fake | Done |
| Browser calling | **Not built**: no call page, no browser client tested | Missing |
| Phone (SIP) calling | **Not built** | Missing |
| Recording with SHA-256 (M2-08), notice audio (M2-05, M2-06), device sign-in (G7) | **Not built** | Missing |

The real end-to-end test has passed 4 of 5 runs. The failure was a 30 s wait in
which no line was stored, and its cause was not found.

### Not built

Real-speech testing of Gemini (no key yet), two-channel recording with SHA-256 (M2-08), playing the notice,
SIP to an ordinary phone, device and officer sign-in, a call page, the dashboard,
transcribing again after a call (M2-12), and detection (Module 3).
