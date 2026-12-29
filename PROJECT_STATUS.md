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
| Detection worker with PostgreSQL job leases, live windows (last 40 lines) and whole-call analysis | `alert.created` and the alert workflow (Module 4) |
| Gemini `gemini-3.5-flash-lite` with a strict JSON schema; every reply validated with Pydantic | A warning when rejected quotes rise (M3-09) |
| Seven categories: threat, abuse, coercion, planned violence, escape, prohibited activity, distress | Scripted and recorded test calls with consenting speakers (M3-10, M3-11, M3-13) |
| **Evidence validation**: each quote must occur, as whole words, in the line it cites (Kannada, Hindi, English) | Expected times in the test set (M3-14) |
| **Severity** low, medium, high, critical from fixed rules; capped at medium when uncertain or words are missing (except distress) | Ten unbroken repeats of the demo pair (M3-18) |
| Migration `0007`: jobs only for monitored calls (database trigger), **row-level security by prison**, column-level grants | The real model on live windows during a call |
| **Officer review**: once per finding, own prison only, audited; it starts nothing | Decision on whether review moves into Module 4 alerts |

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

## Modules 04 and 05, calling app

Not started. Planned interfaces: [API_CONTRACTS.md](API_CONTRACTS.md#4-planned-contracts-not-built).

## Test status

29 December 2026, on the original developer's laptop, on `feature/live-audio`.

| Kind of test | Result |
|---|---|
| Full suite (494 tests) | **477 passed, 0 failed, 17 skipped** |
| Skipped | The 17 real-Google tests, which run only with `VIGILVOICE_REAL_GEMINI=1` |
| `mypy --strict` on the whole backend | No issues in 80 files |
| **Mocked parts**, in the suite | Google is a local fake speaking its protocol. In the browser and LiveKit tests the browsers, LiveKit, sign-in and PostgreSQL are real; the voices are tones |
| **Real Google, synthetic speech**: Module 2 (`test_gemini_real.py`) | 8 of 8 passed |
| **Real Google, synthetic speech, two real browsers** (`test_browser_call.py`) | 1 of 1 passed |
| Real Google, Module 1 recordings (`test_gemini_file_real.py`), run earlier that day | 5 of 5 passed |
| Real Google, Module 3, run earlier that day | 1 of 3 passed; the other 2 failed because Google returned `503` and a timeout |
| Human speakers, phones, two separate computers | **Not tested** |

There are no known failures. In the last checks one LiveKit test failed in 1 of 490 because
of how it measured sound at the edge of a dropout. Its check was replaced by a stricter one,
which then passed 24 of 24 times under load.

## Security and privacy

- **Officer sign-in exists** (passwords and session cookies, migration 0009) but has
  **no second factor** and no limit by network address. Devices (the calling app)
  still have no sign-in (G7). The `x-dev-officer` stand-in remains for development on
  one machine only, and is not authentication.
- The audit log is append-only for the app roles, but not immutable.
- No real calls. Free-tier Gemini may use what is sent; use synthetic or acted data
  only.
- Full review: [backend/docs/SECURITY_REVIEW.md](backend/docs/SECURITY_REVIEW.md).
