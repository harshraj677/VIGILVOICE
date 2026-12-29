# Open issues for the backend owner

*29 December 2026. Found while building Modules 05 to 07. No Module 02 code was changed.*

Checked against two versions:

- **Ours**: `feature/module-05-dashboard` (`683febd` and uncommitted work). Its live-call code is the same as on
  `main`, except for small Module 04 additions in `live.py` and `live_ws.py`.
- **Yours**: `feature/live-audio` at `2ff507e`, now on `main`, read and tested in a separate copy. Its own tests for live
  calls, recording, the call page, sign-in and LiveKit passed there (227 tests in the files run).

## Summary

| No. | Issue | Ours | `feature/live-audio` | Needed |
|---|---|---|---|---|
| 1 | One quiet Google session stops transcription for every call for 10 minutes | Present | **Still present**, reproduced | Fix |
| 2 | Live updates continue after an officer signs out | Not applicable: no password sign-in | **Still present**, reproduced | Fix |
| 3 | A call stays open after one side's app crashes | Present | Fixed: ends after 20 seconds | Nothing |
| 4 | Sound in the first second stops transcription for the call | Present | Fixed | Nothing |
| 5 | Reading a call's status writes an audit entry each time | Present | Still present, from the code | Decide |
| 6 | A side that is muted for 15 seconds ends a monitored call | Present | Still present, from the code | Confirm it is intended |
| 7 | Migration order | | Settled: `0008` follows `0011` | Review |
| 8 | Two different designs under `/v1/device` | | Conflict | Agree one design |

Issues 3 and 4 were confirmed fixed by your tests and by reading the code. The Module 07 crash test has not
been repeated on your branch.

## Update from Module 08 (local worktree, not merged)

- **Issue 2** is fixed there: the feed ends about 5 seconds after its session. It replaces patch 4.
- **Issue 3 was not fully fixed.** With a killed app and a real LiveKit, the call stayed open for **43 seconds**,
  and the other person was recorded all that time. LiveKit notices a dead app only after about 21 seconds, and
  until then it hands the worker silence that it makes up itself. The worker took that for sound, so
  `AUDIO_WARN_S` and `AUDIO_TIMEOUT_S` never applied. Module 08 counts the packets that really arrive. Now the
  call ends after about 18 seconds, and what the other person says is kept for only the first 3 of them. The
  transcript then shows a gap. **Please review `live_worker.py`.**
- A muted party is still taken to be present. If a muted app crashes, the old times apply.

## 1. A quiet session stops transcription for every call

- **Where:** `gemini_live.py`, `classify()` and `raise_for()`.
- **What happens:** Google can close a quiet session with code 1008. The code treats 1008 as a refused key or
  model, and blocks all sessions for `LIVE_AUTH_BLOCK_S` (600 seconds). Other calls lose their transcript too.
- **Shown on your branch:** a fake Google server closed the first session with 1008 while a call was in
  progress. Result: one connection, transcription blocked, and the rest of the call stored as gaps
  (`transcription_unavailable`).
- **Fix:** once any session has returned a line, treat this close as a normal drop and open a new session.
  A bad key is still refused at the first connection.
- **Patch:** [5_quiet_session_close.patch](../../backend/proposals/5_quiet_session_close.patch)
  has the fix and a test, made for your branch at `2ff507e`. The test fails without the fix and passes with it.
- **Limit:** a session that closes this way before any line has ever come back is still taken for a refused key.

## 2. Live updates continue after sign-out

- **Where:** `live_ws.py`, the check every 30 seconds. It looks at the officer's account, not the session.
- **What happens:** after sign-out, an open connection keeps receiving transcripts until it expires, at most
  `WS_MAX_MINUTES` (15). Switching the account off does stop it.
- **Shown on your branch:** the test in patch 4, run without the fix, fails: the connection stays open.
- **Note:** `SECURITY_REVIEW.md` on your branch says that the feed closes within 30 seconds for a signed-out
  officer. That is true only for an account that was switched off.
- **Patch:** [4_sign_out_ends_feed.patch](../../backend/proposals/4_sign_out_ends_feed.patch)
  applies cleanly to your branch.

## 3. The call stays open after a crash (fixed on your branch)

- **Where, in ours:** `live_worker.py`, `silent()` skips a side that is not in the room, so a missing side
  never counts as quiet.
- **Seen:** the browser of the prisoner's side was stopped by force. The call stayed `active` and monitored,
  and the other person was still recorded, for 45 seconds until the test ended it. The prisoner could not
  call again (`already_in_call`).
- **In your branch:** `PARTY_LEFT_S` ends the call after 20 seconds, also for private calls. This should let
  APP-15 pass. The app also gives up after 20 seconds, so the two agree.

## 4. Early sound stops transcription (fixed on your branch)

- **Where, in ours:** `live.py`, `permitted()` raises `not_permitted` until `capture_confirmed_at` is set.
- **Seen:** sound above about −50 dBFS, which is ordinary room noise, in the second before capture was
  confirmed. Transcription was off for the rest of the call.
- **In the app:** the microphone stays off until the server confirms monitoring. Keep this in any case.
- Our earlier patch for this was removed.

## 5. Status requests fill the audit log

`GET /v1/live-sessions/{id}` writes `live_session_opened` each time. The app asks every second until
monitoring is confirmed, then every 8 seconds, so one long call writes hundreds of entries. A device status route
should not write one for each request. For officers, consider one entry for each officer and call.

## 6. A muted side ends the call

After 15 seconds without audio from one side (`AUDIO_TIMEOUT_S`) a monitored call ends with `no_audio`. This
is a safe default, and the app warns about it. Please confirm that it is wanted when someone mutes on purpose.

## 7. Migration order (settled by CONTRIBUTING.md on `main`)

`0009` to `0011` are on `main`, so Module 04's `0008` follows `0011`: one line in our file, none in yours. The dashboard
proposal is `0012`. `main` at `7ba230d` is merged into Modules 04 to 08.

## 8. Device sign-in

Your `/v1/device` and the app's contract answer different questions:

| | Your branch | What the calling app needs |
|---|---|---|
| Who starts a call | An officer, who gives each side a link | The prisoner, with a number and PIN |
| Proof of identity | A room token: one call, one side, 2 minutes | An enrolled device, then a prisoner session |
| Routes | `GET /v1/device/call`, `POST /v1/device/notice-ack` | Nine routes in the [handoff](../07_MOBILE_APPLICATION/BACKEND_HANDOFF.md) |

No path is used by both, so they can exist together. **They do not replace each other**: a link works for
whoever holds it, and gap G7 stays open. The outside person's page and notice from your branch can serve the
app's calls too.

### What the app depends on

| Needed | Why | Owner |
|---|---|---|
| Tables for devices, PIN hashes, failed attempts and prisoner sessions | G7. Needs a migration number | Shared backend |
| Enrolment by an administrator with a one-time code; a device can be switched off | A stolen device must stop working | Shared backend |
| One answer for a wrong number or PIN, a lockout, and limits by device | Prevents guessing | Shared backend |
| `calls`, `token`, status, `notice-ack`, `help`, `end` for the prisoner's own call only | The app must never hold officer rights | Module 02 |
| `help` accepts a prisoner session and repeats safely by `eventId` | Today it works only in development | Module 04 |
| Codes `device_unknown`, `session_ended`, `locked`, `already_in_call` | The app chooses its message from them | Shared backend |
| Audit entries that name the prisoner's session | The stand-in's calls appear under an officer's name | Shared backend |
| LiveKit at an address that a phone can reach, with `wss://` | `deploy/compose.yaml` announces `127.0.0.1` | Owner of `deploy/` |
| `DASHBOARD_ORIGIN`, or an agreed rule for an app, for the officer app's live updates | A native app has no web origin | Shared backend |

**Decisions, not code**

- Who supplies the authority for monitoring when no officer starts the call?
- How is the outside person telephoned, and how do they hear the notice?
- What are the weekly limits and the length of a call (G8)?

## After you push an update

1. Repeat the crash test and a full call with the app on the merged code.
2. Replace `mobile/stand-in/` when the device routes exist, and set the app's address.
3. Only then build for Android and test on a device.
