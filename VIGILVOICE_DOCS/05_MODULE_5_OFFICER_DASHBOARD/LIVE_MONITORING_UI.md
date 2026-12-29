# Live monitoring screen

*Specification: Section 9.*

```text
Call C-1047, live 04:36
+------------------------------------------+-----------------------------+
| 04:02 Inmate                             | Medium  Coercion            |
| ಅಮ್ಮ ಹೇಗಿದ್ದಾರೆ? ಊಟ ಆಯ್ತಾ?                  | Asks the other person to    |
| 04:07 Outside                            | pass a warning about giving |
| ಆಯ್ತು. ನಾಳೆ court ಇದೆ, lawyer ಬರ್ತಾರೆ.        | a statement.                |
| 04:19 Inmate                             | Innocent reading: advice    |
| [ಅವನಿಗೆ ಹೇಳು, statement ಕೊಟ್ರೆ ಸರಿ ಇರಲ್ಲ.]    | that it may harm his case.  |
| 04:34 Outside, still speaking            | [Play from 04:14] [Open]    |
| ಯಾಕೆ...                                   +-----------------------------+
|                                          | Inmate, contact, notice,    |
|                                          | authority                   |
+------------------------------------------+-----------------------------+
```

Square brackets mark the flagged line. The sample conversation is constructed, and its Kannada needs review by a native speaker.

## Content

| Area | Shows |
|---|---|
| Call list | Active monitored calls, with any alert |
| Transcript | Both sides with times. Interim text in grey. Flagged lines highlighted |
| Alert card | Severity, category, reason, innocent reading, play and open buttons |
| Call details | Prisoner number, contact, whether the notice played, authority |

## Behaviour

- Play starts 5 seconds before the flagged line.
- Keep the newest line in view, but stop scrolling when the officer scrolls up. Offer "Jump to latest".
- Show a gap as a line in the transcript: "Not transcribed, 04:40 to 04:52. This part will be added after the call."
- When the call ends, say so and keep the transcript on screen.
- When transcription is down, show a banner on every screen.
- Do not list private legal calls with a transcript or a listen button. At most, count them.

Playing part of a call that is still in progress needs the recording to be readable while it is being written. The specification does not say how. **Proposed:** store the recording in short pieces.

Event handling is described in [Live monitoring events](../02_MODULE_2_LIVE_MONITORING/WEBSOCKET_EVENTS.md).
