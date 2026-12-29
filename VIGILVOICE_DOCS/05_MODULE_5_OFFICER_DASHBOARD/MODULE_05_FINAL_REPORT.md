# Module 05 final report

*29 December 2026. Branch `feature/module-05-dashboard`, committed there and in review: nothing is merged.*

## Status: integration blocked

The dashboard and its own backend routes are built and tested. Module 05 is **not fully complete**, because three required parts depend on work outside it:

1. **Password sign-in, transcription of recordings and audio playback** are on the unmerged branch `feature/recorded-audio`. On this branch, sign-in is the development mode, recordings stay queued, and the player says that playback is not available.
2. **The full audit log and closing accounts** need a database change that is written but not approved or applied.
3. **Creating accounts, changing roles, and registering prisoners and contacts** have no backend and no approved design.

Parts 1 and 2 were tested in a throwaway copy that combines both branches and the database change. This report calls it the **combined copy**. It was never pushed and does not change this branch.

All tests used synthetic speech and invented people. Nothing here shows compliance or readiness for production.

> **Updated by Module 06, the same day.** Workers now send heartbeats (dependency 6 is solved), the
> merge and migration order are prepared and tested, and dependency 5 has a tested fix. All of these
> but the heartbeats wait for approval. See [the Module 06 report](../06_SHARED_BACKEND/MODULE_06_FINAL_REPORT.md).

> **Later:** `main` is now merged into this branch, so password sign-in, transcription of recordings and playback work
> here. Where this report says "blocked by recorded audio", that is solved. The audit log viewer and closing accounts
> still wait for migration `0012`: see [the proposals](../../backend/proposals/README.md).

## State of each feature

"This branch" is what runs from the repository today.

| Feature | This branch | Combined copy |
|---|---|---|
| Command centre with totals from the database | Implemented, tested | Tested |
| Live monitoring, captions, listening, capture warnings | Implemented, tested | Reconnection tested |
| Alerts, evidence, remarks, decisions, incidents (Module 04) | Implemented, tested | Alerts and decisions tested |
| Reports by day, week or month, CSV, print or PDF, audited | Implemented, tested | Tested |
| Pages and requests limited by role | Implemented, tested | Tested |
| List of calls, filters, search across transcripts | Implemented, tested by backend tests | Tested in the browser |
| System health | Implemented, tested | Tested, with services stopped |
| Settings, authority references, officers and people (read only) | Implemented, tested | Tested |
| Uploading a recording: checks, progress, status | Partly: it uploads, then waits | Tested to a finished transcript and alerts |
| "Transcribe again" after a failure | Blocked by recorded audio | Tested |
| Audio player | Blocked by recorded audio | Tested |
| Password sign-in, sign-out, idle sign-out | Blocked by recorded audio | Tested |
| Full audit log | Blocked by the database change | Tested |
| Closing and opening an account | Blocked by the database change | Tested |
| Creating accounts, changing roles | Not implemented | Not implemented |
| Registering prisoners and contacts | Not implemented | Not implemented |
| Editing detection categories, retention or authority orders | Not implemented | Not implemented |
| One-time code at sign-in, waveform, report filter by category, blind sample result | Not implemented | Not implemented |

## New in this work

- Backend routes under `/v1/dashboard`. Totals and reports are now counted by the database, not in the browser.
- Call list, search across transcripts, and transcript filters.
- Report periods, two CSV exports and a print layout.
- Audit log page, officer activity, system health and the administration lists.
- Choosing a prisoner and contact from a list when starting a call.
- Automatic sign-out after 15 minutes without use.

**Changed for users:** monitors no longer see Reports, because [Access control](../08_SECURITY_PRIVACY/ACCESS_CONTROL.md) allows reports only for supervisors and auditors.

**Reused without change:** the Module 01 to 04 routes, live events, evidence viewer, incident workflow, row-level security, the audit chain, and the dashboard's existing design and navigation.

### Problems found and fixed during final testing

| Problem | Fix |
|---|---|
| Idle sign-out could lock the screen but leave the session open on the server | The dashboard waits for the server's answer, up to 3 seconds |
| "Transcribe again" appeared only after a page refresh | The recording page now checks its status by itself |
| System health showed "unknown" when a stopped detection worker had work waiting | It also counts finished transcripts nobody has analysed, and shows "degraded" after 2 minutes |
| Printed charts overflowed their boxes | Print styles |

## Endpoints

All of these are new. Each one checks the role and returns only the officer's own prison.

| Path under `/v1/dashboard` | Purpose | Roles |
|---|---|---|
| `GET /me` | The signed-in officer | All |
| `GET /summary` | Command centre totals | All |
| `GET /health` | State of each service | All |
| `GET /calls`, `/calls/{id}` | Call list with filters, one call | Monitor, supervisor |
| `GET /search` | Search transcripts | Monitor, supervisor |
| `GET /people` | Prisoners and contacts, phone numbers shortened | Monitor, supervisor, admin |
| `GET /reports`, `POST /reports/export` | Counts, and audited CSV or print | Supervisor; auditor without names |
| `GET /activity` | Officer decisions | Supervisor; auditor without remark text |
| `GET /settings` | Settings, never secrets | Supervisor, admin |
| `GET /officers` | Accounts | Admin |
| `POST /officers/{id}/active` | Close or open an account | Admin. Needs the database change |
| `GET /audit` | Audit log with filters and pages | Auditor. Needs the database change |

The dashboard also uses the existing routes for recordings, transcripts, live sessions, detection, alerts, incidents and event tickets. It uses `/v1/auth/*`, recording audio and reprocessing when the backend has them.

## Files

| Files | Change |
|---|---|
| `backend/vigilvoice/dashboard_api.py` | Created |
| `backend/tests/test_dashboard.py` | Created, 30 tests |
| `backend/proposals/dashboard_access.py` | Created. The proposed database change; Alembic does not run it |
| `backend/vigilvoice/api.py` | Two lines added, to include the new routes. The only existing backend file changed |
| `dashboard/` | The whole dashboard. |
| Documents in this folder, `PROJECT_STATUS.md`, `REST_API_CONTRACTS.md`, `DOCUMENTATION_INDEX.md` | Updated |

**Database changes:** none applied. The proposed one adds a read-only function that returns the audit entries of one prison, and lets the API change only `officers.active`, only within the officer's own prison. It changes no existing row.

## Test results

| Check | Result |
|---|---|
| Backend tests, this branch | 460 passed, 0 failed |
| Backend tests, combined copy (dashboard, sign-in, recordings) | 61 passed, 1 skipped as intended |
| Backend strict type check | No issues in 59 files |
| Dashboard type check, lint, build | Passed |
| Dashboard unit tests | 16 passed |
| `npm audit`, production packages | 0 vulnerabilities |
| Search for secrets in the new files and the built pages | None found |

`test_gemini_real.py` and `test_detection_real.py` were not run. The browser tests below used the real Gemini service.

### Browser flows

| Flow | Where | Result |
|---|---|---|
| Recorded audio in English, Hindi and Kannada: upload, transcript, alert, still there after refresh | Combined copy | Passed. The first Hindi analysis met a Gemini error 503 and succeeded on the automatic retry |
| Play, seek, speed, volume, mute, play from a line | Combined copy | Passed |
| Live call: start, captions, listening, high alert, evidence, remark, incident, decision, end | This branch | Passed |
| Reports, CSV, print call, monthly counts, period without data | Combined copy | Passed |
| Backend stopped, then started | Combined copy | Clear message, reconnection, and the critical alert raised meanwhile was shown |
| Live capture worker stopped | Combined copy | Warning shown |
| Upload worker stopped, then started | Combined copy | Recording stayed queued, then finished |
| Detection worker stopped, then started | Combined copy | Shown as degraded after 2 minutes, then the alert arrived. With heartbeats it now shows as offline |
| Gemini unreachable, then reachable | Combined copy | Marked failed with a warning that the call was not screened. "Transcribe again" then worked |
| Every page at 390 and 820 pixels wide. All other flows ran at 1440 | Combined copy | Nothing overflowed |

### Security checks

| Check | Result |
|---|---|
| No session, or a forged cookie | 401 |
| Wrong password | Refused, no cookie set |
| Protected page while signed out | Goes to sign-in |
| Request from another site with a real cookie | 403 |
| Forged ticket for live updates | Connection closed |
| Officer from another prison opens a call or its audio | 404, and lists are empty |
| Monitor asks for reports; auditor asks for alerts or transcripts | 403 |
| Session after idle sign-out | 401 |
| Officer whose account was closed | Signed out at the next request |
| Text file uploaded as audio | 415 |
| Spreadsheet formula in a remark | Made harmless in the CSV |
| Auditor's export | Contains no names or remarks |

### Not tested

- The alert sound, by ear.
- Kannada and Hindi text read by a native speaker.
- A full review using only the keyboard, and a screen reader.
- A comparison with the five reference screenshots.
- Physical phones and tablets, and browsers other than Chromium.
- Long recordings, many simultaneous officers, and deployment behind Nginx.
- How exact the line times are. Times marked ≈ are estimates.

## Dependencies on other modules

[Team assignment](../10_TEAM_PROJECT_MANAGEMENT/TEAM_ASSIGNMENT.md) names no owners yet, so this table gives the work area. None of these changes was made.

| # | Problem and cause | Area | Change needed | Blocks Module 05? |
|---|---|---|---|---|
| 1 | Alerts (`0008`) and sign-in (`0009`, on `feature/recorded-audio`) both follow `0007` | Shared backend, Modules 01 and 04 | Agree one order, below | Yes, it blocks 2 |
| 2 | Password sign-in, playback, recorded transcription and reprocessing exist only on `feature/recorded-audio` (`454298c`) | Module 01, shared backend | Merge after 1. Conflicts: `api.py`, `auth.py`, `tests/conftest.py` and five root documents | Yes |
| 3 | The API's database role cannot read audit entries or change officers, by design | Shared backend | Approve `backend/proposals/dashboard_access.py` | Yes, for two screens |
| 4 | No routes or agreed rules to create accounts, change roles, or register prisoners and contacts | Shared backend | Decide who approves such changes, then add routes | Yes, for full administration. Accounts can be made with the backend's command line |
| 5 | If someone speaks before live capture is confirmed, transcription stays off for that whole call | Module 02 | Let the worker try again once capture is confirmed | No. Wait for "Both sides are being captured" before speaking |
| 6 | Solved: the upload and detection workers sent no heartbeat | Shared backend | None. Start them with `python -m vigilvoice.worker` | No |

### Safe way to resolve 1 to 3

1. Back up every development database.
2. On a new local branch, merge `feature/recorded-audio` and order the migrations: `0008` alerts, `0009` sign-in, `0010` reprocessing, `0011` dashboard access.
3. Upgrade existing databases as in [the proposal](../../backend/proposals/README.md). One that ran only recorded audio needs an extra step.
4. Run all tests, then ask for review.

The combined copy used this order on an empty database, and it worked. Step 3 has not been tried.

## Run it

Docker must be running PostgreSQL and LiveKit, as `TEAM_SETUP.md` describes. Use one terminal for each command.

```sh
cd backend
DASHBOARD_ORIGIN=http://localhost:3000 .venv/bin/python -m vigilvoice.serve
.venv/bin/python -m vigilvoice.worker live
.venv/bin/python -m vigilvoice.worker detection
```

```sh
cd dashboard
npm ci && npm run build && npm start
```

Open `http://localhost:3000`. Run the checks with:

```sh
cd backend && .venv/bin/python -m pytest -q && .venv/bin/python -m mypy --strict vigilvoice tests
cd dashboard && npm run typecheck && npm run lint && npm test && npm run build
```

## Demonstration

**On this branch,** using only synthetic speech:

1. Sign in as a monitor. Point out the development sign-in warning.
2. Open Live monitoring, choose a prisoner and contact, enter an authority reference and start the call.
3. Wait for "Both sides are being captured" before anyone speaks.
4. Play a synthetic threat. Show the captions and the alert banner.
5. Open the alert, take it, start the review and open the evidence. Show that no decision is possible before this.
6. Add a remark, create an incident, record the decision and end the call.
7. Sign in as a supervisor. Show the totals, a report, a CSV export and System health.

**After recorded audio is merged,** add: password sign-in, uploading a recording, playing the flagged line, and the auditor's view of the audit log (the last also needs the database change).

Say during the demonstration that AI findings are preliminary and that an officer makes every decision.
