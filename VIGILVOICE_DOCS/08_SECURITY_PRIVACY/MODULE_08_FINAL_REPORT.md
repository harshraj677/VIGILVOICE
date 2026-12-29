# Module 08 final report: security and privacy

*29 December 2026. For the project team. All work is in a local worktree, branch `feature/module-08-security`, made from
`04c59af` (the head of pull request 2). Nothing is committed, pushed or merged.*

**Verdict: not fully complete.** Everything that could be built without an approval is built and tested. The
module is complete only after the approvals, merges and Android tests in sections 12 and 13.

These are tests of a prototype by its developers, with synthetic data. They do not show that the system is
approved, legally compliant or safe for real calls.

## Needs attention first

1. **A crashed calling app left the other person recorded for 43 seconds.** This was thought to be fixed. It is now
   fixed here: 3 seconds. It changes `live_worker.py`, so Module 02 must review it.
2. **Production refuses every monitored call until the department approves a rule for classifying contacts.** That is
   on purpose. Private calls work without it.
3. **Two files on the development computer can be read by every account on it:** `backend/.env` and
   `backend/var/backups/before-0008.dump`. They were not changed. Their owner should run `chmod 600` on both.

## Status of each requirement

| Requirement | Status |
|---|---|
| Password sign-in, sessions, lockout, sign-out | IMPLEMENTED AND TESTED |
| Limit on sign-in by network address | IMPLEMENTED AND TESTED |
| Development sign-in impossible in production | IMPLEMENTED AND TESTED |
| Second factor | NOT IMPLEMENTED |
| Device and prisoner sign-in | INTEGRATION BLOCKED: no agreed design in the backend (G7) |
| Roles, for every route | IMPLEMENTED AND TESTED |
| Prison isolation, in the API and in the database | IMPLEMENTED AND TESTED |
| Private calls leave no content | IMPLEMENTED AND TESTED. Not on an Android phone |
| Doubtful contacts are treated as private | IMPLEMENTED AND TESTED. The rule itself: APPROVAL REQUIRED |
| Orders that can be checked and revoked | APPROVAL REQUIRED: migration `0013`, tested on throwaway databases |
| Live feed ends with its session | IMPLEMENTED AND TESTED |
| Call ends, and recording stops, after a crash | IMPLEMENTED AND TESTED |
| Encryption of recordings | IMPLEMENTED AND TESTED, off by default. Key storage: APPROVAL REQUIRED |
| Converting recordings that exist already | APPROVAL REQUIRED, not built |
| HTTPS and WSS | IMPLEMENTED BUT NOT INTEGRATED: tested on one computer, no server or certificate |
| `/docs`, `/redoc`, `/openapi.json` closed in production | IMPLEMENTED AND TESTED |
| Size limits, safe errors, file names, paths | IMPLEMENTED AND TESTED |
| Script policy for the dashboard | IMPLEMENTED AND TESTED |
| Mobile packages with known faults | IMPLEMENTED AND TESTED: 29 to 0. Not on an Android phone |
| Append-only audit log | IMPLEMENTED AND TESTED |
| Audit log viewer | APPROVAL REQUIRED: migration `0012` |
| Retention report, and approved deletion of audio | IMPLEMENTED BUT NOT INTEGRATED. Periods: APPROVAL REQUIRED |
| Deletion of transcripts, findings and quotes | NOT IMPLEMENTED: the database refuses it, and what must survive is undecided |
| Secret scan | IMPLEMENTED AND TESTED |
| AI findings need a person | IMPLEMENTED AND TESTED with a fake model |
| Malware scan, isolated conversion | NOT IMPLEMENTED |

## 1. Controls that were already there

Passwords hashed with scrypt; sessions in an HttpOnly, SameSite cookie, stored only as a hash; lockout after five
failures; roles checked on the server; row-level security by prison; one-use WebSocket tickets; short LiveKit
tokens; a hash-chained audit log; private calls that the worker never joins; notice and agreement before the
microphone opens. These were tested again and kept.

## 2. What is new

- **Sign-in:** 20 failures from one address in 15 minutes stop further attempts from it. Before, one person
  could lock every account.
- **Request size:** 64 KB, except uploads. Before, anyone could make the API hold an unlimited request in memory
  without signing in.
- **Live feed:** ends about 5 seconds after its session. Before, up to 15 minutes.
- **Private calls:** see [what decides that a call is private](DATA_PRIVACY.md#what-decides-that-a-call-is-private).
  It is checked again during the call.
- **Crash of an app:** the worker counts packets that really arrive, and does not keep what one person says to
  nobody.
- **Encryption:** see [how recordings are encrypted](SECURITY.md#how-recordings-are-encrypted).
- **HTTPS:** see [the deployment](../../deploy/secure/README.md).
- **Dashboard:** each page names the scripts that may run. Administration shows the state of the security
  controls and when the sign-in ends. It says "Not known" where the service cannot check.
- **Officer app:** passwords longer than 128 characters were cut off without a message. The limit is now 256.
- **Tools:** `python -m vigilvoice.retention`, `python -m vigilvoice.recording_crypto`,
  `python backend/tools/find_secrets.py`, and more warnings in `python -m vigilvoice.check`.

## 3. Files

| Area | New | Changed |
|---|---|---|
| Backend | `authorization.py`, `limits.py`, `recording_crypto.py`, `retention.py`, `posture.py`, `tools/find_secrets.py`, `proposals/monitoring_authority.py` | `api`, `auth`, `auth_api`, `body_limit`, `check`, `config`, `dashboard_api`, `errors`, `live`, `live_api`, `live_recording`, `live_worker`, `live_ws`, `recording_api`, `records`, `storage`, `upload`, `upload_worker`, `pyproject.toml`, `.env.example` |
| Tests | Nine files, `test_m08_*.py` | `browser.py`, `test_browser_call.py`, `test_call_page.py`, `test_live.py` |
| Dashboard | `scripts/csp.mjs` | `package.json`, two pages, `types.ts` |
| Mobile | | `package.json`, `package-lock.json`, `OfficerApp.tsx` |
| Deployment | `deploy/secure/` | |

No migration, `.env` file or existing recording was changed. `cryptography` was already installed through another
package. It is now named in `pyproject.toml` with the same version.

**Changes to existing tests.** No check was removed or relaxed. The production settings now name a contact policy, and
invented contacts no longer share one phone number, because a shared number now means conflicting data. Chrome is
now found on macOS, where the browser tests used to be skipped.

## 4. Evidence

| Claim | Measured |
|---|---|
| Crash of the calling app, real LiveKit, program killed | Before: call open 43 s, other person recorded throughout. After: 18 s and 3 s. 2 of 2 runs |
| Crash of the worker, real LiveKit, program killed | Both people cut off, record closed, nobody can rejoin. 3 of 3 runs |
| Monitored and private calls between two real Chrome browsers | Pass. See the note in section 6 |
| Encryption speed | 100 MB in 0.13 s on this laptop |

## 5. Results of the Module 08 tests

**111 tests, all pass.**

| File | Tests | Covers |
|---|---|---|
| `test_m08_access.py` | 4 | Every route with every role; another prison's records answer exactly like missing ones |
| `test_m08_private.py` | 29 | Private calls, doubtful contacts, changes during a call, failed checks, revoked orders |
| `test_m08_sessions.py` | 19 | Address limit, request size, live feed, closed documentation |
| `test_m08_crypto.py` | 20 | Format, tampering, keys, playback, worker, live calls |
| `test_m08_retention.py` | 16 | Nothing due without a period; two approvals; holds |
| `test_m08_config.py` | 15 | Secrets, warnings, audit history, human review |
| `test_m08_crash.py` | 5 | Killed programs, real LiveKit |
| `test_m08_https.py` | 1 | Real Nginx, API and LiveKit, certificates checked |
| `test_m08_pages.py` | 2 | Built dashboard in real Chrome; a foreign script is refused |

## 6. Regression of the other modules

| Check | Result |
|---|---|
| Whole backend suite | 707 passed, 0 failed, 17 skipped |
| Types (mypy, strict) | No problems in 109 files |
| Dashboard | 16 tests, types, lint and build pass |
| Mobile | 50 tests, types, lint, both web builds and the Android bundle pass |

- The 17 skipped tests call the real Gemini service. They cost money and were not asked for.
- After that run, one small correction was made in `live_worker.py` and two tests were added. The live-call,
  recording, LiveKit, crash, browser and private-call tests were then run again.
- **One browser test fails about one time in three, with or without this work:**
  `test_two_browsers_hold_a_monitored_call`. It measures the pitch of the first half-second too strictly. The original
  code failed in 1 of 3 runs and the new code in 1 of 3. It was left as it is.
- `test_revoking_an_order_ends_its_open_call` failed once in its first run and never again in more than ten. The cause
  was not found. If it fails again, its message now shows the state of the worker.

## 7. Encryption

Tested: every size around a piece boundary; a change of any part of the header or a piece; pieces moved, repeated or
cut off; one recording in the place of another; wrong, missing, damaged and replaced keys; a key file that others can
read. A bad key file stops the service, so that nothing is stored unencrypted by mistake.

It is **integrated** in uploads, playback, checking and live calls, and off until `RECORDING_KEY_FILE` is set.
Transcripts in the database, backups, and the file of a call in progress are not encrypted by it.

## 8. HTTPS

Tested with a real Nginx: certificate and name checked, TLS 1.1 refused, HTTP sent to HTTPS, secure cookie, WSS for the
live feed and for LiveKit's signalling, other origins refused, limits, and no search words in the log. Two faults were
found and fixed by the test: Nginx's own default log contained search words, and one failed connection made it
refuse everyone for 10 seconds.

Missing: a server, names, certificates and a public LiveKit. See [what is needed](../../deploy/secure/README.md#still-needed).

## 9. Privacy safeguards

See [Data privacy](DATA_PRIVACY.md). In short: if it is not certain that a call may be monitored, it is private. The
person can still make the call.

## 10. Mobile packages

29 known faults (7 high) became 0. The fixes that npm offered were large downgrades, so newer versions of six
indirect packages are set in `overrides` instead. **The app has not been run on an Android phone with them.** The
dashboard has 0. The Python packages have 0, apart from the installer `pip` on this computer.

No secret was found in the code, in any commit of any branch, or in the built apps, so no key has to be replaced.

## 11. Weaknesses that remain

| Weakness | Risk | What would close it |
|---|---|---|
| A lawyer listed as "friend", with a number that nobody marked | High | Checking of advocates' numbers by the department |
| No second factor | High for real use | SEC-13 |
| The calling app has no sign-in of its own | High for real use | SEC-17 |
| Audio captured before a contact was marked privileged is kept | High | A decision: who may open and destroy it |
| The master key is a file on the same server | Medium | A key management service |
| A muted app that crashes is noticed only after about 21 s, then the 20 s wait | Medium | A signal from the app itself |
| No malware scan. `ffmpeg` runs as the same user as the service | Medium | SEC-25 |
| The database owner can edit alert and incident histories, though not the audit log | Low. The audit log would show it | The same trigger as on the audit log |
| The address limit is counted in each API process and forgotten at a restart | Low | Nginx limits too. A shared store for several servers |
| A transcript that tries to instruct the model was not tested with the real model | Unknown | SEC-06 |

## 12. What needs an approval

| Decision | Who |
|---|---|
| The rule for classifying contacts, and the list of words | Department |
| Migration `0013`: orders that can be revoked, and the database rule against monitoring lawyers | Shared backend, Module 02 |
| Migration `0012`: audit log viewer and closing accounts | Shared backend |
| Changes in the shared backend and in `live_worker.py` | Their owners |
| Switching encryption on, and where the key and its copy are kept | Module 01, shared backend |
| Retention periods, calls closed as "unclear", and what survives a deletion | Counsel |

## 13. To integrate

1. Merge pull request 1, then 2. This work is based on 2.
2. Review and commit this worktree as its own pull request.
3. Do **not** apply `4_sign_out_ends_feed.patch`: this work replaces it. Patch 5 is still needed.
4. In production set `CONTACT_POLICY_REF`, and `TRUSTED_PROXIES` when there is a proxy.
5. Before applying `0013`, enter the monitoring orders. With an empty register nothing is monitored.
6. Run `npm ci` in `mobile/` and test on a phone.

## 14. Limits of these tests

- One computer (macOS), one API process, synthetic voices and invented people. No load test.
- Android, a public network, a real certificate authority and an independent review: not done.
- Private calls were tested with real browsers and with fakes, not with a phone line.

## 15. Final verdict

**Not fully complete.** Blocked by: the approvals in section 12, two open pull requests, sign-in for devices, a second
factor, a server with certificates, and tests on Android. Suitable for a demonstration with synthetic data after review
and merge. Not for real calls.
