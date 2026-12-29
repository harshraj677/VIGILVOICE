# LiveKit in the app

*Specification: Sections 3 and 4. The server side is in [LiveKit and WebRTC](../02_MODULE_2_LIVE_MONITORING/LIVEKIT_WEBRTC.md). The code-level details here are **proposed**. Check LiveKit's current React Native documentation.*

## Joining a call

1. Request the call and receive `callId`, `roomToken` and `monitored`.
2. Play the notice and send `notice-ack`.
3. Connect to the room with the token. Audio only, no video.
4. Publish the microphone, with echo cancellation and noise suppression on.
5. Play the outside party's track.

The room token must be used within 2 minutes. If the notice is replayed several times, it may expire, so be ready to ask for a new one.

## Connection states

| State | Screen |
|---|---|
| Connecting | "Calling", with a tone |
| Connected | Timer and monitoring status |
| Reconnecting | Spoken message, for up to 20 seconds |
| Disconnected | End the call and clear the screen |

## Rules

- The server decides about recording and monitoring. The app holds no such logic.
- Keep tokens in memory only. Never write them to storage or logs.
- The server ends the call at the time limit, even if the app does not.
- If the app crashes, it must return to the start screen, and the server must end the call.

## Android setup

- Permission to use the microphone, granted by device management
- Lock-task mode set by the device owner, so the user cannot leave the app
- Screen kept on during calls
- Audio sent to the wired handset, not the loudspeaker
