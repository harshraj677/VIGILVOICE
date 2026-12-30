# VIGILVOICE backend: recorded audio, live monitoring and threat detection

**Prototype, partly built. Use only test audio: files are stored unencrypted.**

Commands are PowerShell, run from `backend\`. Docker must be running.

## First-time setup

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
Copy-Item .env.example .env                  # then replace every CHANGE_ME
Copy-Item ..\deploy\.env.example ..\deploy\.env
docker compose -f ..\deploy\compose.yaml up -d --wait
.\.venv\Scripts\python -m vigilvoice.setup_db          # creates the two app roles
.\.venv\Scripts\python -m alembic upgrade head
.\.venv\Scripts\python -m vigilvoice.setup_db --dev-officer TEST-001 --prison prison-a
```

`POSTGRES_PASSWORD` must match the password in `MIGRATION_DATABASE_URL` and
`TEST_DATABASE_URL`. Use letters, digits, `-` and `_` in passwords. PostgreSQL
keeps the first password in its volume, so changing the file later has no effect.

The database is the container `vigilvoice-pg` on `127.0.0.1:5433`.

## Run

The development sign-in needs both settings below. `APP_ENV` is `production`
unless set, and the API then refuses to start with `DEV_AUTH` on.

```powershell
$env:APP_ENV = "development"
$env:DEV_AUTH = "true"
.\.venv\Scripts\python -m vigilvoice.serve       # binds to 127.0.0.1:8000
```

In a second terminal, with a `sample.wav` in the folder:

```powershell
$key = [guid]::NewGuid()                        # one per upload; reuse it to retry
curl.exe -X POST http://127.0.0.1:8000/v1/recordings -H "x-dev-officer: TEST-001" -H "Idempotency-Key: $key" -F "file=@sample.wav" -F "authorityRef=TEST-ORDER-1" -F "notLegalCall=true"
$env:FFMPEG_PATH = .\.venv\Scripts\python -c "import imageio_ffmpeg as f; print(f.get_ffmpeg_exe())"
.\.venv\Scripts\python -m vigilvoice.upload_worker --once
```

The `FFMPEG_PATH` line is only needed when ffmpeg is not installed.

**Transcription of recordings** uses `gemini-transcribe-1` when `.env` has
`GEMINI_FILE_ENABLED=true` and `GEMINI_API_KEY`. The audio goes inline in parts of at
most 235 s (`SPLIT_SECONDS`), with word times and speaker labels. Without both, the
worker checks and converts each waiting recording, leaves it `queued`, and exits with
code 1. **On a free-tier key Google may use the audio: synthetic or acted audio only.**

**Sarvam AI** can do this instead of Gemini, and live speech and detection too: `AI_PROVIDER=SARVAM` and
`SARVAM_API_KEY`. See [AI providers](docs/AI_PROVIDERS.md).

## Sign in

Real sign-in (migration 0009) needs a password, set by an operator:

```powershell
.\.venv\Scripts\python -m vigilvoice.officers set-password TEST-001   # asks twice, not shown
```

A browser then signs in with `POST /v1/auth/login` `{ "staffNo", "password" }` and gets
an HttpOnly session cookie. With curl, keep the cookie in a file:

```powershell
curl.exe -c cookies.txt -H "content-type: application/json" -d '{\"staffNo\":\"TEST-001\",\"password\":\"YOUR PASSWORD\"}' http://127.0.0.1:8000/v1/auth/login
curl.exe -b cookies.txt http://127.0.0.1:8000/v1/auth/me
```

`DEV_AUTH` (below) still accepts the `x-dev-officer` header in development, for
scripts and tests. There is no second factor yet.

## Read a transcript

```powershell
curl.exe http://127.0.0.1:8000/v1/recordings/CALL_ID/transcript/status -H "x-dev-officer: TEST-001"
curl.exe http://127.0.0.1:8000/v1/recordings/CALL_ID/transcript -H "x-dev-officer: TEST-001"
curl.exe "http://127.0.0.1:8000/v1/recordings/CALL_ID/transcript/segments?limit=100" -H "x-dev-officer: TEST-001"
```

Each reading of content is written to the audit log. The design and its limits
are in [transcript storage](docs/TRANSCRIPT_STORAGE_DESIGN.md).

## Play, retry, clean up

```powershell
curl.exe -o call.audio http://127.0.0.1:8000/v1/recordings/CALL_ID/audio -H "x-dev-officer: TEST-001"
curl.exe -X POST http://127.0.0.1:8000/v1/recordings/CALL_ID/reprocess -H "x-dev-officer: SUPERVISOR-001"
.\.venv\Scripts\python -m vigilvoice.cleanup              # report only
.\.venv\Scripts\python -m vigilvoice.cleanup --delete     # remove what it reported
```

- `audio` serves the original as uploaded, with `Range` support so a browser can
  seek, and the stored SHA-256 in `Repr-Digest`. Every request is audited.
- `reprocess` is for supervisors, and only for a recording whose transcription
  failed. The worker makes a new transcript version; the failed one is kept.
- `cleanup` finds interrupted uploads (`.part`), originals no call uses, and worker
  folders left by a crash, older than 24 hours (`--grace-hours`). It reports calls
  whose original is missing but never changes them. Each removal is audited.

## Live monitoring

**Live calls produce words only with Gemini or [Sarvam](docs/AI_PROVIDERS.md) configured.** Gemini was tested against
Google on 29 December 2026 with synthetic English, Hindi and Kannada speech (results in
[live transcription](docs/LIVE_TRANSCRIPTION.md)). Without it, every line is a gap. Use synthetic or acted
audio only. APIs, events and limits are in [live monitoring](docs/LIVE_MONITORING.md);
transcription is in [live transcription](docs/LIVE_TRANSCRIPTION.md).

To turn Gemini on, put `GEMINI_API_KEY=...` and `GEMINI_LIVE_ENABLED=true` in
`.env` and restart the worker. **On Google's free tier the audio may be used by
Google to improve its products**: use such a key only with synthetic or acted
audio. Each worker spends at most `LIVE_DAILY_AUDIO_MINUTES` of audio a day across
all calls.

One-time setup: set `LIVEKIT_KEYS` in `deploy/.env` as `key: secret`, and the same
key and secret in `.env` with `LIVEKIT_URL`. Then:

```powershell
.\.venv\Scripts\python -m pip install -e ".[dev]"
docker compose -f ..\deploy\compose.yaml up -d --wait
.\.venv\Scripts\python -m alembic upgrade head
$env:APP_ENV = "development"
.\.venv\Scripts\python -m vigilvoice.setup_db --dev-inmate P-1 --officer TEST-001    # prints two IDs
```

Add `--privileged` to that last command for a contact whose calls are private.

Run each in its own terminal. Start the worker first: a monitored call is
refused while no worker is alive, and **ended if its worker stops**.

```powershell
.\.venv\Scripts\python -m vigilvoice.live_worker
```

```powershell
$env:APP_ENV = "development"; $env:DEV_AUTH = "true"
.\.venv\Scripts\python -m vigilvoice.serve
```

**The easy way is the browser page.** Set a password once (see [Sign in](#sign-in)), open
`http://127.0.0.1:8000/call`, sign in, choose the contact and start the call. Open one
link in Chrome and the other in Edge or a private window, with headphones. How it works
and its limits: [calling from a browser](docs/LIVE_MONITORING.md#calling-from-a-browser).

Or make a call from the command line (replace the two IDs):

```powershell
$h = @{ "x-dev-officer" = "TEST-001" }
$api = "http://127.0.0.1:8000/v1/live-sessions"
$body = @{ inmateId = "INMATE_ID"; contactId = "CONTACT_ID"; authorityRef = "TEST-ORDER-1" } | ConvertTo-Json
$id = (Invoke-RestMethod $api -Method Post -Headers $h -ContentType application/json -Body $body).sessionId
"inmate","outside" | ForEach-Object { Invoke-RestMethod "$api/$id/notice" -Method Post -Headers $h -ContentType application/json -Body (@{ side = $_ } | ConvertTo-Json) }
$id
```

Speak into it with one tone for each side, in two more terminals (or add
`--wav acted.wav`, 16-bit mono):

```powershell
.\.venv\Scripts\python -m vigilvoice.dev_publish --officer TEST-001 --session SESSION_ID --side inmate
.\.venv\Scripts\python -m vigilvoice.dev_publish --officer TEST-001 --session SESSION_ID --side outside
```

Look and end. `monitoring` says whether audio is being captured now. An ended call has its
recording at `/v1/recordings/CALL_ID/audio`, and `/integrity` checks it against its hash:

```powershell
Invoke-RestMethod "http://127.0.0.1:8000/v1/live/health" -Headers $h
Invoke-RestMethod "$api/$id" -Headers $h
Invoke-RestMethod "$api/$id/transcript" -Headers $h      # lines, or gaps without Gemini
Invoke-RestMethod "$api/$id/end" -Method Post -Headers $h
```

To follow events, get a ticket and send it as the first WebSocket message. A
dashboard on another address also needs `DASHBOARD_ORIGIN` set to its exact origin:

```powershell
$ticket = (Invoke-RestMethod "http://127.0.0.1:8000/v1/live/ws-tickets" -Method Post -Headers $h).ticket
# open ws://127.0.0.1:8000/v1/live/events, then send {"type":"auth","ticket":"<ticket>"}
```

The server writes `libwebrtc` messages about port 3478 in the worker and
publisher. They are expected: clients are pointed at a STUN port on this machine
that nothing uses, so that they do not contact public servers.

## Threat detection (Module 3)

Analyses final transcript lines of monitored calls and stores **findings for a
person to review. A finding is never proof, and nothing acts on it.** Design,
severity rules and limits: [threat detection](docs/THREAT_DETECTION.md); results
on invented conversations: [results](docs/THREAT_DETECTION_RESULTS.md).

Set `DETECTION_ENABLED=true` with `GEMINI_API_KEY` in `.env`, then run:

```powershell
.\.venv\Scripts\python -m vigilvoice.detection_worker
```

```powershell
Invoke-RestMethod "http://127.0.0.1:8000/v1/detections?severity=high" -Headers $h
Invoke-RestMethod "http://127.0.0.1:8000/v1/detections/DETECTION_ID/evidence" -Headers $h
Invoke-RestMethod "http://127.0.0.1:8000/v1/calls/CALL_ID/analysis" -Headers $h
$review = @{ outcome = "no_concern"; note = "Checked the audio: a joke." } | ConvertTo-Json
Invoke-RestMethod "http://127.0.0.1:8000/v1/detections/DETECTION_ID/review" -Method Post -Headers $h -ContentType application/json -Body $review
```

Real-model tests: `$env:VIGILVOICE_REAL_GEMINI = "1"; .\.venv\Scripts\python -m pytest tests\test_detection_real.py -s`.

## Alerts and incidents (Module 4)

The detection worker raises **one alert for each new finding**. No extra process or
setting is needed. An officer acknowledges it, reads the evidence and decides; nothing
happens by itself. Every endpoint, state, role and event is in
[API_CONTRACTS.md](../API_CONTRACTS.md#module-4-alerts-and-incidents).

```powershell
.\.venv\Scripts\python -m vigilvoice.setup_db --dev-officer SUP-001 --prison prison-a --role supervisor
$api = "http://127.0.0.1:8000/v1"
Invoke-RestMethod "$api/alerts?sort=urgent&status=open" -Headers $h
Invoke-RestMethod "$api/alerts/ALERT_ID/acknowledge" -Method Post -Headers $h
Invoke-RestMethod "$api/alerts/ALERT_ID/start-review" -Method Post -Headers $h
Invoke-RestMethod "$api/alerts/ALERT_ID/evidence" -Headers $h       # required before deciding
$body = @{ title = "Threat on a call"; description = "What was heard"; alertIds = @("ALERT_ID") } | ConvertTo-Json
Invoke-RestMethod "$api/incidents" -Method Post -Headers $h -ContentType application/json -Body $body
$body = @{ assessment = "confirmed"; reason = "The words match the concern." } | ConvertTo-Json
Invoke-RestMethod "$api/alerts/ALERT_ID/resolve" -Method Post -Headers $h -ContentType application/json -Body $body
Invoke-RestMethod "$api/alerts/ALERT_ID/history" -Headers $h
```

Findings stored before migration `0008` have no alert. To raise them once:
`Invoke-RestMethod "$api/alerts/process-detections" -Method Post -Headers $h -ContentType application/json -Body "{}"`.

## Upgrading an existing database

```powershell
.\.venv\Scripts\python -m alembic upgrade head
```

Migrations `0009` (sign-in), `0010` (reprocessing) and `0011` (the recording of a live call,
stored once) change no rows. Migration `0008` adds the five alert and incident tables and lets
`live_events` hold their events. It changes no rows, and its downgrade refuses once there is an
alert. **Restart the API and the workers after them.** Migration `0007` adds `detection_jobs`, `detections` and `detection_evidence`, and
two keys on existing tables; it changes no rows, and its downgrade refuses once a
call has been analysed. Migration `0006` adds `transcription_streams` and three columns on
`transcript_segments`; it changes no rows, and its downgrade refuses once audio
has been sent to a provider. Migration `0002` changes no rows. If existing data breaks a new rule it stops and
changes nothing. Its downgrade refuses to run once a call has been confirmed as
separate from another with the same audio and authority reference.

## Verify the audit log

```powershell
.\.venv\Scripts\python -m vigilvoice.verify_audit --checkpoint D:\audit-checkpoints\vigilvoice.jsonl
```

Run it regularly. It connects as the owner and, when the chain is sound, adds the
newest position and hash to the file. **Keep that file where the database
administrator cannot write**, and protect it: deleting it loses the protection.
The default path, `var\audit-checkpoints.jsonl`, is on this machine and is only
good enough for development. Nothing schedules this yet.

## Security warnings

See [the security review](docs/SECURITY_REVIEW.md).

- **Sign-in has no second factor**, no limit by network address, and no screen to
  manage officers. Passwords are set from the command line only.
- **The development sign-in is not authentication.** The `x-dev-officer` header
  is a claim nobody checks. The localhost, `Host` and forwarding-header checks
  catch mistakes. A proxy that rewrites `Host` and removes those headers passes
  them. Never set `DEV_AUTH` on a server, or put a proxy or tunnel in front.
- **The audit log is not immutable.** The app roles can only add entries, but can
  add false ones. The database owner or a superuser can bypass the triggers and
  rewrite the chain. Checkpoints only show changes to entries made before them.
- The role is checked when a connection opens. A role changed afterwards is
  noticed only when the connection is replaced, so restart after changing roles.

## Checks

```powershell
.\.venv\Scripts\python -m pytest          # needs the database; creates its own
.\.venv\Scripts\python -m mypy .
```

Database tests fail, rather than skip, when the URLs are missing. Tests talk to a
fake Google server through the real SDK; nothing reaches Google. Real calls
(`tests/test_gemini_real.py`, `tests/test_gemini_file_real.py`,
`tests/test_detection_real.py`) run only when asked for:

```powershell
.\tools\make_test_speech.ps1          # synthetic English; add hi.wav/hi.txt, kn.wav/kn.txt yourself
$env:VIGILVOICE_REAL_GEMINI = "1"; .\.venv\Scripts\python -m pytest tests\test_gemini_real.py -s
```

The two app roles belong to the whole PostgreSQL server, so tests and development share them.
Some tests create temporary roles, so use them only against a development server.

## How uploads behave

- The officer's prison and role come from the `officers` table.
- The same key and the same request return the same call. A failed call is
  queued again, and a damaged or missing original is replaced with the new copy.
- The same key with anything different is refused (409).
- A new key with audio this prison already holds is refused (409) unless
  `confirmSeparate=true`, which is audited.
- A client that loses its key cannot retry that call. It gets 409 with the
  existing call's ID.
- If the job cannot be queued, the call is kept as `failed` with a reason and time.
- If the API stops between saving a call and queuing it, the worker queues it
  when it next starts.
- The API and worker will not start unless their database role has been checked.

## Stand-ins and pending work

| Area | Now | Still needed |
|---|---|---|
| Sign-in (G7) | Passwords (scrypt), session cookies, lockout, audited. `DEV_AUTH` in development | A second factor; device sign-in; officer management |
| Jobs | Files. Redis code exists | Test against a real Redis. Re-queue at start for Redis |
| Encryption | None | A key for each recording |
| Malware scan, isolated conversion | None | M1-04 |
| Two-sided stereo | Mixed to mono | M1-05 |
| Transcription | `gemini-transcribe-1`, real tests passed with synthetic hi/en/kn speech and a 4.7-minute file in 2 parts | A real 12-minute recording with human speakers (M1-18) |
| Playback, reprocess, cleanup | Built and tested | — |
| Live calls | Browser page, two-channel recording, live transcription | A spoken notice, a phone line (SIP), device sign-in |
| Search | Not built | M1-08 |
