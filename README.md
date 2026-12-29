# VIGILVOICE

**AI-assisted screening of authorised prison calls, so officers know what to listen to first.**

Entry for **Problem Statement 7** of the District Innovation Hackathon 2026: *"AI-Powered
Prison Voice Intelligence & Real-Time Threat Detection Web Application"* (title as
cited in our research; the official text is still to be checked, see
[Problem statement](VIGILVOICE_DOCS/00_PROJECT_FOUNDATION/PROBLEM_STATEMENT.md)).

> **Prototype. Use synthetic or acted audio only.** No real prison call has been
> processed. Recordings are stored unencrypted, and the development sign-in is not
> authentication.
>
> **AI detections are preliminary indicators, not proof.** Every detection waits for
> an authorised officer to review the evidence. The system never declares anyone
> guilty and never triggers any action on its own.

---

## The problem

Prison phones produce far more audio than officers can hear. Fifty phones in use for
8 hours a day would make 400 hours of audio daily (the 8 hours is an assumption, not a
measurement). Threats, pressure on witnesses, escape plans and people in distress can
be missed, while most calls are ordinary family conversations.

## Objectives

1. Transcribe authorised calls, recorded and live, in Kannada, English and Hindi.
2. Find seven kinds of concern from context, not keywords: threat, abuse, coercion,
   planned violence, escape, prohibited activity and distress.
3. Rank them by fixed severity rules (low, medium, high, critical), with the exact
   quoted words, a reason and the most likely harmless reading.
4. Leave every decision to an officer, and record who looked at what in an audit log.
5. Never monitor calls to an advocate, and process only audio the law authorises.

## Three components

| Component | Purpose | State |
|---|---|---|
| Calling app | Prisoner calls an approved contact from a department-owned fixed device | Not built. A browser page stands in for it |
| Backend | Python FastAPI API, workers, PostgreSQL, LiveKit, Gemini or Sarvam AI | **Partly built** (this repository) |
| Officer dashboard | Next.js screens for live calls, transcripts, alerts and reports | Built in `dashboard/`, tested with synthetic data |

## Five modules

| Module | Scope | State |
|---|---|---|
| 1. Recorded audio analysis | Upload, checks, conversion, transcript storage and reading | Built and tested with synthetic audio: Gemini transcription, playback, reprocessing. **Not complete**: no search or encryption |
| 2. Live monitoring and transcription | LiveKit calls, each side captured separately, Gemini live transcription, events | Calls between two browsers, live transcript and two-channel recording, tested with synthetic speech. **Not complete**: phones only through a test exchange, no spoken notice |
| 3. AI threat detection | Analysis of transcripts into evidence-backed findings for review | Backend built and tested on invented text. Not real-world accuracy |
| 4. Alerts and incidents | Alert queue, assignment, review, escalation, incidents | Backend built and tested with a fake model. No timed escalation; no real sign-in |
| 5. Officer dashboard | Screens, reports, analytics | Built in `dashboard/` and tested with synthetic data. The audit viewer needs a proposed migration |

Details: [PROJECT_STATUS.md](PROJECT_STATUS.md).

## Architecture

```text
Recorded file --> upload_worker ----------------------------+
Live call --> LiveKit --> live_worker --> Gemini or Sarvam -+--> PostgreSQL 16 (RLS, audit log)
                                                            |          |
                         detection_worker <-- final lines --+          v
                         Gemini or Sarvam     --> findings --> REST + WebSocket --> dashboard
```

More: [ARCHITECTURE.md](ARCHITECTURE.md). Interfaces between modules:
[API_CONTRACTS.md](API_CONTRACTS.md).

## Technology stack

| Area | Choice |
|---|---|
| Backend | Python 3.13, FastAPI 0.170, Uvicorn, Pydantic 2 |
| Database | PostgreSQL 16 (Docker), SQLAlchemy 2.1 async with asyncpg, Alembic |
| Live audio | LiveKit server 1.14.1 (Docker), `livekit` Python SDK 1.4 |
| AI | Google Gemini through `google-genai` 3.12: `gemini-transcribe-live-1` (live speech), `gemini-3.5-flash-lite` (detection), `gemini-3.8-flash-tts` (test speech only). Optional: Sarvam AI `saaras:v4` (speech) and `sarvam-105b` (detection) |
| Dashboard | Next.js 16 (static export), React 19, Tailwind CSS |
| Test phones | Asterisk 22 (Docker), software SIP phones |
| Checks | pytest, mypy `--strict`, vitest, ESLint |
| Planned | Calling app |

## Installation

Prerequisites: **Git**, **Python 3.13**, **Docker Desktop** (running). The commands
below are PowerShell on Windows, as used and tested for this project. Step-by-step
instructions for team members, with notes for macOS and Linux, are in
[TEAM_SETUP.md](TEAM_SETUP.md).

### Backend setup

```powershell
git clone https://github.com/harshraj677/VIGILVOICE.git
cd VIGILVOICE\backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
```

### Environment configuration

```powershell
Copy-Item .env.example .env                      # backend settings; replace every CHANGE_ME
Copy-Item ..\deploy\.env.example ..\deploy\.env  # Docker settings
```

- `deploy/.env`: `POSTGRES_PASSWORD`, and `LIVEKIT_KEYS` as `key: secret` (secret of 32+ characters).
- `backend/.env`: the same PostgreSQL password in `MIGRATION_DATABASE_URL` and
  `TEST_DATABASE_URL`, passwords of your choice for the two app roles, and the same
  LiveKit key and secret in `LIVEKIT_API_KEY` and `LIVEKIT_API_SECRET`.
- **Never commit a `.env` file, and never share yours.** Each developer makes their own.

### PostgreSQL and LiveKit setup

```powershell
docker compose -f ..\deploy\compose.yaml up -d --wait   # vigilvoice-pg on 127.0.0.1:5433, vigilvoice-livekit on 7880-7882
.\.venv\Scripts\python -m vigilvoice.setup_db           # creates the two app roles
.\.venv\Scripts\python -m alembic upgrade head          # all migrations
.\.venv\Scripts\python -m vigilvoice.setup_db --dev-officer TEST-001 --prison prison-a
```

The containers use their own names, ports and volume, so they do not clash with
other projects' databases.

### Gemini configuration

Optional. Without a key, the API, uploads and the test suite still work (tests use a
fake Google server). Live calls then record gaps instead of words, and no detection
runs.

```text
GEMINI_API_KEY=<your own key from Google AI Studio>
GEMINI_FILE_ENABLED=true     # recorded files
GEMINI_LIVE_ENABLED=true     # live transcription
DETECTION_ENABLED=true       # threat detection worker
```

On Google's free tier, **what you send may be used to improve Google's products**. Use
only synthetic or acted audio and text. Never put a key in code, documents or chat.

### Sarvam AI (optional)

A second provider for Hindi, Kannada, English and mixed speech. Gemini stays the default.

```text
AI_PROVIDER=SARVAM           # or GEMINI; TRANSCRIPTION_PROVIDER and DETECTION_PROVIDER choose apart
SARVAM_API_KEY=<your own key from dashboard.sarvam.ai>
DETECTION_ENABLED=true
```

Models, endpoints, prices, fallback and limits: [AI_PROVIDERS.md](backend/docs/AI_PROVIDERS.md).
Existing databases need `python -m alembic upgrade head` (migration `0014`).

### Run

```powershell
$env:APP_ENV = "development"; $env:DEV_AUTH = "true"
.\.venv\Scripts\python -m vigilvoice.serve               # API on http://127.0.0.1:8000
.\.venv\Scripts\python -m vigilvoice.live_worker         # second terminal, for live calls
.\.venv\Scripts\python -m vigilvoice.detection_worker    # third terminal, for detection
```

For a live call, open `http://127.0.0.1:8000/call` (needs a password:
`python -m vigilvoice.officers set-password TEST-001`). Scripts may send
`x-dev-officer: TEST-001` in development. Worked examples for uploads, live calls and
detections: [backend/README.md](backend/README.md).

**The whole chain on the dashboard**, on this computer only: two SIP calls at once, their transcripts and alerts, and an
officer's review. No key or phone is needed. **The AI in it is a local stand-in**, not Gemini or Sarvam:

```powershell
cd dashboard; npm ci; npm run build; cd ..\backend            # from the main folder; needed once
.\.venv\Scripts\python tools\sip_demo\dashboard_demo.py     # then: call, notice, speak
```

[Every step](deploy/asterisk/README.md#two-calls-on-the-officer-dashboard).

**Phones (SIP):** two software phones with synthetic voices, through Asterisk and LiveKit to the live worker, on this
computer only: [start-up](deploy/asterisk/README.md#start-it-all-without-a-phone). Two calls at once with
transcription and alerts: [set-up](deploy/asterisk/README.md#two-calls-at-once-with-transcription-and-detection). That was
tested with local stand-ins for Google and Sarvam, not with the real services. Real phones are only partly tested
([status](PROJECT_STATUS.md#option-2-phase-2-phones-in-a-live-call)).

## Running tests

```powershell
cd backend
.\.venv\Scripts\python -m pytest                                  # needs Docker running; makes its own test databases
.\.venv\Scripts\python -m mypy --strict vigilvoice migrations tests
$env:VIGILVOICE_REAL_GEMINI = "1"; .\.venv\Scripts\python -m pytest tests\test_gemini_real.py tests\test_detection_real.py -s   # real Google calls, uses quota
$env:VIGILVOICE_REAL_SARVAM = "1"; .\.venv\Scripts\python -m pytest tests\test_sarvam_real.py -s   # real Sarvam calls, costs money
```

**Latest full run** (29 December 2026, on `main`): **476 passed, 1 failed, 17 skipped**;
`mypy` clean on 80 files. The failed test passed 6 of 6 times when run alone, and one other test
is intermittent. The 17 skipped are the real-Google tests, which run only when asked for.
Details: [PROJECT_STATUS.md](PROJECT_STATUS.md#test-status).

## Team development

- Read [TEAM_SETUP.md](TEAM_SETUP.md) to get running, and
  [CONTRIBUTING.md](CONTRIBUTING.md) for branches, pull requests, migrations and
  contracts.
- Work on your module's branch, open a pull request into the default branch, and get
  a review before merging.
- Agree any change to [API_CONTRACTS.md](API_CONTRACTS.md) and any new migration
  number with the team first.

## Documentation

| Where | What |
|---|---|
| [PROJECT_STATUS.md](PROJECT_STATUS.md) | What works, what does not, test results |
| [VIGILVOICE_DOCS/](VIGILVOICE_DOCS/README.md) | Requirements, design and task lists for every module |
| [backend/README.md](backend/README.md) | Backend commands and behaviour |
| `backend/docs/` | Design and test records: security review, transcript storage, live monitoring, live transcription, threat detection |
