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
| `POST /v1/recordings` with authority reference, legal-call declaration, idempotency key, type sniffing and a 500 MB limit | Search (M1-08) |
| Duplicate-audio check per prison, retry without a second record | Encryption per recording (M1-02), malware scan, isolated conversion (M1-04) |
| Upload worker: SHA-256 check, ffmpeg conversion, parts of at most 235 s at pauses | Two-sided stereo (now mixed to mono, M1-05) |
| **Gemini `gemini-transcribe-1`** with word times and speaker labels; retries, rate limits, daily audio budget | A real 12-minute recording with human speakers (M1-14, M1-15) |
| Versioned transcript storage, segments, three reading endpoints with pagination, each read audited | Dashboard screens (M1-10 to M1-13, Module 5) |
| `GET /v1/recordings/{id}/audio` with Range support and the stored SHA-256, each request audited | Redis queue against a real server |
| `POST /v1/recordings/{id}/reprocess` (supervisors) makes a new transcript version for a failed recording | |
| `python -m vigilvoice.cleanup`: interrupted uploads, unused originals, crashed worker folders | |
| **Officer sign-in** (shared): scrypt passwords, HttpOnly session cookies, idle and absolute expiry, lockout, audited | A second factor; device sign-in |

**Real Google results, synthetic speech, 29 Dec 2026:** word similarity to the script
English 0.985, Hindi 0.981, Kannada 0.976 (Kannada came back without speaker labels); a
279.5 s file went in two parts and was joined in 16.1 s. Parts of 5.5 minutes or more
were refused with `503` every time, so parts are at most 235 s (gap G24).

**Module 01 is not complete.** Its backend is usable end to end with synthetic audio;
encryption, search, two-sided files, the screens and tests with human speakers remain.

## Module 02: live audio monitoring and transcription

| Built and tested | Remaining |
|---|---|
| **Calls between two browsers** on the page `/call`: officer sign-in, contact choice, 2-minute links, notice in three languages, timer, end button | **Phone line through SIP (M2-06): blocked.** No trunk or PBX, credentials, number, Redis or public address ([the exact list](backend/docs/LIVE_MONITORING.md#the-phone-line-sip-not-built-and-what-it-needs)) |
| Links only from a signed-in, authorised officer of the same prison; one call, one side, audited | A spoken notice (M2-05, needed for T4). It is shown as text, with sample wording |
| Call gate: unknown inmate, non-contact, unverified contact, other prison, privileged call, missing authority, one open call per inmate, no live worker, disk full | Device sign-in (G7), a second factor for officers |
| Each side captured separately, only after both notices | Two separate computers: needs a certificate and a reachable LiveKit |
| **Two-channel recording with SHA-256**, stored once, with playback and an integrity check | Encryption at rest (M1-02) |
| Gemini live transcription, one session per side, gaps for anything lost, daily audio budget | T5 with 12 minutes of human speech (M2-14); a real network block (M2-16, M2-17) |
| A call ends, and its room is removed, when the officer or a party ends it, a party is gone for 20 s, capture or recording fails, or time runs out | An alert within 10 s (T6): Module 4 |
| Worker heartbeats, one-use WebSocket tickets, events that resume after a break | `system.health` event (M2-11), re-transcription after the call (M2-12), demo video (M2-18) |
| A private call is not recorded, not transcribed and not joined, also between two browsers (T10) | |

**Real Google results, synthetic speech:** word similarity to the script **English 0.985,
Hindi 0.967, Kannada 0.976**, and 0.26 to 1.13 s from the end of a sentence to its final
line. Two real browsers with real Google: English and Hindi lines reached the officer's
page on the right side.

**Worth knowing:** Google finishes a line only when the speaker pauses, so someone who
talks without pausing is shown as interim text, and threat detection waits for the pause.

**Module 02 is not complete.** The phone line and the spoken notice are missing, and T4 to
T6 have not been run as written.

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

## Known limitation: the last words of a live call can be lost

If Google's session drops or stalls while the worker is collecting the last lines of a call,
those lines are not transcribed. **The loss is not silent:** the missing time is stored as a
`not_transcribed` gap, the transcript is marked `partial`, and the call's recording still
holds the audio.

- **Why:** the last step (`finish()` in `backend/vigilvoice/live_pipeline.py`) is tried once.
  A retry alone would not help a normally ended call: the call is already `ending` by then, and
  both the code and a database trigger (migration `0006`) allow a new provider session only
  while a call is `active`.
- **How often:** the regression test `test_a_dropped_session_is_resumed_without_losing_or_repeating`
  is intermittent for this reason. It failed in 2 of 35 repeated runs on 29 December, and every
  time when the drop was forced on the last piece of audio.
- **Not fixed.** The choices are to allow one reconnect while a normally ended call closes (a
  change to the call gate, which needs a second reviewer), or to transcribe the gap afterwards
  from the recording (M2-12).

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

The dashboard is in `dashboard/` and two apps are in `mobile/`, tested in a browser only. See the reports for
[Module 05](VIGILVOICE_DOCS/05_MODULE_5_OFFICER_DASHBOARD/MODULE_05_FINAL_REPORT.md) and
[Module 07](VIGILVOICE_DOCS/07_MOBILE_APPLICATION/MODULE_07_FINAL_REPORT.md).

## Option 2, Phase 1: test telephone exchange (SIP)

Asterisk 22.9 in Docker, on the branch `feature/sip-pbx-setup`. For test calls on a private network only.
It has no trunk, so the phone line (M2-06) stays blocked. [Setup guide](deploy/asterisk/README.md).

| Completed | Pending |
|---|---|
| Asterisk Docker setup, extensions `1001` and `1002`, echo number `600` | Calls between `1001` and `1002` on two real devices, both ways |
| Software SIP phones: calls with sound both ways, refused passwords and numbers (`tests/test_sip_pbx.py`) | Two people hearing each other in one call |
| Registration and call events, read-only | |
| **One Android phone, 29 Dec 2026**: registration, a call to `600`, a call from the exchange, echo heard ([results](deploy/asterisk/README.md)) | |

## Option 2, Phase 2: phones in a live call

On the branch `feature/sip-live-audio`. A phone that dials `700` joins a live call as one of its two sides,
through `vigilvoice/sip_bridge.py`; the existing live worker captures it unchanged
([design](backend/docs/LIVE_MONITORING.md#phones-on-the-test-exchange)).

| Built and tested, with software SIP phones, synthetic tones and speech | Remaining |
|---|---|
| Live sound both ways, each side on its own channel of the 16 kHz recording | Sound from an Android phone, and its capture by the live worker; two real devices; real speech |
| Each stored track traced to its SIP Call-ID through the bridge's log | The SIP Call-ID in the database (needs an agreed migration) |
| Lost sound shown as `unmonitored`, and recovery; hanging up, dialling again, and the officer ending the call | Sign-in for extensions (G7) |
| Nobody hears anybody until capture has started | A spoken notice (M2-05) |

**One Android phone, 30 Dec 2026:** joined through `700` as the inmate, and the tester heard a synthetic tone from
LiveKit. This was a 15-second test without the live worker, and nothing was recorded. A test of the phone's
microphone was **inconclusive**, because the call dropped before anyone spoke
([results](deploy/asterisk/README.md#phones-in-a-vigilvoice-live-call-phase-2)). The cause was a 5 ms limit in
Asterisk; a relay beside it (`deploy/asterisk/relay.py`) now avoids it, tested with cut messages but not with the
Android phone again.

**The main function of Phase 2 works, with synthetic sound (30 Dec 2026):** SIP phone, Asterisk, AudioSocket, bridge,
LiveKit, and the existing live worker, which consumed the sound of both phones on the right sides. Also tested: two
live calls at once without a mix-up, hanging up and dialling again, lost sound, the officer ending the call, and a bridge or
worker that dies. The 15 tests of the bridge and the exchange passed, and so did the 10 checks of
`backend/tools/sip_demo/demo.py --check`; the full suite was not run again
([results and start-up](deploy/asterisk/README.md#start-it-all-without-a-phone)).

**Pending:** the sound of an Android phone's microphone, two real phones, and any human voice. Transcription and
detection were off in these tests.

## Option 2, Phase 3: AI and several calls at once

On the branch `feature/sip-ai-multi-call`, which joins the SIP work with the Sarvam and threat-cue work of
`feature/live-audio`. The transcription, detection and alerts are the existing ones, unchanged except where noted
([how to run it](deploy/asterisk/README.md#two-calls-at-once-with-transcription-and-detection)).

| Part | State |
|---|---|
| Two real SIP calls at once through Asterisk, 4 phones | Works. New: extensions `1003` and `1004`, and a bridge that serves each inmate's own open call (`--line`) |
| Transcript lines and events of each call, by side | Works, with Gemini's adapter and with Sarvam's |
| A provider that drops its sessions, or whose balance is spent | Reconnects, or turns to the other provider (`AI_FALLBACK_PROVIDER`). Nothing was lost or repeated in the test |
| Alerts with severity, the words and their context, for the right call | Works. The same finding again does not raise a second alert |
| Code words | Each prison's own list, kept by supervisors on the dashboard (migration `0015`): exact matches raise an alert marked as such, and the meaning goes to the model as a hint. `CODE_WORDS_FILE` still gives hints only |
| A worker that dies ends only its own call | New: `LIVE_MAX_CALLS=1` and one worker for each call |
| Decisions | Every alert waits for an officer. Nothing acts on a finding |

**Real and fake in these tests (30 Dec 2026).** Real: Asterisk, the bridge, LiveKit, the workers with both provider
adapters, PostgreSQL and the API. Synthetic: the phones, which sent tones. **Fake: Google and Sarvam**, replaced by local
servers that answer by pitch. So the tests show that sound, lines and alerts stay in the right call. **They do not
show how well the AI hears or judges on a telephone line: no real provider was asked, as no key is set in the test
environment.** Earlier results with the real providers, without SIP, are in
[AI_PROVIDERS.md](backend/docs/AI_PROVIDERS.md) and [THREAT_DETECTION.md](backend/docs/THREAT_DETECTION.md).

| Tests run once for this phase | Result |
|---|---|
| SIP with AI (`test_sip_ai.py`, new), bridge, exchange | 17 passed |
| Existing tests of the AI, alerts and live calls | 348 passed. One first failed because LiveKit was configured in the shell of the run; it passed without that |
| `mypy` on the backend | 2 errors, both in `test_m08_crash.py` on Windows, from before this phase |

**Still open:** real Gemini or Sarvam on SIP sound; human voices; Android and real phones; more than two calls at once.
One bridge carries all lines, so if it dies, all its calls end. The SIP Call-ID is in the bridge's log, not in the
database.

## Option 2, Phase 4: the officer dashboard

On the branch `feature/sip-dashboard-mvp`, from `feature/sip-ai-multi-call`. The existing dashboard now shows the SIP
calls of Phase 3 from the phone to the officer's decision
([how to run it](deploy/asterisk/README.md#two-calls-on-the-officer-dashboard)).

| Part | State |
|---|---|
| Open calls, several at once | A card for each: prisoner, contact, call ID, start, running time, state, newest lines, alerts to review |
| States | Not monitored yet, monitored, not monitored, disconnected, failed, completed, with the reason |
| Transcript | Prisoner and outside party apart, interim and final lines, state of the provider. Missed lines are fetched after a lost connection |
| Alerts | Severity, reason and the exact words, on the call they belong to |
| Review | The existing acknowledge, review and decision, with history and audit log. **Nothing follows from a finding or a decision by itself** |
| Ending a call | The officer ends one call; the others go on |
| Test stand-ins | Named as such on every page, alert and transcript, so that they cannot pass for real AI findings |

**A fault found and fixed in the SIP bridge.** When four phones dialled at once just after the bridge started, LiveKit
sometimes never listed one phone's sound, and that call ended with `no_audio`: 2 of 6 starts. Phones now join
one after the other: 0 of 14 starts.

**Real and stand-in (30 Dec 2026).** Real: Asterisk, the bridge, LiveKit, both kinds of worker with the Gemini adapter,
PostgreSQL, the API, sign-in, the dashboard and a Chrome browser. Synthetic: the phones, which sent tones. **Stand-in: the
AI.** No real Gemini or Sarvam result was tested in this phase.

| Tests run for this phase | Result |
|---|---|
| `dashboard_demo.py --check`: two SIP calls in a real browser | 14 of 14 checks. Two earlier runs failed on the bridge fault above, one on a mistake in the check itself |
| `demo.py --check` (Phase 2) | 10 of 10 checks |
| `test_sip_ai.py`, `test_sip_bridge.py`, `test_sip_pbx.py` | 2, 6 and 9 passed |
| `test_live.py`, `test_dashboard.py` | 80 passed |
| `test_alerts.py`, `test_call_page.py` | 68 passed |
| Dashboard: type check, ESLint, vitest, production build | Clean, clean, 25 passed, built (13 pages) |
| `mypy --strict` on `vigilvoice` and the changed tests | No issues in 68 files |
| The full backend suite | **Not run for this phase** |

**Limits**

- Real Gemini or Sarvam on telephone sound, human voices, and two real phones are untested.
- No more than two calls at once were tried. One bridge carries all lines: if it dies, all its calls end.
- The database does not mark a call as SIP. The dashboard shows every live call, and the SIP Call-ID is only in the bridge's log.
- The notice is still read out by a person and recorded by an officer; no notice is played.
- Officers sign in with a password only, and phones on the exchange are not tied to a person.

## Test status

**The merged code has its own results in its pull request.** The table below is for `main` before
Modules 4 to 8, 29 December 2026, on the original developer's laptop, run as three groups in parallel.

| Kind of test | Result |
|---|---|
| Full suite (494 tests) | **476 passed, 1 failed, 17 skipped** (the failure is explained below) |
| Skipped | The 17 real-Google tests, which run only with `VIGILVOICE_REAL_GEMINI=1` |
| `mypy --strict` on the whole backend | No issues in 80 files |
| **Mocked parts**, in the suite | Google is a local fake speaking its protocol. In the browser and LiveKit tests the browsers, LiveKit, sign-in and PostgreSQL are real; the voices are tones |
| **Real Google, synthetic speech**: Module 2 (`test_gemini_real.py`) | 8 of 8 passed |
| **Real Google, synthetic speech, two real browsers** (`test_browser_call.py`) | 1 of 1 passed |
| Real Google, Module 1 recordings (`test_gemini_file_real.py`), run earlier that day | 5 of 5 passed |
| Real Google, Module 3, run earlier that day | 1 of 3 passed; the other 2 failed because Google returned `503` and a timeout |
| Human speakers, phones, two separate computers | **Not tested** |

**Two tests are intermittent:**

- `test_two_browsers_hold_a_monitored_call` failed in the run above: one of 18 sound readings
  had the wrong pitch. It then passed 6 of 6 times on its own, so it appears to be sensitive to
  load. The cause was not investigated further.
- `test_a_dropped_session_is_resumed_without_losing_or_repeating` passed in the run above, but
  fails at times because of the [known limitation](#known-limitation-the-last-words-of-a-live-call-can-be-lost).

The real-Google results in this table come from earlier runs; they were **not repeated** for this
merge.

## Security and privacy

- **Officer sign-in exists** (passwords and session cookies, migration 0009) but has
  **no second factor** and no limit by network address. Devices (the calling app)
  still have no sign-in (G7). The `x-dev-officer` stand-in remains for development on
  one machine only, and is not authentication.
- The audit log is append-only for the app roles, but not immutable.
- No real calls. Free-tier Gemini may use what is sent; use synthetic or acted data
  only.
- Full review: [backend/docs/SECURITY_REVIEW.md](backend/docs/SECURITY_REVIEW.md).
