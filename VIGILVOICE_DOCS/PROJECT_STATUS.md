# Project status

*As of 29 December 2026. Specification: Sections 1 and 13.*

Parts of the backend for Modules 1, 2 and 3 are built. All three are on `main`. Live calls can be made between two browsers. They are transcribed by Gemini, tested on 29 December with **synthetic** English, Hindi and Kannada speech. Module 3 analyses transcripts into findings for a person to review, tested with the real model on 25 invented conversations. Recordings are transcribed by Gemini as well. The dashboard is built ([report](05_MODULE_5_OFFICER_DASHBOARD/MODULE_05_FINAL_REPORT.md)). Two apps are built and were tested in a browser only ([report](07_MOBILE_APPLICATION/MODULE_07_FINAL_REPORT.md)).

**The event runs on 29 and 30 December 2026, for 36 hours.**

Labels: `CONFIRMED` was decided by the team. `PROPOSED` needs team approval. `PENDING VERIFICATION` needs a test or an outside answer.

## What has been verified

| Item | State |
|---|---|
| Python code in specification Sections 5, 6 and 8 | The specification reports strict type checks and 8 automated tests passing, with Gemini simulated |
| Dashboard event hook | The specification reports that it builds with Next.js 16 |
| Severity rules and quote check | Run again for these documents. They behave as written, including on Kannada text |
| `LiveLeg` reconnection | Run again with a simulated connection. Two defects found, [G1](PROJECT_STATUS.md#known-gaps-in-the-specification) and [G2](PROJECT_STATUS.md#known-gaps-in-the-specification) |
| Database schema | Migrations `0001` to `0007` and `0009` to `0011` are on `main`. `0001` to `0007` (19 tables) applied to the development database and tested on PostgreSQL 16.16. The specification's other tables are not built |
| Technology choices | Backend, PostgreSQL and LiveKit run here. Dashboard and app not installed |
| Official problem statement | **Not found** in the project files. Requirements come from our specification |
| Real Gemini API | Tested 29 December: `gemini-transcribe-live-1` (live speech), `gemini-3.8-flash-tts` (making test speech), `gemini-3.5-flash-lite` (detection). `gemini-3.8-flash` timed out and its free tier allows 20 requests a day |
| Real speech, Kannada or English | Synthetic speech only (a Windows voice and Gemini TTS). No human speaker, no phone line |

## Latest verification (29 December 2026, stabilization checkpoint)

**An older record.** The latest results are in the root
[PROJECT_STATUS.md](../PROJECT_STATUS.md#test-status). The three failures below have since been
explained and fixed, and a very likely cause of the failed end-to-end run as well.

| Check | Result |
|---|---|
| Full test suite (380 tests) | **366 passed, 3 failed, 11 skipped**. The 11 skipped are the real-Google tests, skipped unless asked for, and run separately below |
| The 3 failures | `test_two_sides_stay_separate_and_in_order`, `test_a_dropped_session_is_resumed_without_losing_or_repeating` (fake Google server) and `test_separate_audio_from_both_sides_reaches_the_pipeline` (real LiveKit). All three time audio against the clock. Run alone three times, each failed at least once and passed at least once. They passed in the previous full run (341 tests) and use no Module 3 code. The laptop was on battery at 1.2 GHz. **Not fixed; unproven cause.** Re-run on mains power |
| Type check | `mypy --strict`: no issues in 59 files |
| Module 3 tests | 26 + 28 passed |
| Database and migration tests | 31 passed |
| LiveKit integration, run alone | 5 passed |
| Real Gemini, Module 2 (8 tests) | 8 passed. English 0.985, Hindi 0.967, Kannada 0.976 similarity; 0.26 to 1.0 s from end of audio to final line |
| LiveKit to Gemini end to end | **4 of 5 runs passed** in total (3 of 4 before, 1 of 1 now). The failed run's cause was not found |
| Real Gemini, Module 3 | First run 24 of 25 cases matched. Second run: 4 requests failed at Google (503, timeout); of 21 answered, 20 matched; 0 of 9 harmless cases flagged in either run. Invented text only, **not real-world accuracy** |

## Progress by stage

Stages are defined in [Development roadmap](10_TEAM_PROJECT_MANAGEMENT/DEVELOPMENT_ROADMAP.md). No stage is complete.

| Stage | Work | Status |
|---|---|---|
| 0 | Foundation documents | Written |
| 1 | FastAPI, database, login, roles, audit log | Built, with password sign-in. No second factor |
| 2 | Upload, transcription, transcript viewer, player | Upload, Gemini transcription, storage, reading, playback and reprocessing built. No search or screens |
| 3 | Detection | Backend built: jobs, findings, evidence, review, API. Tested with the real model on invented text. M3-10 to M3-13 (scripted calls with people) not done |
| 4 | Alerts | Backend built and tested with a fake model, 29 December: see [the summary](../PROJECT_STATUS.md#module-04-alerts-and-incidents). No timed escalation, playback rule or reopening |
| 5 | Live calls | Backend built and tested with real speech-to-text. Browser page and recording built. No spoken notice or phone line. T4 to T6 not run |
| 6 | Dashboard | Built and tested, 29 December. The audit viewer needs migration `0012`: see [the final report](05_MODULE_5_OFFICER_DASHBOARD/MODULE_05_FINAL_REPORT.md) |
| 7 | App | Calling app and officer app built in `mobile/`, tested in a browser. Not run on Android, and the backend has no device sign-in: see [the Module 07 report](07_MOBILE_APPLICATION/MODULE_07_FINAL_REPORT.md) |
| 8 | Security and privacy | Built and tested in a local worktree, not merged. Not complete: approvals, device sign-in, a server and Android tests are missing. See [the final report](08_SECURITY_PRIVACY/MODULE_08_FINAL_REPORT.md). Module 08, not a stage of the roadmap |

## Backend milestone: database (29 December 2026)

Details are in `backend/README.md` and `backend/docs/DATABASE_PROPOSAL.md`.

### Completed and tested on PostgreSQL 16

At this milestone 223 tests passed and the type check was clean. For current counts see [Latest verification](#latest-verification-29-december-2026-stabilization-checkpoint).

- Migration `0001`: `officers`, `inmates`, `approved_contacts`, `calls`, `audit_log`. Upgrade, downgrade and upgrade again
- Row-level security on `calls`, with separate API and worker roles
- Upload records and audit entries in one transaction, replacing the JSON files
- Hash-chained audit log: concurrent writers, edited entries and entries removed from the middle
- Failure reason and time, and retry without a second record
- Repair of a damaged original on retry
- Worker status changes, and re-queuing a call that has no job (file queue)

### Stand-ins

| Stand-in | Instead of |
|---|---|
| Development sign-in that trusts the staff number sent, this machine only | Real sign-in (G7) |
| File job queue | Redis Streams |
| Recording transcriber used in tests, and none in the app | Gemini |

### Not tested

- Redis against a real server (simulated only)
- Gemini for recorded files (Module 1 still sends nothing to Gemini). Live speech was tested later, see below
- A real 500 MB upload, or a 12 minute recording (T1)
- Several API processes at once
- A real ffmpeg install. Tests use the copy shipped by `imageio-ffmpeg`

### Transcript storage (29 December 2026)

Migration `0003`, applied to the development database. Details are in
`backend/docs/TRANSCRIPT_STORAGE_DESIGN.md`.

- Built and tested with a stand-in transcriber: versioned transcripts, timed
  segments, retry and spending limits, crash recovery, and three reading endpoints
- **Module 1 is not complete.** Gemini is not connected, and search and playback
  are not built

### Security fixes (29 December 2026)

Migration `0002` and the related code are built and tested. Details and what
remains open are in `backend/docs/SECURITY_REVIEW.md`.

- Idempotency key on every upload, and confirmation for repeated audio
- Database role checked on every new connection, with no start without it
- Narrower permissions, same-prison references, and `verify_audit` checkpoints
- Development sign-in only with `APP_ENV=development`. **Not authentication**

The audit log is not immutable, and checkpoints are not yet scheduled or stored
off this machine. A killed process can leave an audio file that no record refers to.

### Pending in this area

- Real sign-in, lockout and sessions
- Logging refused access (G12, needed for T11)
- Row-level security beyond `calls`
- Same-prison check for who verified a contact, when contacts are built
- Encryption for each recording, malware scan, isolated conversion, two-sided stereo

## Live monitoring backend (29 December 2026)

Migrations `0004` and `0005`, applied to the development database. Details and
limits are in `backend/docs/LIVE_MONITORING.md`.

- Built: live sessions, room tokens, a server-side participant that receives each
  side separately, chunking with limited retries, gap markers, REST and WebSocket
- Security and reliability fixes (`0005`): interim text moved from `NOTIFY` to a
  table behind row-level security; one-use WebSocket tickets and CORS for
  browsers; worker heartbeats; a monitored call whose audio cannot be captured is
  ended, recorded and audited
- Tested at the time: 288 tests passed and the type check was clean. Synthetic tones crossed a
  local LiveKit server, and a killed worker's call was ended. Transcribers in
  tests are fake
- Stage 8, live speech-to-text (`0006`, applied to the development database):
  `gemini-transcribe-live-1` over the Live API, one connection per side, checked
  against the call's gates by PostgreSQL before each session; unanswered audio
  sent again to a new session; gaps for anything lost; a daily audio budget. Times
  are estimated, as Google's live model gives none. Design and limits:
  `backend/docs/LIVE_TRANSCRIPTION.md`
- Real Google, with **synthetic** speech (Gemini TTS and a Windows voice), no human
  speaker and no phone line: English 0.985, Hindi 0.967 and Kannada 0.976 word
  similarity to the script; the two sides kept apart; a session replaced before
  Google's limit with no audio lost; an invalid key stops with `auth:1007`; a
  private call made no request. 0.26 to 1.13 s from end of audio to the final line
- The LiveKit-to-Gemini end-to-end test (real LiveKit, worker, Gemini and
  PostgreSQL) passed 4 of the first 5 runs. A likely cause was found and fixed: speech in
  the first second could stop a side's transcription for the whole call
- Added later that day: the call page `/call`, 2-minute links, a two-channel recording
  with SHA-256 (`0011`), and ending a call when someone leaves
- Timeouts, rate limits and recovery were tested with a fake Google server only
- Up to about 15 seconds of a call can go uncaptured before it is ended

**Module 2 is not complete.** What remains (task list:
[Live monitoring tasks](02_MODULE_2_LIVE_MONITORING/DEVELOPMENT_TASKS.md)):

- SIP trunk to an ordinary phone (M2-06): **blocked**, see `backend/docs/LIVE_MONITORING.md`
- Speaking the notice (M2-05); today it is shown on the page
- A second factor for officers, and a sign-in for devices (G7)
- A test between two separate computers
- Transcribing again after the call (M2-12), after the G11 decision
- `system.health` event (M2-11)
- T4, T5 and T6 with human speakers on browsers or phones (M2-14)
- A real network block to Gemini during and at the end of a call (M2-16, M2-17)
- Backup demo video (M2-18)
- Call gate: a test where the check itself fails, and time-of-day and weekly limits (M2-02)
- A test for G1 (connection drops while ending) (M2-09)

## Threat detection backend (29 December 2026)

Migration `0007`, reviewed and applied to the development database on 29 December after a
verified backup (see `backend/docs/THREAT_DETECTION.md`). Details: `backend/docs/THREAT_DETECTION.md`; results on invented
conversations: `backend/docs/THREAT_DETECTION_RESULTS.md`.

- Built: analysis jobs for monitored calls only (a database trigger refuses
  others), live windows and whole-call analysis, a strict schema, quote checks in
  three scripts, fixed severity rules (low, medium, high, critical), merging,
  findings that wait for a person's review, an audited API
- Real model (`gemini-3.5-flash-lite`): 24 of 25 invented cases matched their
  labels in the first run; in the second, Google failed 4 requests and 20 of the 21
  answered matched. No harmless case (of 9) was flagged in either run. **Not
  real-world accuracy**: 25 invented, typed conversations
- Not yet: alerts (`alert.created`, Module 4), a warning when rejected quotes rise,
  the scripted and recorded test calls (M3-10, M3-11, M3-13), expected times (M3-14),
  ten unbroken answers for the demo pair (M3-18), the real model on live windows
- A finding is never proof. Nothing acts on it: alerts are Module 4

## Known gaps in the specification

These were found while preparing these documents. The fixes are **proposed**. "Tested" means the behaviour was reproduced by running the code; the others come from reading it.

| ID | Stage | Problem | Proposed fix |
|---|---|---|---|
| G1 | 5 | **Tested.** If the Gemini connection drops while a call's audio stream is being ended, `LiveLeg.run()` waits forever. The end marker has already been taken from the queue. | Remember that the end marker was seen, and leave the loop after a failure |
| G2 | 5 | **Tested.** When a session fails, the 100 ms frame being sent is lost. | Keep the current frame and send it first in the next session |
| G3 | 4 | An automatic escalation has no officer, but `alert_actions.officer_id` is `NOT NULL`. The timer cannot record what it did. | Allow null, and add an `actor` column with the value `system` |
| G4 | 4 | The rules say an alert can be reopened and its first decision kept. There is no reopen endpoint, and the outcome is stored only on the alert, so reopening erases it. | Add `POST /v1/alerts/:id/reopen` and an `outcome` column on `alert_actions` |
| G5 | 4 | If an officer plays a clip before acknowledging the alert, it does not move to `in_review` later. They must play it again before closing. | Enable Play only after acknowledgement, or move to `in_review` on acknowledgement if that officer has already played it |
| G6 | 5 | The help button raises a critical alert, but `alerts` requires evidence, a rationale, an innocent reading and a model. On a private legal call there is also no clip, yet closing requires playback. | Add a `source` column (`ai` or `help_button`), make the AI fields optional for help alerts, and skip the playback rule when there is no recording |
| G7 | 1 | No columns exist for the password hash, one-time code secret, failed sign-ins or prisoner PIN. The 15 minute idle timeout is not implemented, because nothing extends or shortens `expires_at`. | Add the columns, and update `last_seen_at` on user requests only, not on WebSocket checks |
| G8 | 1, 6 | There are no tables or endpoints for authority orders, retention settings, approved contacts or supervisor proposals. The call gate depends on the first and third. | Add them to the first migration, with admin endpoints |
| G9 | 3, 6 | There is nowhere to store blind samples, test alerts or windows that need a person because the model output was invalid. T12 depends on blind samples. | Add a `review_items` table with a `kind` column |
| G10 | 6 | Deleting an expired call fails if it has alerts. `segments` cascade on delete, `alerts` and `alert_actions` do not. | Decide what must survive. Either delete the audio and transcript but keep the call row, or cascade |
| G11 | 5 | A live call is transcribed again after it ends. Both sets of segments would appear in search, and new start times could raise an alert that was already closed. | Mark the live segments as replaced, and compare new findings with closed alerts too |
| G12 | 1 | T11 requires refused access to be logged. `act()` raises "not found" before it writes an audit entry. | Write the refusal in its own transaction |
| G13 | 4 | `alert.updated` should carry `assignedTo`, but the code does not send it. Redis also returns every value as text, so `startMs` would arrive as a string. | Store each event as one JSON field and decode it before sending |
| G14 | 1 | The audit `detail` column is outside the hash, so changing it would not show. `TRUNCATE` is not blocked by the row trigger. | Include `detail` in the hash. Remove `TRUNCATE`, `UPDATE` and `DELETE` rights from the application's database user |
| G15 | 5 | The database blocks a recording of a private call, but not transcript segments for one. | Add a trigger that rejects segments when the call is not monitored |
| G16 | 1 | Row-level security by prison is listed as a control, but no policy is written. | Add policies in the first migration and test them without the API |
| G17 | 4 | High alerts go to "the assigned officer", but an alert has no owner until someone acknowledges it. There is also no record of who is on duty. | For the demo, show high alerts to every signed-in monitor |
| G18 | 6 | The API table gives reports to supervisors only. The permissions table also gives them to auditors, without names. | Follow the permissions table |
| G19 | 3 | A highly specific abuse finding with no time frame is rated review, while a less specific one is rated medium. | Ask prison operations whether highly specific abuse should be medium |
| G20 | 3 | `Segment.id` is text in the detection code and a number in the database. Passing the number is rejected. | Convert to text when building a window |
| G21 | 4 | Alert events are published after the database commit. If Redis fails then, the change is saved, but the officer sees an error and other dashboards miss it. | Write events to an outbox table in the same transaction, and publish from there |

## Found during the foundation review

New problems, found on 29 December 2026. The fixes are `PROPOSED`.

| ID | Stage | Problem | Proposed fix |
|---|---|---|---|
| G22 | 2, 3, 5 | Google has replaced or deprecated all three Gemini models named in the specification. | Use the models in [Technology stack](00_PROJECT_FOUNDATION/TECHNOLOGY_STACK.md#gemini-models), after a real test request |
| G23 | 1 | The team chose SQLAlchemy. The specification's database code uses `asyncpg` directly and will not run unchanged. | Use one SQLAlchemy async engine, and rewrite the code with the same locking and transactions |
| G24 | 2 | The planned 25 minute split is longer than the new file model allows with speaker separation (15 minutes). | Split single-channel files at 14 minutes |
| G25 | 1 | The schema lacks things the documents need: a prisons table, speaker labels, specificity and immediacy on alerts, call length and weekly limits. | Add them to the first migration |

## Gap review

No gap has been fixed yet.

### Settle before the first migration

These change the database. **Do not write the first migration until the team has approved or changed each one.** Mark the last column when that happens.

| Gap | Decision to approve | `PROPOSED` for the prototype | Approval |
|---|---|---|---|
| G3 | How to record automatic actions | Nullable `officer_id`, plus an `actor` column | PENDING |
| G4 | How to keep the first decision | `outcome` column on `alert_actions` | PENDING |
| G6 | How to store help-button alerts | `source` column. AI fields required only when the source is `ai` | PENDING |
| G7 | Sign-in fields | Password hash, one-time code secret, failed attempts, lock time and PIN hash. `last_seen_at` on sessions | Built in `0009`, except the one-time code and the PIN |
| G8 | Which settings need tables now | `authority_orders`, needed for uploads and calls. Contacts already have a table. Keep retention and proposals for later | APPROVED in part, 29 Dec: `authority_ref` stays free text. No `authority_orders` table yet |
| G9 | Blind samples and invalid output | `review_items` table with a `kind` column | PENDING |
| G10 | What survives when a call is deleted | Remove audio, transcript and quotes, and keep the call and alert rows. Real retention periods need counsel | PENDING |
| G11 | How to mark replaced live segments | `replaced_at` column on `segments`, ignored by search and detection | PENDING |
| G14 | Audit log protection | Hash `detail` too, and give the application user insert and read rights only | APPROVED, 29 Dec: `detail` hashed, app roles select and insert only, `TRUNCATE` blocked |
| G15 | Segments for private calls | Trigger that refuses them | APPROVED, 29 Dec, with the transcript design: a trigger refuses a transcript, and so any segment, for an unmonitored call |
| G16 | Row-level security | Policies by prison, and separate database users for the API and workers | APPROVED, 29 Dec: policies on `calls`, separate API and worker roles |
| G17 | Who is on duty | No table. Send high alerts to every signed-in monitor. Real use needs an answer from prison operations | PENDING |
| G21 | Reliable events | `event_outbox` table | PENDING |
| G25 | Other missing columns | As listed above | APPROVED in part, 29 Dec: `prison_id` stays text. Other columns PENDING |

G23 APPROVED, 29 Dec: one SQLAlchemy async engine with `asyncpg`.

The team also approved, on 29 December, a first migration limited to `officers`, `inmates`, `approved_contacts`, `calls` and `audit_log`. This replaces the rule above for those tables only. The other decisions stay PENDING and must be settled before their tables are added.

### Resolve before or during Module 1

| Gap | Action |
|---|---|
| G12 | Log refused access in its own transaction. Part of the shared foundation, and T11 depends on it |
| G22 | Test the new models before writing Module 1's transcription step |
| G24 | Confirm the limit with a real file, then set the split length |

### Resolve during later modules

| Gap | Module | Action |
|---|---|---|
| G1, G2 | 2 | Fix `LiveLeg`, with a test for each |
| G20 | 3 | Convert segment IDs to text |
| G5 | 4, 5 | Choose one of the two proposed behaviours |
| G13 | 4 | Send each event as one JSON value, with `assignedTo` |

### Needs an answer from someone else

| Gap | Who | Until then |
|---|---|---|
| G10 | Counsel, for retention periods | Do not claim the periods are lawful |
| G17 | Prison operations | Every signed-in monitor sees high alerts |
| G18 | Team, then the department | Follow the permissions table: auditors get reports without names |
| G19 | Prison operations | Keep the specification's rule unchanged |

## Open decisions

| Question | Who decides | Default |
|---|---|---|
| May prison audio go to a cloud service at all? | Prisons Department and counsel | Cloud for the acted demo only. No real calls |
| If not, which models run locally? | Team | An Indic Conformer model for speech and an open language model for classification, on a department GPU server |
| Which region processes the data? | Department and Google | `PENDING VERIFICATION`. The specification found Mumbai (`asia-south1`) listed for Gemini 3.5 Flash, which is now deprecated. Not checked for the new models |
| Which Gemini models do we use? | Team | `PROPOSED`: see [Technology stack](00_PROJECT_FOUNDATION/TECHNOLOGY_STACK.md#gemini-models) |
| Where is prototype audio stored? | Team | `PROPOSED`: a private Docker volume |
| May we use code and documents prepared before the event? | Organisers | `PENDING VERIFICATION` |
| When and how do we submit? | Organisers | `PENDING VERIFICATION` |
| What are the response times and severity rules? | Prison operations | [Alert management](04_MODULE_4_ALERT_INCIDENT/ALERT_MANAGEMENT.md) and [Severity levels](03_MODULE_3_AI_DETECTION/SEVERITY_LEVELS.md) |
| How long is audio kept? | Counsel | [Data privacy](08_SECURITY_PRIVACY/DATA_PRIVACY.md) |
| Which languages come after Kannada and English? | Department, from inmate data | Hindi, then Tamil, Telugu and Urdu |

## Other documents that are now out of date

The foundation review changed only the foundation folder and this file. Until these are updated, [Technology stack](00_PROJECT_FOUNDATION/TECHNOLOGY_STACK.md) takes priority.

| Document | Out of date |
|---|---|
| [Transcribing recorded files](01_MODULE_1_RECORDED_AUDIO/TRANSCRIPTION.md) | Model name, limits, and the rule against vocabulary with speaker labels |
| [Audio processing](01_MODULE_1_RECORDED_AUDIO/AUDIO_PROCESSING.md) | 25 minute split |
| [Live transcription](02_MODULE_2_LIVE_MONITORING/LIVE_TRANSCRIPTION.md) | Model name |
| [Gemini integration](03_MODULE_3_AI_DETECTION/GEMINI_INTEGRATION.md) | Model name |
| [Database schema](06_SHARED_BACKEND/DATABASE_SCHEMA.md) | Direct `asyncpg` use, and the approved schema changes |
| [Alert management](04_MODULE_4_ALERT_INCIDENT/ALERT_MANAGEMENT.md), [Officer review](04_MODULE_4_ALERT_INCIDENT/OFFICER_REVIEW.md), [Audit logs](04_MODULE_4_ALERT_INCIDENT/AUDIT_LOGS.md), [Authentication](06_SHARED_BACKEND/AUTHENTICATION.md) | Code uses `asyncpg` directly |
| [Development roadmap](10_TEAM_PROJECT_MANAGEMENT/DEVELOPMENT_ROADMAP.md) | Says there are no dates |
| [Documentation index](DOCUMENTATION_INDEX.md) | Does not list Development readiness |

## Check before the demo

- [x] Gemini models work with our key: live transcription, speech generation and detection, called on 29 December 2026 with synthetic data. `gemini-3.8-flash` did not: timeouts, then the free tier's 20-a-day limit
- [ ] The interface against the five reference screenshots, which could not be opened when the specification was written
- [ ] All Kannada text, by a native speaker
- [ ] LiveKit, Android lock-task mode, Alembic and Nginx details against current documentation
