# Integration guidelines

*Specification: Sections 3, 8 and 9. The working practices are **proposed**.*

## Where the parts meet

| From | To | Contract |
|---|---|---|
| Dashboard | API | [REST API contracts](../06_SHARED_BACKEND/REST_API_CONTRACTS.md) |
| API | Dashboard, live | [WebSocket contracts](../06_SHARED_BACKEND/WEBSOCKET_CONTRACTS.md) |
| App or browser call page | API | [Device API](../06_SHARED_BACKEND/REST_API_CONTRACTS.md#device-api) |
| App | LiveKit | [LiveKit and WebRTC](../02_MODULE_2_LIVE_MONITORING/LIVEKIT_WEBRTC.md) |
| API | Workers | [Job queue](../06_SHARED_BACKEND/FASTAPI_ARCHITECTURE.md#job-queue) |
| Transcription | Detection | The `segments` table |
| Detection | Alerts | The `alerts` table |

## Working in parallel

- **Agree the contract first,** then build both sides.
- **The dashboard can start early.** Use sample responses until an endpoint is ready.
- **Detection can start early.** Typed transcripts work before transcription does.
- **Alerts can start early.** Insert sample alerts directly into the database.

## Changing a contract

1. Tell everyone who uses it.
2. Update the document and code together.
3. Generate the TypeScript types again. The build shows what broke.
4. Add new fields instead of renaming old ones when you can.

## Shared rules

| Topic | Rule |
|---|---|
| Times in a call | Milliseconds from the start of the call |
| Channel names | `inmate`, `outside`, `unknown` |
| Category and severity names | Exactly as in [Detection categories](../03_MODULE_3_AI_DETECTION/DETECTION_CATEGORIES.md) and [Severity levels](../03_MODULE_3_AI_DETECTION/SEVERITY_LEVELS.md) |
| Text | UTF-8 everywhere. Test with Kannada, not only English |
| IDs | Strings in JSON |
| Prison | Every query and event is limited to one prison |

## Connect the parts early

Join the parts at the end of every stage, not at the end of the project. At each stage, run this path as far as it goes:

> Upload a call, see the transcript, see the alert, play it, close it, find it in the audit log.

When something fails between two parts, look at the data at the boundary first: the HTTP response, the Redis job or the database row. It shows which side is wrong.
