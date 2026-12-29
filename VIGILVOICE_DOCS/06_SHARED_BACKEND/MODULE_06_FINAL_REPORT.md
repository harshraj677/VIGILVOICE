# Module 06 final report

*29 December 2026. Branch `feature/module-05-dashboard`, committed there and in review: nothing is merged.*

## 1. Verdict: integration blocked

The shared backend works on this branch, and its missing parts that needed nobody else are built and
tested. The module is **not fully complete**. Password sign-in, recorded transcription, playback, the
audit log viewer and closing accounts need the team to approve one merge and one migration order.

That merge is prepared, and it passes its tests in an isolated copy, called the **merged copy**
below. The [proposal](../../backend/proposals/README.md) rebuilds it with one command.

Tests used synthetic speech and invented people. They say nothing about accuracy on real calls,
compliance or readiness for production.

| Component | Implemented | Tested | Remaining work |
|---|---|---|---|
| API structure, validation, errors | Yes | Yes | None |
| Database sessions, prison isolation, timeouts | Yes | Yes | None |
| Migration order | Proposed | Yes, all starting points | **Team approval** |
| Password sign-in, sessions, lockout | On `feature/recorded-audio` | Yes, merged copy | **Merge.** No one-time code |
| Roles | Yes | Yes | Creating accounts and changing roles |
| Workers and heartbeats | Yes | Yes | Upload worker transcribes only after the merge |
| Live updates | Yes | Yes | Approve patch 4 |
| Live transcription | Yes, two faults | Fixes tested in merged copy | **Module 02: approve patches 3 and 5** |
| Audio storage | Yes | Yes | Encryption, retention and deletion |
| Audio playback | On `feature/recorded-audio` | Yes, merged copy | **Merge** |
| Audit log | Yes | Yes | None |
| Audit log viewer, closing accounts | Yes, needs `0011` | Yes, merged copy | **Approve `0011`** |
| Configuration check and startup | Yes | Yes, macOS | Try on Windows |
| System health | Yes | Yes | Works when API and workers share a machine |
| Device API for the calling app | No | No | Decisions on device sign-in |

> **Later on 29 December:** `feature/recorded-audio` was updated (`22e560c`) and now leaves `0008` to
> alerts. The proposal was changed to match and tested again: 544 passed, 1 skipped as intended,
> without the Module 02 fixes. The merged copy results and browser flows in section 10 are from before
> that change.

> **Later still:** `main`, with password sign-in, recorded audio and live audio, is merged into this branch. The order is
> `0007`, `0009`, `0010`, `0011`, `0008`, and the dashboard's migration is `0012`; read `0011` below as `0012`. Patch 3 and the
> merge proposal are no longer needed. The rest of this report describes the branch before that; what still needs
> approval is in [the proposals](../../backend/proposals/README.md).

### Audit of each part, on this branch

| Class | Parts |
|---|---|
| Implemented and tested | API structure, errors, database sessions, prison isolation, roles, live events, job queue in a folder, workers, heartbeats, storage checks, audit log, configuration check, health |
| Implemented but unverified | Redis queue on a real server, Nginx, several API processes, startup on Windows |
| Partially implemented | Live transcription (two faults, section 11), administration, recording storage (no encryption or retention) |
| Missing | One-time code, device sign-in and `/v1/device/*`, creating accounts and changing roles, prisoner and contact registration |
| Blocked by another module | Password sign-in, playback, recorded transcription, the migration order, audit log viewer |

## 2. Reused

The FastAPI application, database roles, row-level security, audit chain, job queue, LiveKit rooms,
event feed, three workers and dashboard. No route, table or worker was replaced, and no dependency
was added.

## 3. New on this branch

| Addition | Effect |
|---|---|
| One set of error handlers | A lost database gives `503` on every route. An unexpected error gives `500` without details. Invalid input is no longer sent back in the answer |
| Refusals audited everywhere | Before, only alerts, incidents and the dashboard did this. Now a refused role, or a request for another prison's record, is logged for recordings, live calls and detections too |
| Database limits | 5 seconds to connect, 30 for a statement from the API, 10 to wait for a free connection |
| Schema check at start | The API and workers refuse a database that does not fit the code. This also catches the ambiguous `0008` |
| Worker heartbeats | `python -m vigilvoice.worker live`, `detection` or `upload` runs the existing worker, reports that it is alive and lets it stop cleanly |
| Honest worker health | `running` now needs a heartbeat. Recent work alone gives `unknown` |
| `python -m vigilvoice.check` | Names wrong settings without showing values, and a database that needs a migration |
| `python -m vigilvoice.dev` | Starts everything with one command and stops it with Ctrl+C |
| `GET /v1/ready` | For the startup command or a proxy. Needs no sign-in and tells nothing else |
| No caching | Every `/v1` answer |

## 4. Files

**Created:** `backend/vigilvoice/` `heartbeat.py`, `worker.py`, `check.py`, `dev.py`;
`backend/tests/test_shared.py`; `backend/proposals/`; this report; and
[the app handoff](../07_MOBILE_APPLICATION/BACKEND_HANDOFF.md).

**Changed:** `api.py`, `auth.py`, `db.py`, `errors.py`, `serve.py`, all shared backend; and
`dashboard_api.py` from Module 05, for the health states. No file of Modules 01 to 04 was changed.

**Database:** no migration was applied. The development database is still at `0008` (alerts).

## 5. API contracts

[API_CONTRACTS.md](../../API_CONTRACTS.md) describes every route. Existing paths, fields and codes are
unchanged, with two differences: `422` lists no longer contain `input` and `ctx`, and `GET /v1/ready`
is new.

## 6. Migrations

| Database | What happens |
|---|---|
| Empty, `0007`, or Module 04's `0008` | `alembic upgrade head` reaches the final schema |
| Recorded audio's, with sign-in but no alerts | One adoption step, then the same command |

Every path gave the same tables, constraints, policies and grants, and kept every row and the audit
chain. Details are in the
[proposal](../../backend/proposals/README.md).

## 7. Sign-in and roles

- **This branch:** development sign-in only. It trusts the staff number, works only on the same
  machine, and the backend refuses to start with it in production mode.
- **Merged copy:** password hashes (scrypt), an HttpOnly cookie, sign-out, 15-minute idle limit,
  12-hour limit, lockout after five failures, and the same answer for every failure.
- **Roles:** each listed route refuses a request without an officer, an unknown officer and a closed
  account. Administrators are refused on every route that shows calls or alerts.
- **Prisons:** 150 transactions at once across two prisons, some rolled back, never saw another
  prison's rows.

## 8. Workers

| Check | Result |
|---|---|
| Stopped and started again | Health shows `offline`, then `running` |
| Killed, or hanging | The heartbeat ends, and health shows `offline` |
| Told to stop | It finishes what it is saving first |
| Retries, repeated jobs, abandoned jobs | Covered by the existing tests of Modules 01 to 03, which pass |

A worker started the old way still works, but health shows `unknown`.

## 9. Storage and audit

- Uploads are checked by content, stored under the call's ID, hashed, and made read-only.
- **Recordings are not encrypted on disk, and nothing deletes them after a set time.** The team must
  decide on keys, retention and who approves deletion. Do not store real recordings before that.
- 40 writers at once left an unbroken audit chain. The API's role cannot change, delete or read the
  content of entries.

## 10. Test results

| Check | This branch | Merged copy |
|---|---|---|
| Backend tests | 482 passed, 0 failed | 542 passed, 1 skipped as intended |
| Strict type check | No issues, 73 files | No issues, 87 files |
| Dashboard types, lint, build | Passed | Same code |
| Dashboard unit tests | 16 passed | Same code |

The tests that call Google directly were not run. The browser flows below used real Gemini.

**One failure during testing:** `test_sessions_are_replaced_before_googles_limit` failed once in the
merged copy while six groups ran together. It passed three times alone and in two later full runs of its file. It
depends on timing.

| Browser flow, merged copy | Result |
|---|---|
| English, Hindi and Kannada recordings: transcript, alerts, playback | Passed |
| Live call, with speech before capture was confirmed: captions, alert, review, incident, decision | Passed after patches 3 and 5 |
| Reports, exports, audit log, closing an account | Passed |
| API stopped and started | Live updates returned, and the missed critical alert was shown |
| Database unavailable and back | `503`, a clear page, then recovery without a restart |
| Workers stopped and started | Correct states |

## 11. Module 05 blockers

| # | Blocker | Cause | State and evidence | Approval needed |
|---|---|---|---|---|
| 1 | Password sign-in | Only on `feature/recorded-audio` | Merged and tested in the copy | Recorded audio, shared backend |
| 2 | Recorded audio compatibility | Conflicts in three code files and five root documents | Code conflicts settled in patch 1. The documents need a person | Same |
| 3 | Playback | Same as 1 | Tested in the copy | Same |
| 4 | Two migrations numbered `0008` | Written on two branches at once | Recorded audio moved to `0009` and `0010`. One line joins the chains, all paths tested | Recorded audio, shared backend |
| 5 | Audit log viewer | The API's role may not read entries | `0011` adds one read-only function for the officer's own prison | Shared backend |
| 6 | Administration | No agreed rule for who approves new accounts, roles or contacts | Closing accounts is ready in `0011`. The rest is not built | Team, prison operations |
| 7 | Speech before capture is confirmed ends transcription for that call | The worker treats "not yet" as "never" | Patch 3, with a test and a real call | Module 02 |

### Two more faults found

| Fault | Effect | Fix |
|---|---|---|
| Google closes a quiet session with code 1008, and the worker reads this as a rejected key | **Transcription stops for every call for 10 minutes.** Seen in a real test | Patch 5, Module 02 |
| Live updates do not notice a sign-out | They could continue for up to 15 minutes in another tab or program | Patch 4, Module 02 |

**Until patches 3 and 5 are approved:** wait for "Both sides are being captured" before speaking, and
end a demonstration call soon after the speech ends. If transcription stops, restart the live worker.

## 12. Security limits

- No one-time code, and no limit on sign-in attempts by address.
- No encryption, retention or deletion of recordings.
- Heartbeat files work only when the API and workers share a disk.
- Redis, Nginx, several API processes and Windows were not tested here.
- An administrator could close an account but cannot create one. Accounts come from the command line.

## 13. Approvals needed

1. The migration order and the merge: owners of recorded audio, Module 04 and the shared backend.
2. Migration `0011`: owner of the shared backend.
3. Patches 3, 4 and 5: owner of Module 02.

[Team assignment](../10_TEAM_PROJECT_MANAGEMENT/TEAM_ASSIGNMENT.md) names no owners yet. Fill it in first.

## 14. Start it locally

First setup is in [TEAM_SETUP.md](../../TEAM_SETUP.md). After that:

```sh
cd dashboard && npm ci && npm run build      # once, and after dashboard changes
cd ../backend
.venv/bin/python -m vigilvoice.check         # what is missing, if anything
.venv/bin/python -m vigilvoice.dev           # Ctrl+C stops it
```

Open `http://localhost:3000`. On Windows use `.\.venv\Scripts\python`.

## 15. Task list

- [x] Consistent errors, validation and refusals
- [x] Prison isolation under many requests at once
- [x] Database loss, timeouts and recovery
- [x] Heartbeats, clean stop and honest health
- [x] Configuration check and one-command startup
- [x] Audit chain under many writers
- [x] Handoff for the calling app
- [ ] One migration order (tested, needs approval)
- [ ] Password sign-in on the shared branch (tested in the copy, needs the merge)
- [ ] Audit log viewer and closing accounts (tested in the copy, needs approval)
- [ ] Live transcription faults (fixes tested in the copy, need Module 02)
- [ ] Accounts, roles, prisoners and contacts (needs decisions)
- [ ] One-time code
- [ ] Encryption, retention and deletion of recordings
- [ ] Device sign-in and `/v1/device/*`
