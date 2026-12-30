# Module 2: live monitoring

Contents: [the plan](#stage-1-assessment-and-plan-29-december-2026),
[what was built](#what-was-built-29-december-2026),
[calling from a browser](#calling-from-a-browser), [the recording](#the-recording),
[the phone line](#the-phone-line-sip-not-built-and-what-it-needs),
[limits](#security-review-and-limitations), [checks](#checked) and
[what is missing](#not-built).

## Stage 1: assessment and plan (29 December 2026)

*Written before the work. The sections after it say what exists now.*

### Reused from Module 1

Sign-in stand-in and roles, `calls` (already has `source = 'live'`, `monitored`,
`notice_played_at`, `inmate_id`, `contact_id`), prison row-level security,
`transcripts` and `transcript_segments` (`channel` already allows `inmate` and
`outside`), the audit chain, checked database roles, and the migration pattern.

### Missing, and how this module handles it

| Missing | Handling |
|---|---|
| Device sign-in for the prisoner's app (G7) | A signed-in officer requests both participant tokens and hands them over |
| Notice audio and the phone line (M2-05, M2-06) | An officer records that each side heard the notice. This is a statement, not proof |
| Screens to manage inmates and contacts (G8) | A development command adds synthetic ones |
| Authority orders table (G8) | Free text, as approved for uploads |
| Redis (never tested here) | Events are stored in PostgreSQL; interim text uses `NOTIFY` |
| Speech-to-text provider | Gemini Live (`gemini-transcribe-live-1`) since Stage 8, off unless configured. Results with Google are in [LIVE_TRANSCRIPTION.md](LIVE_TRANSCRIPTION.md) |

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
[LIVE_TRANSCRIPTION.md](LIVE_TRANSCRIPTION.md)). Otherwise the words are missing, with a
`transcription_not_connected` gap. **A monitored call is recorded either way.** A private
call is neither recorded nor transcribed.

| Part | File |
|---|---|
| Sessions, events, failure and health rules | `vigilvoice/live.py`, migrations `0004_live`, `0005_live_safety`, `0011_live_recording` |
| Room tokens and the LiveKit server API | `vigilvoice/livekit_service.py` |
| REST, WebSocket tickets and health | `vigilvoice/live_api.py` |
| Event WebSocket | `vigilvoice/live_ws.py` |
| Server-side participant, supervisor and heartbeat | `vigilvoice/live_worker.py` |
| The API's watchdog | `vigilvoice/live_watch.py` |
| Chunking, retries, gaps and provider interface | `vigilvoice/live_pipeline.py` |
| Gemini Live sessions | `vigilvoice/gemini_live.py` |
| The two-channel recording | `vigilvoice/live_recording.py` |
| The browser page | `vigilvoice/call_page.py`, `vigilvoice/web/` |
| What a party's browser may ask for | `vigilvoice/device_api.py` |
| Synthetic audio publisher | `vigilvoice/dev_publish.py` |
| Phones on the test exchange | `vigilvoice/sip_bridge.py` |

### REST

All need a signed-in monitor or supervisor (`POST /v1/auth/login`), and see one prison
only. Responses are not cached. The two `/v1/device` requests are the exception: see
[Calling from a browser](#calling-from-a-browser).

| Request | Body or query | Does |
|---|---|---|
| `POST /v1/live-sessions` | `inmateId`, `contactId`, `authorityRef` | Gate, room and session. A privileged contact makes a private call: never joined, no transcript, no authority needed. A monitored call is refused (503) when no worker is alive (`no_worker`) or the audio disk is 95 % full (`storage_full`) |
| `GET /v1/live-sessions` | `limit`, `cursor` | History, newest first |
| `GET /v1/live-sessions/{id}` | | Status, monitoring, failure, notice, participants and tracks. Like the list: the inmate, the contact (relation and last digits), who transcribes each side, and the number of alerts |
| `POST /v1/live-sessions/{id}/tokens` | `role`: `inmate`, `outside` or `listener` | A token for one room, 2 minutes to join. A party's token may only send that side's microphone. A listener is hidden, cannot speak and needs the notice on a monitored call. Each one is audited. Refused for a monitored call when no worker is alive |
| `POST /v1/live-sessions/{id}/notice` | `side` | The officer states that this side heard the notice |
| `POST /v1/live-sessions/{id}/end` | | Ends the call and deletes the room. Safe to repeat |
| `GET /v1/live-sessions/{id}/events` | `after`, `limit` | Stored events, without words |
| `GET /v1/live-sessions/{id}/transcript` | `afterIndex`, `limit` | Lines so far and gaps |
| `GET /v1/live/contacts` | | The verified contacts of this prison's inmates, for starting a call. Numbers are cut to the last four digits. Audited |
| `POST /v1/live/ws-tickets` | | A one-use ticket for the event WebSocket, valid 30 seconds |
| `GET /v1/live/health` | | `captureAvailable`, the number of live workers, the newest heartbeat, `storageFull`, `standIns`: true if a test stand-in is set in the place of an AI, and `faults`: what a worker cannot do because of its setup |
| `GET /v1/recordings/{id}/audio` | `Range` | Plays the recording of an ended call. Audited |
| `GET /v1/recordings/{id}/integrity` | | Hashes the stored recording again and compares it. Audited |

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
4001: get a new ticket and reconnect with `after`. A browser's `Origin` must be this
service's own or equal `DASHBOARD_ORIGIN`. A client that sends no `Origin`, such as a
server, is allowed; it still needs a ticket. **The `x-dev-officer` header no longer signs
anyone in here.** Behind a proxy that ends TLS, set `DASHBOARD_ORIGIN` to the public
address: the service sees `http` there and would not recognise its own page.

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
| `recording_failed` | Worker | The recording could not be started or written, for example because the disk is full |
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

The other ends are not failures: `ended_by_officer`, `party_left` (someone who had joined
was gone for 20 seconds, `PARTY_LEFT_S`), `expired` and `room_closed`.

Two more `session.error` codes do not end a call. `recording_cut_short`: the recording
stops before the call did. `recording_not_stored`: it could not be completed after ten
tries, and the file was left where it is.

### Rules the worker applies

- It joins only a monitored call with the notice recorded for both sides, and
  subscribes only to the microphones of `inmate` and `outside`.
- A passing provider error is retried 3 times for a chunk. After 3 lost chunks
  in a row that side waits, longer each time, then tries again; an invalid key,
  50 sessions or an unavailable service stop it, and the rest is a gap. This is a
  transcription gap: the call goes on, because audio is still captured. The rules
  are in [LIVE_TRANSCRIPTION.md](LIVE_TRANSCRIPTION.md).
- At most 60 seconds of audio wait for transcription. More becomes a gap.
- A call is also ended at its time limit, when its room is gone, or when a party who had
  joined is gone for 20 seconds. This holds for private calls too. The API ends expired
  calls as well.
- Ending a call always means: the room is deleted, which disconnects everyone; what was
  received is transcribed; the recording is completed and hashed; the record is closed.

## Calling from a browser

One page, `/call`, served by the API. The officer uses it, and so does each party, on a
device of their own.

1. Once: an operator sets the officer's password with
   `python -m vigilvoice.officers set-password STAFF_NO`.
2. The officer opens `http://127.0.0.1:8000/call`, signs in, chooses a verified contact,
   gives the authority for monitoring and starts the call.
3. **Copy link** makes a link for one side. The officer gives it to that person, who has
   2 minutes to join.
4. The person opens it, reads the notice in English, Hindi and Kannada, and presses
   *I understand*. That records the notice for their side. The microphone is not used
   before that.
5. They hear each other only once both are in the room and, on a monitored call, the
   recorder is there too.
6. The officer sees who has joined, whether the call is being monitored, and the machine
   transcript as it is written. Reloading the page or restarting the service does not
   lose the call.
7. Either person or the officer ends the call.

| A party's link | |
|---|---|
| Who can make one | A signed-in monitor or supervisor of the prison whose call it is, while the call is open. Audited as `live_token_issued` |
| What it is | A LiveKit token for one room, one side and that side's microphone. It works for 2 minutes |
| Where it goes | It stands after the `#`, which browsers do not send to a server. The page takes it out of the address bar at once and never stores it |
| What it allows here | `GET /v1/device/call` and `POST /v1/device/notice-ack`, for its own side of its own call. An officer's cookie is ignored there |

**Limits.** Whoever holds a link can join as that person for 2 minutes. It is not tied to
a person or a device, and it can be used twice: the second use puts the first one out of
the call. A device sign-in (G7) would close this. The notice is **shown, not spoken**, and
its wording is a sample: the department must approve it, and native speakers must review
the Hindi and the Kannada.

**On separate computers.** Tested with two browsers (Chrome and Edge) on one computer. For
more than that, these are needed and none of them is set up here:

- a certificate, because browsers allow a microphone only over HTTPS (or on the same
  computer), and `DASHBOARD_ORIGIN` set to the public address if a proxy ends TLS;
- LiveKit at a `wss://` address in `LIVEKIT_URL`. `deploy/compose.yaml` opens its ports on
  this computer only, on purpose;
- on networks that block UDP, a TURN server.

## What each part is doing

`GET /v1/live-sessions/{id}/pipeline` (monitors and supervisors) says what was last observed of
each side and part, without any words or sound. The live worker saves its counters about every
2 seconds in `live_side_status` (migration `0015`): packets and milliseconds received, packets
left out, sound that was not transcribed, the last audio, and the provider's state with a reason.

| `stage` of a side | Means |
|---|---|
| `waiting_for_authorisation` | A notice is missing. No audio is taken |
| `connecting`, `disconnected` | The party has not joined, or has left |
| `no_audio` | On the line, but no sound came in the last seconds |
| `receiving_audio` | Sound arrives; no words in the last 30 seconds |
| `transcribing` | Sound arrives and words came back within 30 seconds |
| `provider_unavailable` | Sound arrives and is not transcribed. `reason`: `no_key`, `switched_off`, `auth`, ... |
| `reconnecting` | The provider failed and is tried again |
| `unknown` | The worker has not reported for 8 seconds |

`delays` is measured with the server's clock: from the end of the spoken line to its saving, and
from the newest quoted line to the alert. `estimated` is true where the provider gives no line
times, so the first figure then rests on our estimate of when the line was said.

The bridge appears only if it was started with `--state-path` and the API's `STATE_PATH`.

## The recording

With `LIVE_RECORDING_ENABLED=false` no sound of a live call is written to disk, and the rest of
this section does not apply. Then nobody can check a line by ear.

Otherwise each monitored call becomes one stereo WAV (16 kHz, 16 bit, about 4 MB a minute): the
inmate left, the outside party right. It is written straight from the two tracks, so it is
complete even where the transcript has gaps, and a line at `startMs` 12300 is heard
12.3 seconds into the file.

- During the call it is `originals/<call ID>.live`, at most about a second behind. At the
  end it gets its header, is hashed (SHA-256), made read-only and renamed. If the worker
  dies, the next one completes the file.
- The hash is stored once. Migration `0011` refuses to change it, for every role. The
  audit log has it too.
- `GET /v1/recordings/{id}/integrity` hashes the file again and answers `intact`, or
  `problem`: `changed` or `missing`. It cannot say who changed it.
- A call whose recording fails is ended. No monitored call starts while the disk is 95 %
  full.
- **It is not encrypted** (M1-02).

## The phone line (SIP): not built, and what it needs

The outside party should answer an ordinary phone (M2-06). **None of it exists.** The code
that is missing is small, but it can be neither built nor tested without these:

| Needed | State |
|---|---|
| **A SIP trunk**: an account with a telephone provider, or the prison's own exchange (PBX) if it offers SIP | None. The department or the team has to choose one, and it costs money |
| Its address, user name and password, and a phone number to call from | None |
| Clearance to connect internet calls to the public phone network for this purpose | Not asked. The provider and the department's legal adviser must answer it |
| LiveKit's [SIP service](https://github.com/livekit/sip): a separate program that talks to the LiveKit server through **Redis** | Neither is installed. LiveKit runs without Redis here |
| A server the provider can reach: a public address, port 5060, and UDP ports 10000 to 20000 for sound | This is a laptop behind a home router |

What is ready: a side is known only by its identity in the room, so a phone that joins as
`outside` goes through the same capture, recording and transcription. What remains to be
written then:

1. After the gate, ring the contact's `phone_e164` and join the phone as `outside`.
2. Play the notice when they answer (M2-05), and record it as given only when it has
   finished.
3. End the call on no answer, busy or hanging up.

A [test exchange](../../deploy/asterisk/README.md) (Asterisk, in Docker) lets SIP phones on one private
network join a live call: see [below](#phones-on-the-test-exchange). It has no trunk, so it reaches no
ordinary phone and does not change the table above.

Until then a second browser stands in for the phone, and the demo must say so. The phone
network beyond a trunk is not encrypted by us.

### Phones on the test exchange

`vigilvoice/sip_bridge.py`, for development. A phone that dials `700` joins the call's room as
`inmate` (extension `1001`) or `outside` (`1002`). The live worker, the database and the API are
unchanged: to them it is a party like any other. How to run it:
[deploy/asterisk](../../deploy/asterisk/README.md#phones-in-a-vigilvoice-live-call-phase-2).

| Step | What happens |
|---|---|
| Sound in | Asterisk ends the phone's RTP (G.711) and sends 8 kHz, 16-bit, mono over TCP (AudioSocket) to the bridge on this computer, 20 ms at a time, through a relay in its container that keeps each message whole (`deploy/asterisk/relay.py`). LiveKit carries it, and the worker's own stream gives the pipeline 16 kHz in 100 ms frames |
| Sound out | The other party's track goes back to the phone the same way |
| Which call | For each phone Asterisk makes a one-time ID and announces it with the extension and the SIP Call-ID through its password-protected event account. The stream must carry that ID, or it is refused. The bridge logs the SIP Call-ID with the LiveKit track ID, which `live_tracks` stores |
| Before capture | On a monitored call, silence both ways until the worker is in the room, so nobody talks unheard |
| The phone sends nothing | Nothing is sent on, so the worker's rules apply: `unmonitored` after 3 seconds, `no_audio` ends the call after 15. **Putting a call on hold does this too** |
| The phone hangs up | The party has left. Dialling `700` again within 20 seconds comes back to the same call; otherwise it ends (`party_left`) |
| The call ends or fails | The room is gone, and Asterisk hangs up both phones |

**Limits.** With `--session` a bridge serves one live call. With `--line 1001=INMATE` a pair of
phones belongs to an inmate, and a phone that dials joins the one call that inmate has open; two pairs
can hold two calls. If the bridge dies, all its calls end. A live worker takes every call unless
`LIVE_MAX_CALLS` limits it: with 1 and a worker for each call, a worker that dies ends one call, and a call
that no worker has room for ends as `capture_not_started`. The bridge signs in as an
officer with `--password-file`, or with the development sign-in (`DEV_AUTH`) without it. It is still for
development only: an extension is not yet tied to a prisoner
or a contact (G7). The SIP Call-ID is in the bridge's log only: keeping it in the database needs a
migration that the team has to agree on. The notice is not spoken (M2-05); the officer records it.
The way between the phone and Asterisk is not encrypted.

### Security review and limitations

Fixed on 29 December: interim text through `NOTIFY` (read or forged across
prisons by any database login); no browser sign-in for the WebSocket and no
CORS; calls left `ready` with no worker; a dead worker's call silently resumed by
another; a party with no audio not noticed; the API able to write
`transcript.final` and `transcript.gap` events.

| Remaining limitation | Effect |
|---|---|
| **Officers sign in with a password only** | No second factor, and no limit by network address. An account is locked for 15 minutes after 5 wrong passwords, so anyone who knows a staff number can lock it |
| **`DEV_AUTH` is not authentication** | With it on, anyone on this machine can act as any officer. It is refused in production |
| **A party's link is all it takes to join** | See [Calling from a browser](#calling-from-a-browser). It works for 2 minutes |
| **Recordings are not encrypted** | Anyone who can read the disk can hear them |
| **Up to about 15 seconds of conversation can go uncaptured before a call is ended** | 10 seconds after a worker dies, 15 seconds of a party's silence on the line. During that time the call shows `unmonitored` |
| **If the API and every worker are down together, nothing ends a call** | Parties already in the room keep talking until they leave or LiveKit's empty-room timeout. No new token can be issued |
| Muting a microphone for 15 seconds ends a monitored call | The policy chosen. A muted track cannot be told apart from lost audio |
| An issued token cannot be withdrawn | A joined listener stays until the room ends, even if switched off. The event feed closes within 30 seconds |
| A room holds 5 participants, listeners included | A third officer listening could keep a party or the worker out |
| A second join with the same identity replaces the first | Whoever holds a party's link can displace that party |
| A private call with no worker running | It ends when the officer ends it or at the time limit, not when someone leaves |
| Each WebSocket queries the database about three times a second | Load is untested |
| `live_open_prisons()` runs with the owner's rights | The API role can list which prisons have open calls, and nothing more |
| The database owner or a superuser can read `live_partials` | As with every table |
| Presence is polled each second | A shorter drop is not recorded. The audio gap still is |
| One worker handles calls in turn | A slow flush, up to 30 seconds, delays the others |
| The page and LiveKit's signalling use `http://` and `ws://` here | Accepted on this machine only. Sound between browser and LiveKit is always encrypted (DTLS-SRTP) |
| No rate limits on requests, tickets or WebSockets | |
| All times are `PROPOSED` | Untried on real devices or networks |

No threat assessment is made. When Module 3 adds one, a person must review it.

### Checked

| Tests | Real | Fake |
|---|---|---|
| `test_live_pipeline.py` | The pipeline | Transcriber, frames |
| `test_live.py`, `test_live_recording.py` | PostgreSQL, API, WebSocket, roles, migrations, files, supervisor and watchdog code | LiveKit, audio, transcriber, crashes (tasks cancelled, heartbeats aged) |
| `test_call_page.py` | Sign-in with a password in production mode, every live request without a session, with another role and from another prison, links, device requests | LiveKit |
| `test_gemini_live.py` | Google's SDK, PostgreSQL | Google |
| `test_livekit_integration.py` | LiveKit 1.14.1, WebRTC audio, PostgreSQL, the API's watchdog | Transcriber (measures pitch), tones for speech |
| `test_browser_call.py` | **Two browsers (Chrome and Edge), the page, sign-in, LiveKit, PostgreSQL** | Microphones (beeps from a file), transcriber |
| `test_browser_call.py`, the last test | All of the above **and Google** | Microphones (synthetic English and Hindi speech) |
| `test_gemini_real.py` | Google, with synthetic speech | |

The tests with Google run only with `VIGILVOICE_REAL_GEMINI=1`. Those with LiveKit or
browsers are skipped where these are not there. Results: [PROJECT_STATUS.md](../../PROJECT_STATUS.md#test-status).

A further run used real processes on a throwaway database: after the worker process was
killed in the middle of a call, the failure was recorded and both publishers were
disconnected 10.2 seconds later, a new monitored call was refused, and a new worker
closed the record.

**Not tested:** two separate computers, mobile devices, a phone line, another network,
calls longer than a few minutes, many calls at once, human speakers, and Google's rate
limits, which cannot be caused on demand.

### Module 2 checklist (29 December 2026)

| Requirement | Verified by | State |
|---|---|---|
| No private call reaches Gemini, is recorded or is joined (T10) | `test_a_private_call_never_reaches_gemini`, `test_a_private_call_between_two_browsers_leaves_nothing`, database gate tests | Verified |
| Both notices and authority enforced | `test_the_gate_refuses_and_audits`, the `transcription_streams` trigger tests | Verified |
| Calling between two browsers (M2-01, M2-04) | `test_two_browsers_hold_a_monitored_call` | Verified on one computer |
| Sign-in and prison isolation | `test_call_page.py`, in production mode | Verified. No second factor |
| Links only from an authorised officer, for 2 minutes | `test_call_page.py` | Verified. Not tied to a device |
| A call ends and is cleaned up when someone leaves | `test_call_page.py`, the browser test | Verified |
| Capture failures make gaps and audit entries, and end the call | `capture_failed` and `live_capture_failed` tests, the killed-worker LiveKit test | Verified |
| Final lines stored on the right side | Both real end-to-end tests | Verified with synthetic speech |
| Two-channel recording with SHA-256 (M2-08) | `test_live_recording.py`, the LiveKit and browser tests | Verified |
| The feed resumes after a break | `test_events_arrive_and_resume_after_reconnecting`, and `test_the_officers_page_finds_its_way_back_after_a_restart` in a browser | Verified |
| Phone calls through SIP (M2-06) | | **Blocked**: [what it needs](#the-phone-line-sip-not-built-and-what-it-needs) |
| Notice spoken to both sides (M2-05, T4) | | **Missing**: it is shown as text |
| Human speakers, 12 minutes without a pause (T5) | | **Not run** |
| An alert within 10 seconds (T6) | | Needs Module 4 |

### Not built

A spoken notice (M2-05), phone calls (M2-06), device sign-in (G7), transcribing again after
a call (M2-12, waits for the G11 decision), the `system.health` event (M2-11) and the
dashboard (Module 5).
