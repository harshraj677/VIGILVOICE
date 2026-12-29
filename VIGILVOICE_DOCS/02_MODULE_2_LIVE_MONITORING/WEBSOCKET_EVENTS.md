# Live monitoring events

*Specification: Section 7. The full contract and code are in [WebSocket contracts](../06_SHARED_BACKEND/WEBSOCKET_CONTRACTS.md).*

> **The backend built on 29 December uses different names**, from the team's later
> instruction (`transcript.partial`, `transcript.final`, `transcript.gap`,
> `session.*`). The contract in `backend/docs/LIVE_MONITORING.md` applies. The table
> below is the specification's.

| Event | Sent when | The dashboard should |
|---|---|---|
| `caption.interim` | Gemini returns text that may still change | Replace the grey caption for that side |
| `segment.final` | A segment has been saved | Clear the caption and add the line |
| `call.gap` | Audio could not be transcribed | Show a marker at that time |
| `system.health` | Transcription changes state | Show or clear the banner on every screen |

Alert events come from Module 4.

## Rules

- Send `segment.final` only after the database has saved the segment, so a refresh shows the same text.
- Order lines by `startMs`, not by arrival. The two sides finish at different times.
- Ignore a `segmentId` that is already on screen. Reconnecting can repeat events.

## Keep interim captions out of the replay stream

The contract gives `caption.interim` no `eventId`. The server code, however, sends everything it reads from the Redis Stream with an ID and replays it after a reconnect. Captions change several times a second, so storing them there would replay stale text and push older alerts out of the stream sooner.

**Proposed:** send interim captions through Redis publish and subscribe, which keeps nothing, and use the stream for everything else.

There is also no event for a call starting or ending, though the live screen must show both. **Proposed:** add `call.started` and `call.ended`, each with `callId`.
