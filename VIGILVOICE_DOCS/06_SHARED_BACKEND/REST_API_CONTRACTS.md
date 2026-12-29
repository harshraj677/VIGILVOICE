# REST API contracts

*Specification: Sections 4 and 8.*

> **This page is the specification's planned contract.** What is actually built,
> and how it differs, is in [API_CONTRACTS.md](../../API_CONTRACTS.md).

FastAPI publishes the contract at `/openapi.json`, in development only. In production it, `/docs` and `/redoc` do not exist.

## Officer API

Supervisors can also do everything a monitor can.

| Method and path | Purpose | Role |
|---|---|---|
| `POST /v1/auth/login` | Sign in, sets an HttpOnly session cookie | All |
| `GET /v1/dashboard/summary` | Counts for the dashboard | All |
| `POST /v1/recordings` | Upload, with authority and declaration | Monitor |
| `GET /v1/calls?status=live` | Calls in progress | Monitor |
| `GET /v1/recordings/:id/transcript`, `/segments`, `/status` | Transcript | Monitor |
| `GET /v1/calls/:id/audio` | Audio link valid for 5 minutes | Monitor |
| `GET /v1/search?q=` | Search transcripts | Monitor |
| `GET /v1/alerts` | Queue, by state and severity | Monitor |
| `POST /v1/alerts/:id/acknowledge` | Take an alert, or 409 if already taken | Monitor |
| `POST /v1/alerts/:id/playback` | Record that the clip was heard | Monitor |
| `POST /v1/alerts/:id/close` | Outcome and remark, or 422 if not played | Monitor |
| `POST /v1/alerts/:id/escalate` | Send to a supervisor | Monitor |
| `GET /v1/reports` | PDF or CSV by date and category | Supervisor, and auditor without names ([G18](../PROJECT_STATUS.md#known-gaps-in-the-specification)) |
| `GET /v1/audit` | Audit log | Auditor |
| `/v1/admin/users`, `/v1/admin/categories` | Users, roles, detection categories | Admin |

### Built for the dashboard

These routes exist, all under `/v1/dashboard`: `/me`, `/summary`, `/health`, `/calls`, `/calls/:id`, `/search`, `/people`, `/reports`, `/reports/export`, `/activity`, `/settings`, `/officers`, `/officers/:id/active` and `/audit`. They stand in for the search, reports, audit and user routes above. The last two need a database change that is not approved yet. Roles and details: [Module 05 final report](../05_MODULE_5_OFFICER_DASHBOARD/MODULE_05_FINAL_REPORT.md).

## Device API

```text
POST /v1/device/session      { prisonerNo, pin }          -> { sessionToken, contacts[] }
POST /v1/device/calls        { contactId }                -> { callId, roomToken, monitored }
POST /v1/device/calls/:id/notice-ack   { side: "inmate" } -> 204
POST /v1/device/calls/:id/help                            -> 204   (raises a critical alert)
POST /v1/device/calls/:id/end                             -> { durationSec }
```

Notice acknowledgement comes from the device for the prisoner's side only. The server knows by itself when the outside party's notice has finished.

## Endpoints still missing

**Proposed.** The specification describes these actions but defines no endpoint:

| Method and path | Purpose |
|---|---|
| `POST /v1/auth/logout` | Sign out |
| `GET /v1/alerts/:id` | One alert with its history |
| `POST /v1/alerts/:id/reopen` | Reopen a closed alert, [G4](../PROJECT_STATUS.md#known-gaps-in-the-specification) |
| `POST /v1/calls/:id/speakers` | Say which speaker is which |
| `/v1/admin/inmates`, `/v1/admin/contacts` | Register prisoners and verify contacts, [G8](../PROJECT_STATUS.md#known-gaps-in-the-specification) |
| `/v1/admin/authority-orders`, `/v1/admin/retention` | Propose and approve, [G8](../PROJECT_STATUS.md#known-gaps-in-the-specification) |

## Conventions

- JSON uses `camelCase`. Python and the database use `snake_case`. Convert with Pydantic aliases.
- IDs are strings, including segment IDs.
- Times inside a call are whole milliseconds, ending in `Ms`. Other times are ISO 8601 in UTC.
- Lists use `?limit=` and `?cursor=`. **Proposed.**
- Alert actions return `{ "state": "..." }`.
- Errors are described in [Error handling](ERROR_HANDLING.md).
