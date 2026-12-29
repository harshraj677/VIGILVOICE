# Backend handoff for the calling app

*29 December 2026. What the app can use today, and what must exist before it can go further.*

> **The app now exists**, in `mobile/`. It uses only the device API below, through a
> [development stand-in](../../mobile/stand-in/device_api.py). When the backend has these routes, change the
> app's address. No screen changes. See [the report](MODULE_07_FINAL_REPORT.md).
>
> `feature/live-audio` now has two other `/v1/device` routes, for links that an officer gives out. They do not
> replace the ones below: see [Open issues](../02_MODULE_2_LIVE_MONITORING/OPEN_ISSUES.md#8-device-sign-in).

## The device API that the app needs

Documented already, or **new** where the contract had nothing. Every request has the headers `X-Device-Id`
and `X-Device-Key`, and after sign-in `Authorization: Bearer <sessionToken>`.

| Request | Answer |
|---|---|
| **New** `POST /v1/device/enrol` `{ code }` | `{ deviceId, deviceKey, deviceName }` |
| `POST /v1/device/session` `{ prisonerNo, pin }` | `{ sessionToken, expiresInSeconds, contacts: [{ contactId, relation, phoneEnding, private }] }` |
| **New** `POST /v1/device/session/end` | `204`. Also ends an open call |
| `POST /v1/device/calls` `{ contactId }` | `201` `{ callId, monitored, roomToken, roomUrl, roomTokenExpiresInSeconds }` |
| **New** `POST /v1/device/calls/{id}/token` | `{ roomToken, roomUrl, roomTokenExpiresInSeconds }` |
| **New** `GET /v1/device/calls/{id}` | `{ status, monitored, monitoring, secondsLeft, otherSideNotice, ended }` |
| `POST /v1/device/calls/{id}/notice-ack` `{ side: "inmate" }` | `204`. Monitored calls only |
| `POST /v1/device/calls/{id}/help` `{ eventId }` | `204`. Same ID on a retry, one alert |
| `POST /v1/device/calls/{id}/end` | `{ durationSec }`. Safe to repeat |
| `GET /v1/ready` | Exists |

Rules that the app relies on:

- Codes: `device_unknown` and `session_ended` with `401`, `locked` with `429`, `already_in_call` with `409`.
  One answer for every wrong number or PIN, and a lockout.
- A session sees only calls that it made. A new sign-in ends a call that the device left open.
- The app asks for the status every second until monitoring is confirmed, then every 8 seconds. Do not
  write an audit entry for each.
- The server checks contact, authority and capture again, whatever the app sent.
- Audit entries name the prisoner's session. The stand-in cannot do this.

Still to decide: where the authority for monitoring comes from when no officer starts the call, and how
the other person is telephoned and hears the notice.

## Test when the routes exist

1. A full monitored call, with transcript and alert.
2. A private call: nothing recorded, no transcript.
3. A wrong PIN six times, an unknown device, another session's call.
4. The app stopped by force during a call. The server must end it.
5. Capture stopped during a call. The app must say so, and the call must end.

## In short, before the app existed

A development app can join a test call, speak, hear the other side and press the help button. **It
cannot sign in as a device.** Device sign-in, the contact list and `/v1/device/*` are not built, so
outside development the backend refuses device tokens and help requests with `503`.

Use synthetic speech and invented people only.

## What works today, in development

An officer stands in for the device. The request carries `x-dev-officer: <staff number>` and must
come from the same machine as the backend. An app on a phone or in an emulator therefore cannot
make these requests itself: a script or the dashboard on that machine must pass it the token.

| Step | Request | Notes |
|---|---|---|
| 1. Create the call | `POST /v1/live-sessions` `{ inmateId, contactId, authorityRef }` | `201` with `callId` and `monitored`. A lawyer's call has `monitored: false` |
| 2. Get a token | `POST /v1/live-sessions/{callId}/tokens` `{ "role": "inmate" }` or `"outside"` | `{ token, url, room, identity, expiresInSeconds }` |
| 3. Record the notice | `POST /v1/live-sessions/{callId}/notice` `{ "side": "inmate" }`, then `"outside"` | Monitored calls only |
| 4. Join | LiveKit `connect(url, token)` | Publish the microphone only |
| 5. Help | `POST /v1/live-sessions/{callId}/help` `{ "eventId": "<uuid>" }` | One ID for each press. Repeat the same ID when retrying |
| 6. Status | `GET /v1/live-sessions/{callId}` | `status`: `waiting`, `ready`, `active`, `ending`, `ended` |
| 7. End | `POST /v1/live-sessions/{callId}/end` | Safe to repeat. Closes the room |

## LiveKit rules

- A token is for one call, one room and one side. It must be used within 2 minutes. A client that
  has joined stays connected.
- The token allows a microphone, and no video, data or screen sharing.
- The backend creates and deletes rooms. The app cannot.
- `ws://` works only on the same machine. Any other device needs `wss://`.
- When the room closes, treat the call as over and clear the screen.

## Rules the app must keep

- Show the monitoring status from `monitored`. Never work it out in the app.
- Do not let anyone speak before both notices are recorded.
- Keep tokens in memory. Never store or log them.
- Never send an inmate's name, a prison ID or a role. The backend reads them from its own records.
- Never record or transmit audio outside the LiveKit room.

## Errors

Every error is `{ "detail": "...", "code": "..." }`. `code` is present only where cases need to be
told apart. With `422`, `detail` can also be a list of `{ type, loc, msg }`.

| Code | Meaning for the app |
|---|---|
| `401` | Not signed in |
| `403` | Not allowed |
| `404` | Does not exist, or belongs to another prison |
| `409` | `already_in_call`, or the call has ended |
| `422` | `not_a_contact`, `contact_not_verified` or `no_authority` |
| `503` | The service, or audio capture (`no_worker`), is unavailable. Offer another try |

On screen, say only that the call cannot be made and to ask an officer.

## Live updates

`/v1/live/events` is for monitors and supervisors. The app must not use it. It learns the call's
state from LiveKit and from `GET /v1/live-sessions/{callId}`.

## Must be decided and built first

| Needed | Why | Who |
|---|---|---|
| Device enrolment and prisoner sign-in with a PIN | Gap G7. Officer sign-in (`/v1/auth`) must not be reused on a device in a prisoner's hands | Shared backend, prison operations |
| `POST /v1/device/session` | Returns a session and the approved contacts | Shared backend |
| `POST /v1/device/calls`, and `/notice-ack`, `/help`, `/end` below it | The app must not hold officer rights | Shared backend, Module 02 |
| Weekly limits and call length per prisoner | Gap G8. There is no setting for them | Prison operations |
| Notice text and audio in Kannada, English and Hindi | Wording must be approved | Department |
| Dialling a real phone | Only LiveKit test calls exist | Module 02 |

The planned requests are in [REST API contracts](../06_SHARED_BACKEND/REST_API_CONTRACTS.md#device-api).
The new routes should reuse the checks in `live_api.py`, not repeat them.
