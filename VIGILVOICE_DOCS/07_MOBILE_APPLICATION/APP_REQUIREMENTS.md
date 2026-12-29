# Mobile app requirements

*Specification: Section 4.*

| Area | Requirement |
|---|---|
| Device | Owned by the department, fixed in place, enrolled in device management. Android lock-task mode, with no browser, app store or USB data |
| Identity | PIN and an officer's presence. The system records who was signed in, and never claims the voice belongs to that person |
| Contacts | Approved contacts only. No dial pad |
| Call token | Issued by the server for one call and one room, valid for 2 minutes to join. The Gemini key never reaches the device |
| Audio | WebRTC with DTLS-SRTP. Echo cancellation and noise suppression on. A wired handset is clearer than a loudspeaker |
| Lost network | Reconnect for 20 seconds with a spoken message. If that fails, end the call and do not count it against the weekly limit |
| Help button | "I need help now" alerts the duty officer directly. It does not depend on the AI |
| Monitoring status | Always visible during a call |
| After a call | Return to a blank start screen. No names or numbers stay on the device |
| Languages | Kannada, English and Hindi at launch. Add Tamil, Telugu and Urdu audio according to the prison population |

## Accessibility

Many users may not read comfortably, so every screen has audio. **Proposed:** large buttons, a picture or icon for each contact, a replay button for the spoken text, and a language choice on the first screen.

## Tests

T4 (both sides hear the notice first) and T10 (a private call stores nothing) must pass on a real device.
