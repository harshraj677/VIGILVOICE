# Security baseline

*29 December 2026. What existed before Module 08 started. Nothing here was changed by this check.*

> **Update, 29 December 2026.** Module 08 has since been worked on, in a local worktree that is not merged. For the
> state now, see the [final report](MODULE_08_FINAL_REPORT.md).

**Built**: in the code and tested. **Partial**: some of it. **Missing**: no code. **Other branch**: on
`feature/live-audio` (`2ff507e`), not merged. This is a check of the prototype by its own developers. It is
not an independent audit, and does not show legal compliance or readiness for real calls.

## Fix first

| Finding | Evidence | Risk |
|---|---|---|
| **The API lists all its routes to anyone, in production mode too.** `/docs` is off there, but `/openapi.json` is not | An app built with `APP_ENV=production`: `/docs` 404, `/openapi.json` 200 with 55 paths and no sign-in | Low. It shows structure, not data, but the task "`/docs` turned off" is not done |
| **Real sign-in is not in this branch.** Development sign-in trusts a header | `auth.py`. It works only on this machine and in development | High if exposed. Closed by merging the other branch |
| **Recordings are not encrypted by the application** | No encryption code in `backend/vigilvoice`. FileVault is on for this laptop | High for real data |
| **Nothing is ever deleted by age** | No retention code or settings (G8, G10) | High for real data |
| **No HTTPS** | API, dashboard and LiveKit listen on `127.0.0.1` only | High as soon as another device connects |

## Controls

### Access

| Control | State | Evidence or gap |
|---|---|---|
| Role checked on every request | Built | Role checks in `auth.py` and `dashboard_api.py`, tested |
| Own prison only | Built | 51 row-level policies on 20 tables; the API and worker roles do not own them and cannot bypass them |
| Tables without row-level security | Partial | `officers`, `audit_log`, `ws_tickets`, `live_workers`. The API can read officers of every prison |
| Another prison's record gives 404, and is logged | Built | `audit_refusal()` in `api.py`, and in the alert and dashboard routes. T11 itself has not been signed off |
| Password sign-in, lockout, sessions of 15 minutes idle and 12 hours in all | Other branch | Only a hash of the session token is stored |
| Second factor | Missing | Specification asks for a one-time code |
| Limit on sign-in by network address | Missing | Anyone who knows a staff number can lock that account for 15 minutes |
| Live updates stop at sign-out | Missing | See [open issues](../02_MODULE_2_LIVE_MONITORING/OPEN_ISSUES.md), number 2 |
| Closing an account | Partial | Built in the dashboard, off until its migration is approved. An administrator cannot close their own account, so one always remains |
| New accounts and role changes are logged and reviewed | Missing | No screen or route creates accounts or changes roles |
| Supervisor proposes, administrator approves | Missing | No retention or authority settings (G8) |
| Device and prisoner sign-in | Missing | G7 |

### Data

| Control | State | Evidence or gap |
|---|---|---|
| Private calls: no recording, transcript or analysis | Built | Refused by the database as well as the code. T10 has not been run on a device |
| Checking advocates' numbers, and destroying a mistaken recording | Missing | A lawyer listed as an ordinary contact **would be recorded** |
| What goes to Gemini | Built | Audio, or transcript lines. No name, number or phone number, except those spoken aloud |
| Gemini paid service and region | Decision | On the free tier Google may use what it receives. Synthetic audio only until then |
| Recording cannot be changed; its hash can be checked | Partial | Uploads are read-only files with a hash. Live recordings: other branch |
| Files readable by one user only | Partial | Recordings are. `backend/.env` and `backend/var/backups/before-0008.dump` can be read by any account on the machine |
| Backups: encryption and deletion | Missing | Copies are made by hand |
| Finding and removing leftover audio files | Other branch | `cleanup.py` |

### Audit log

| Control | State | Evidence or gap |
|---|---|---|
| Append only, with a hash chain that includes the details | Built | Triggers, grants and tests |
| Check against an earlier copy | Partial | `verify_audit` exists. It is not scheduled, and its copy is on the same disk |
| Protection from the database owner | Missing | The owner can remove the triggers and rebuild the chain. Only a copy elsewhere would show it |
| Reading it on screen | Partial | Built for auditors, off until its migration is approved |

### Uploads, web and network

| Control | State | Evidence or gap |
|---|---|---|
| File type and size (500 MB) | Built | Type is read from the content |
| Conversion | Partial | `ffmpeg` has a time limit and may open only local files. It runs as the same user, not in a container |
| Malware scan | Missing | |
| Other sites cannot use the API | Partial | No cross-origin access; live updates check the origin. Cookie rules: other branch |
| Content Security Policy on the dashboard | Missing | It sends `nosniff`, `X-Frame-Options` and a referrer policy. The call page on the other branch has one |
| Limit on requests | Partial | Daily limits on Gemini use. None on ordinary requests |
| Prompt injection | Partial | The transcript is sent as data and every quote is checked against it. No test with a real model that tries to **hide** a threat |

### Secrets and dependencies

| Control | State | Evidence or gap |
|---|---|---|
| Keys kept out of the repository | Built | `.env` files are ignored. No Google key or private key in any commit |
| Separate Gemini key with a spending limit | Unknown | Only the owner of the Google account can check |
| Known faults in dependencies | Partial | Dashboard: 0. Mobile: 7 in build-time or indirect packages (2 high). Python: **not checked** |

## Documents that disagree

| Question | One says | The other says |
|---|---|---|
| Who reads the audit log? | [Access control](ACCESS_CONTROL.md): auditors only | The dashboard also shows supervisors what officers did to alerts and incidents |
| How is audio played? | [Security](SECURITY.md): a link that works for 5 minutes | Other branch: a request with the officer's session, logged every time. This is stricter |
| Where is there row-level security? | `backend/docs/SECURITY_REVIEW.md`: on `calls` only | The database: on 20 tables |
