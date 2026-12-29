# Live monitoring overview

*Specification: Sections 3 and 5.*

| | |
|---|---|
| **Input** | A call the gate has allowed, with one audio track per side |
| **Output** | Live captions, saved segments, a stored recording, and markers for any gap |
| **Runs in** | `vigilvoice.audio_worker` |
| **Hands over to** | [Module 3: AI detection](../03_MODULE_3_AI_DETECTION/README.md), after every final segment |

## How a call flows

1. The app requests a call and the [call gate](../00_PROJECT_FOUNDATION/SYSTEM_ARCHITECTURE.md#the-call-gate) checks it.
2. LiveKit joins the app and the outside party's phone.
3. The notice plays to both sides.
4. The audio worker subscribes to both tracks and starts the recording.
5. Each track gets its own Gemini session.
6. Interim text appears as a grey caption. Final text is saved and analysed.
7. After the call, the saved audio is transcribed again to get exact word times.

For a private legal call, steps 4 to 7 never happen.

## Boundaries

- The call must never depend on Gemini. If transcription fails, people keep talking and the recording continues.
- This module does not judge what is said, and does not identify anyone by voice.

This is the riskiest module, so it starts only after the recorded path works.
