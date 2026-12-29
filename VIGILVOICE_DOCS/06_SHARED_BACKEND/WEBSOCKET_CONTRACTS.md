# WebSocket contracts

*Specification: Sections 7, 8 and 9.*

> **This page is the specification's planned contract.** What is actually built,
> and how it differs, is in [API_CONTRACTS.md](../../API_CONTRACTS.md).

```text
WS /v1/events?after=<lastEventId>

hello              { eventId }          sent once, the point to resume from
caption.interim   { callId, channel, text }
segment.final     { eventId, callId, segmentId, channel, startMs, endMs, text }
alert.created     { eventId, alertId, callId, category, severity, startMs }
alert.updated     { eventId, alertId, state, assignedTo }
call.gap          { eventId, callId, channel, atMs, reason }
system.health     { transcription: "ok" | "degraded" | "down" }
```

The server also sends `{ "type": "ping" }` when nothing has happened for 10 seconds.

## Connecting

- Only monitors and supervisors may connect, using the session cookie.
- The `Origin` header must match `DASHBOARD_ORIGIN`.
- A refused or expired connection closes with code 1008.
- The session is checked again before every batch of events.

## Resuming

1. The server sends `hello` with the current position.
2. The client remembers the last `eventId`.
3. After a break, it reconnects with `?after=<lastEventId>` and receives what it missed.

Each prison has one Redis Stream of about 100,000 events. If a client was away so long that its position has been removed, it gets no warning. After any reconnect, load the alert queue again too.

## Server

`find_officer` is in [Authentication](AUTHENTICATION.md).

```python
@app.websocket("/v1/events")
async def events(ws: WebSocket, after: Annotated[
        str, Query(pattern=r"^(\$|\d+(-\d+)?)$")] = "$") -> None:
    db, redis = ws.app.state.db, ws.app.state.redis
    officer = await find_officer(db, ws.cookies.get("session"))
    if (officer is None or officer["role"] not in ("monitor", "supervisor")
            or ws.headers.get("origin") != ws.app.state.cfg.dashboard_origin):
        await ws.close(1008)
        return
    await ws.accept()
    stream = f"events:{officer['prison_id']}"
    if after == "$":                    # pin "now" so nothing slips between reads
        last = await redis.xrevrange(stream, count=1)
        after = last[0][0] if last else "0"
    await ws.send_json({"type": "hello", "eventId": after})
    try:
        while True:                     # replays what was missed, then follows live
            rows = await redis.xread({stream: after}, count=100, block=10_000)
            if await find_officer(db, ws.cookies.get("session")) is None:
                await ws.close(1008)    # signed out or expired while connected
                return
            for _, items in rows or []:
                for after, event in items:
                    await ws.send_json({"eventId": after, **event})
            if not rows:                # quiet: a failed ping reveals a closed tab
                await ws.send_json({"type": "ping"})
    except WebSocketDisconnect:
        pass
```

The Redis client must use `decode_responses=True`. Redis returns every field as text, so numbers need converting. See [G13](../PROJECT_STATUS.md#known-gaps-in-the-specification).

## Client

```tsx
"use client";
import { useEffect, useRef, useState } from "react";

export type VigilEvent = { eventId: string; type: string; [key: string]: unknown };

/** Follows /v1/events and, after a break, asks only for what was missed. */
export function useEvents(onEvent: (e: VigilEvent) => void) {
  const [connected, setConnected] = useState(false);
  const handler = useRef(onEvent);
  useEffect(() => { handler.current = onEvent; });

  useEffect(() => {
    let ws: WebSocket, last = "$", tries = 0, stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    const open = () => {
      ws = new WebSocket(`wss://${location.host}/v1/events?after=${encodeURIComponent(last)}`);
      ws.onopen = () => { tries = 0; setConnected(true); };
      ws.onmessage = m => {
        const e = JSON.parse(m.data);
        if (e.eventId) last = e.eventId;
        if (e.type !== "ping" && e.type !== "hello") handler.current(e);
      };
      ws.onclose = () => {
        setConnected(false);
        if (!stopped) timer = setTimeout(open, Math.min(1000 * 2 ** tries++, 15_000));
      };
    };
    open();
    return () => { stopped = true; clearTimeout(timer); ws.close(); };
  }, []);
  return connected;      // show "Reconnecting" on screen while false
}
```

The client retries after any close, including code 1008. **Proposed:** on 1008, go to the login screen.

The address uses `wss://`, so local development needs HTTPS, or a change that picks `ws://` for plain HTTP.

## Adding an event

1. Add it to this page.
2. Give it an `eventId` if it must survive a reconnect.
3. Send IDs and state. Never include an inmate's name.
4. Make the client ignore types it does not know, so old dashboards keep working.
