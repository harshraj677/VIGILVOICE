# VIGILVOICE: current status

*29 December 2026. A summary for the team. The detailed record, the numbered gaps
(G1 to G25) and every open decision are in
[VIGILVOICE_DOCS/PROJECT_STATUS.md](VIGILVOICE_DOCS/PROJECT_STATUS.md). Task lists are in each
module's `DEVELOPMENT_TASKS.md`.*

**No module is complete.** All testing used synthetic or acted material. No real
prison call has been processed, and no figure here is real-world accuracy.

## Module 01: recorded audio analysis

| Built and tested | Remaining |
|---|---|
| `POST /v1/recordings` with authority reference, legal-call declaration and idempotency key | **Gemini transcription of recordings** (not connected: files wait as `queued`) |
| Duplicate-audio check per prison, retry without a second record | Search (M1-08), audio link and playback (M1-12) |
| Upload worker: checks and converts audio (ffmpeg) | Encryption per recording, malware scan, isolated conversion |
| PostgreSQL records, hash-chained audit log, row-level security by prison | Two-sided stereo (now mixed to mono) |
| Versioned transcript storage, segments, three reading endpoints, each read audited | A real 12-minute recording and a real 500 MB upload (T1) |

## Module 02: live audio monitoring and transcription

| Built and tested | Remaining |
|---|---|
| LiveKit 1.14.1 in Docker; one room per call; 2-minute join tokens | Browser call page (M2-04) and a test with two browsers (M2-01) |
| Call gate: unknown inmate, non-contact, unverified contact, other prison, privileged call, missing authority, one open call per inmate, no live worker | SIP trunk to an ordinary phone (M2-06) |
| Audio worker subscribes to **each side's track separately**, only after both notices | Two-channel recording with SHA-256 (M2-08) |
| Worker heartbeats, `GET /v1/live/health`; a monitored call is ended if capture is lost | Playing the notice audio (M2-05); today an officer only records that it was heard |
| One-use WebSocket tickets, origin check, events stored in PostgreSQL and resumable | Real sign-in for officers and devices (G7) |
| Gemini live transcription (`gemini-transcribe-live-1`), one session per side, gaps for anything lost, daily audio budget | Re-transcription after the call (M2-12), `system.health` event (M2-11) |
| A private call never reaches Gemini (tested with the real transcriber attached) | T4 to T6 with human speakers (M2-14); a real network block (M2-16, M2-17); demo video (M2-18) |

**Real Google results, synthetic speech (Gemini TTS and a Windows voice):** word
similarity to the script **English 0.985, Hindi 0.967, Kannada 0.976**; the two sides
stayed separate; a session was replaced before Google's limit with no audio lost; an
invalid key stopped with `auth:1007`. **0.26 to 1.13 s** from the end of audio to the
final line. Times of lines are estimated, as the live model gives none. The full path
(LiveKit, worker, Gemini, PostgreSQL) passed **4 of 5 runs**; the failed run's cause
was not found.

**Module 02 is not complete.**

## Module 03: AI threat detection

| Built and tested | Remaining |
|---|---|
| Detection worker with PostgreSQL job leases, live windows (last 40 lines) and whole-call analysis | |
| Gemini `gemini-3.5-flash-lite` with a strict JSON schema; every reply validated with Pydantic | A warning when rejected quotes rise (M3-09) |
| Seven categories: threat, abuse, coercion, planned violence, escape, prohibited activity, distress | Scripted and recorded test calls with consenting speakers (M3-10, M3-11, M3-13) |
| **Evidence validation**: each quote must occur, as whole words, in the line it cites (Kannada, Hindi, English) | Expected times in the test set (M3-14) |
| **Severity** low, medium, high, critical from fixed rules; capped at medium when uncertain or words are missing (except distress) | Ten unbroken repeats of the demo pair (M3-18) |
| Migration `0007`: jobs only for monitored calls (database trigger), **row-level security by prison**, column-level grants | The real model on live windows during a call |
| **Officer review**: once per finding, own prison only, audited; it starts nothing | The team to confirm: closing an alert also records this review |

**Synthetic evaluation, not real-world accuracy:** 25 invented, typed conversations
(15 concerning, 9 harmless, 1 with missing words). First run: 24 of 25 matched their
labels. Second run: Google failed 4 requests (`503`, timeout); 20 of the 21 answered
matched. **No harmless case was flagged in either run.** The one miss, both times, was
a Hindi-English threat to a witness's family that the model called coercion. Results:
[backend/docs/THREAT_DETECTION_RESULTS.md](backend/docs/THREAT_DETECTION_RESULTS.md).

> **AI detections are preliminary indicators, not proof.** They wait as
> `pending_review` until an authorised officer reviews the evidence. Nothing acts on
> them automatically.

Migration `0007` was reviewed, and applied to the original developer's development
database after a verified backup. It changed no existing rows.

## Module 04: alerts and incidents

| Built and tested | Remaining |
|---|---|
| **One alert for each new finding**, in the transaction that stores it; a repeat never makes a second | A run with real Gemini findings: tests use the real worker with a fake model |
| Lifecycle `open`, `acknowledged`, `under_review`, `escalated`, `resolved`, `dismissed`, enforced by the API and by a database trigger | Escalation by itself when nobody acknowledges in time (M4-05, G17) |
| Assignment, notes, evidence that must be opened before deciding, full history | Playing the audio before closing: there is no playback (M1-12) |
| Incidents from one or more alerts: details, assignment, notes, status, history | Reopening an alert (G4) |
| Eight alert and incident events on the existing WebSocket feed, by prison, without words or notes | A dashboard to show them (Module 5) |
| Help-request endpoint, marked apart from AI findings | A calling app to press the button, and device sign-in (G7) |
| Migration `0008`: row-level security by prison, column-level grants, nothing can be deleted by the app roles; refused access is audited (G12, Module 4 only) | Real officer sign-in (G7). **Not production security** |

It follows the Module 4 brief, which differs from the specification in state names and in
having incidents. The differences for the team to confirm are in
[API_CONTRACTS.md](API_CONTRACTS.md#module-4-what-is-left).

Changes outside Module 4: the detection worker raises alerts and starts a new finding
once an alert on the old one is closed; `live_events.call_id` may be null; and the live worker
takes the event lock before the audit lock when it starts a transcript, as the rest of the code does, to
avoid a deadlock.

## Module 05, calling app

Not started. Planned interfaces: [API_CONTRACTS.md](API_CONTRACTS.md#4-planned-contracts-not-built).

## Test status

**With Module 4, 29 December 2026, on a teammate's Mac (macOS, Python 3.13):** **430 passed,
0 failed, 11 skipped** (the real-Google tests, not run). Of these, 61 are Module 4 tests.
`mypy --strict` found no issues in 66 files. The files were run in groups, some at the same time. The three
timing tests below passed there.

The earlier checkpoint, 29 December 2026, on the original developer's laptop:

| Check | Result |
|---|---|
| Full suite (380 tests) | **366 passed, 3 failed, 11 skipped** |
| Skipped | The 11 real-Google tests, which run only with `VIGILVOICE_REAL_GEMINI=1` |
| Real Google, Module 2 (run separately) | 8 of 8 passed |
| Real Google, Module 3 (run separately) | 1 of 3 passed; the other 2 failed because Google returned `503` and a timeout |
| `mypy --strict` | No issues in 59 files |

### Known test failures

These three tests time audio against the clock. Each failed at least once and passed at
least once when run alone three times. They passed in the previous full run, their code
did not change, and they use no Module 3 code. The laptop was on battery at 1.2 GHz.
**The cause is not proven and they are not fixed.**

| Test | What failed |
|---|---|
| `tests/test_gemini_live.py::test_two_sides_stay_separate_and_in_order` | An estimated line end was 3000 to 3500 ms instead of about 1500 ms |
| `tests/test_gemini_live.py::test_a_dropped_session_is_resumed_without_losing_or_repeating` | No line was stored before the stream timed out |
| `tests/test_livekit_integration.py::test_separate_audio_from_both_sides_reaches_the_pipeline` | One pitch reading on one side was close to the other side's tone |

Next step: run them again on mains power, then decide whether the tests need more
tolerance or the code has a real timing fault.

## Security and privacy

- **Development sign-in only** (`x-dev-officer`, this machine only). Not
  authentication (G7).
- The audit log is append-only for the app roles, but not immutable.
- No real calls. Free-tier Gemini may use what is sent; use synthetic or acted data
  only.
- Full review: [backend/docs/SECURITY_REVIEW.md](backend/docs/SECURITY_REVIEW.md).
