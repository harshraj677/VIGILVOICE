# VIGILVOICE: final integration report, Modules 01 to 08

*29 December 2026, 19:45 IST, updated at 20:05. For the project team.*

**Result: Modules 01 to 08 run together on one computer, and the full synthetic workflow passes (38 of 38 checks).**
It is ready for a demonstration with invented people and acted speech. It is not ready for real calls: several
approvals, device sign-in and Android tests are missing.

| | |
|---|---|
| Integration branch | `integration/modules-01-08` at `b6fa399` |
| Base | `origin/main` at `40c823a` |
| Module 08 | `feature/module-08-security` at `5f51396`, merged into the integration branch only |
| Pushed | Module 08 with `main` merged in (`d2e64f1`), as draft [pull request 3](https://github.com/harshraj677/VIGILVOICE/pull/3). The same files as `b6fa399`. Nothing was merged to `main` |
| Committed on the integration branch only | `deploy/integration/` (three scripts) and this report |
| Where to work | `~/VIGILVOICE`, one complete copy outside iCloud. iCloud had removed files from the copy on the Desktop, which made programs hang |

## 1. GitHub

| Pull request | State on GitHub | Is its work in `main`? |
|---|---|---|
| #1, Module 04 | Merged, 29 December | Yes: head `2707ea1`, merge `d418384` |
| #2, Modules 05 to 08 | **Still open, as a draft** | Yes: head `04c59af`, merge `624af78`. The merged files are identical to the pull request |

- Pull request 2 targets `feature/module-04-alerts`, not `main`. That is probably why GitHub did not close it when its
  commits were merged into `main`. Its owner can close it.
- GitHub shows no review decision on either pull request.
- After the merges, `main` received one more commit, `40c823a`: starting on Windows, and a test that depended on `.env`.
- Every remote branch is fully contained in the integration branch.

**Local work preserved:** Module 08 was committed locally before the merge. The older trial branch
`integration/modules-04-08-live-audio` is kept. Its three merge commits are not in the integration branch.

**Conflict resolved:** one, in `backend/pyproject.toml`. Both dependencies were kept.

## 2. Modules

| Module | GitHub status | Local status | Integrated | Tested |
|---|---|---|---|---|
| 01 Recorded audio | In `main` | Same as `main`, with Module 08 changes | Yes | Yes, with real Gemini |
| 02 Live monitoring | In `main` | Same as `main`, with Module 08 changes | Yes | Yes, two Chrome pages. No phone line |
| 03 AI detection | In `main` | Same as `main` | Yes | Yes, with real Gemini |
| 04 Alerts and incidents | In `main` (#1) | Same as `main` | Yes | Yes |
| 05 Officer dashboard | In `main` (#2 still open) | Small Module 08 changes | Yes | Yes. The audit screen needs `0012` |
| 06 Shared backend | In `main` (#2 still open) | Module 08 changes | Yes | Yes |
| 07 Mobile apps | In `main` (#2 still open) | Package fixes from Module 08 | In a browser | Browser only. Not on Android |
| 08 Security and privacy | Only the baseline is in `main` | Local commit `5f51396` | Yes, locally | Yes. Approvals open |

## 3. Test results

### Workflow (`deploy/integration/smoke.py`), 19:40

Real parts: password sign-in, PostgreSQL, LiveKit, Chrome and Gemini. The speech was synthetic.

| Step | Result |
|---|---|
| Officer sign-in, four roles and the dashboard | Pass |
| Upload, transcription, authorised playback, integrity | Pass. Playback without sign-in is refused (401) |
| Monitored live call | Pass. Connected in 2.7 s, with live lines from both sides |
| AI alert, from the live call and from the upload | Pass. Shown on the dashboard and in the live feed |
| Acknowledgement, review and evidence | Pass. A decision before the review is refused |
| Incident opened and closed, alert resolved, alert history | Pass |
| Summary, report and CSV | Pass. The summary and report figures were compared with the database, and all agree |
| Audit entries | Pass: 40 kinds, 376 entries. **The audit screen cannot show them until `0012` is approved** |
| Private call | Pass. No listener allowed. No transcript, finding, alert, track or audio was stored |
| Sign-out | Pass. The session and the live feed end |

Gemini labelled the same speech differently from run to run: `threat`, `coercion` or both. A person must review each one.

**Earlier runs of this script failed because of errors in the script, which are corrected.** It looked for a menu that is
folded in a narrow window, started a second event loop, counted a missing `favicon.ico` as an error, and opened the live
feed without the session cookie that a browser sends. No application code was changed.

### Mobile apps in a browser, on the same API and database

| App | Result |
|---|---|
| Officer app | Pass: password sign-in, live updates, all 9 alerts then in the integration database |
| Calling app | Pass: registration, prisoner sign-in, a monitored call, a help request that reached the officer app |

The calling app uses `mobile/stand-in/device_api.py`, because the backend has no device sign-in. The stand-in signs in as
an officer with a password. Development sign-in (`DEV_AUTH`) stayed off.

### Regression tests, run at 17:50 to 18:00 and not repeated

| Check | Result |
|---|---|
| Backend | 708 passed, 1 failed, 17 skipped (real Gemini tests). For the failure, see below |
| Types (mypy) | No problems in 108 files |
| Dashboard | 16 tests, types, lint and build pass |
| Mobile | 50 tests, types, lint, web builds and Android bundle pass |

### The failed private-call browser test: not reproduced, cause unresolved

`test_a_private_call_between_two_browsers_leaves_nothing`

- **What failed:** both people had joined and saw "Not recorded". Then the test's own script in one browser page, which
  listens to the sound for two seconds, gave no answer within 20 seconds. The privacy checks after it were not reached.
- **Retries:** two, the agreed limit. Both passed, in 7.0 and 6.5 seconds.
- **Probable cause:** a busy computer. Shortly before, file syncing used about two processor cores and little memory was
  free. This is not proven.
- **Difference to know about:** when the test failed, two VIGILVOICE systems were running beside it on the same LiveKit
  server. They were stopped for both retries.
- **Privacy:** the workflow test checked a private call separately, and nothing was stored. No safeguard or test was relaxed.

### Checked again at 20:00

The app was restarted. The workflow passed 38 of 38 again, and both mobile apps passed. Google answered 503 to several requests in
this time, so an analysis can take some minutes. Two faults in the start scripts were corrected: the calling app stopped
working after 15 idle minutes, and each workflow test left over 100 MB of temporary files.

## 4. Database migrations

**Order:** `0001` to `0007`, `0009`, `0010`, `0011`, then `0008`. There is one head, `0008`, and no duplicate.

| Database | State |
|---|---|
| Integration (`vigilvoice_integration`, port 5434) | At `0008`. Accepted by the API |
| Original development database (port 5433) | At `0008` from the older order, without the sign-in tables. **The integrated code refuses to start with it** |
| `0012` (audit screen, closing accounts) and `0013` (monitoring orders) | **Not applied.** Forward and back passed on a throwaway database |

`alembic upgrade head` does not repair the original database, because it already says `0008`. On a copy, `downgrade 0007`
with the old files and then `upgrade head` worked and kept every row. The result differs from a new database only in the
brackets of one check rule, with the same meaning. **This was not done on the original.** Back it up and get approval first.

**The original database was not changed by the integration.** Its schema and all tables are as before, except two that the
original application writes while it runs: worker heartbeats, and 167 audit entries of page views by its development
officer, `TEST-001`. The last is from 19:19. The `.env` files are unchanged.

## 5. Checklist of earlier issues

| Issue | Status | Evidence, or what is needed |
|---|---|---|
| Authentication integration | **Resolved** | Password sign-in works in the dashboard and the officer app |
| Recorded audio: transcription and playback | **Resolved** | Workflow test |
| Live call does not start, or early sound stops transcription | **Resolved** | Connected in 2.7 s with lines from both sides |
| Recording goes on after a disconnect | **Resolved in Module 08** | Crash tests passed at 18:00. Module 02 must review `live_worker.py` |
| Live feed goes on after sign-out | **Resolved in Module 08** | Closed after 1.4 s and 5.1 s, also with another session open |
| Migration order (`0008`) | **Resolved** | Section 4 |
| Quiet call stops transcription for all calls for 10 minutes | **Open** | `backend/proposals/5_quiet_session_close.patch` is ready, not applied. Module 02 must approve |
| Device and prisoner sign-in | **Blocked** | No agreed design. A stand-in is used |
| Audit screen | **Blocked** | Approval of `0012` |
| Monitoring orders that can be revoked | **Blocked** | Approval of `0013`. With an empty register no call is monitored |
| Dashboard statistics | **Resolved** | The figures agree with the database. Every page opens for each of the four roles, or is refused as it should be |
| Analysis is given up when Google is busy | **Open** | After 3 tries in about 2 minutes the call shows "Analysing" for ever, and nobody can start it again. One test call (`1738e4a2`) is in this state. `start.py` now allows 8 tries, and an analysis then succeeded on its 4th. Module 03 should choose the default and add a retry |
| Disk space on the demonstration computer | **Watch** | About 94% full. At 95% the service refuses new recordings |
| Mobile and API compatibility | **Browser only** | Android build and device tests wait, as decided |
| Each status request writes an audit entry | **Open** | Team decision (`live_api.py`) |
| A side muted for 15 seconds ends a monitored call | **Open** | Module 02 must confirm that this is intended |
| Last words can be lost if Google's connection drops at the end | **Open, known** | Stored as a gap. See `PROJECT_STATUS.md` |

**Also noticed:** a live feed opened without a session cookie stays open while the officer has any other session. It still
needs a one-use ticket from a signed-in officer, and browsers always send the cookie. Module 08's owner should decide
whether to refuse it.

## 6. Approvals needed

| Decision | Who |
|---|---|
| Review and merge of Module 08, `live_worker.py` in particular | Shared backend, Module 02 |
| Patch 5, quiet sessions | Module 02 |
| Migrations `0012` and `0013` | Shared backend. Also Module 02 for `0013` |
| Upgrade of existing development databases | Their owners |
| Rule for classifying contacts, notice wording, retention periods | Department and counsel |
| Encryption of recordings: switching it on, and where the key is kept | Module 01, shared backend |

## 7. Start and stop

Needs Docker, and the dependencies and builds that are already in `~/VIGILVOICE`.

```sh
docker start vigilvoice-int-pg vigilvoice-livekit
cd ~/VIGILVOICE/backend

.venv/bin/python ../deploy/integration/start.py     # terminal 1: API, three workers, dashboard
.venv/bin/python ../deploy/integration/mobile.py    # terminal 2: both mobile apps
.venv/bin/python ../deploy/integration/smoke.py     # optional: the workflow test, about 45 seconds
```

Ctrl+C in each terminal stops what it started. The smoke test uses the real Gemini key, and adds calls and alerts to
the integration database.

| Application | Address | Sign-in |
|---|---|---|
| Officer dashboard | http://localhost:3010 | `INT-MON`, `INT-SUP`, `INT-AUD` or `INT-ADM` |
| Call page | http://127.0.0.1:8010/call | `INT-MON` or `INT-SUP` |
| Officer app | http://localhost:3200 | `INT-MON` or `INT-SUP` |
| Calling app | http://localhost:8100 | Device code, number and PIN, printed by `mobile.py` at each start |
| Other side of a call | Printed by `mobile.py` | The key is in the address |
| API | http://127.0.0.1:8010/v1/ready | |

The passwords are in `backend/var/integration/sign-in.txt`, which Git ignores. All addresses work on this computer only.

## 8. What stands in the way of real use

1. Device and prisoner sign-in, and a second factor for officers.
2. The approvals in section 6.
3. Android build and tests, a phone line, and a server with certificates and a reachable LiveKit.
4. Tests with human speakers. Everything here used synthetic speech on one computer.
5. On the original project, `backend/.env` and `backend/var/backups/before-0008.dump` can be read by every account on the
   computer. Their owner should run `chmod 600` on both.
