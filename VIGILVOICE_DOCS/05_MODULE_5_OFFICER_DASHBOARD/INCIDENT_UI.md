# Incident review screen

*Specification: Sections 7 and 9. The review process is in [Officer review](../04_MODULE_4_ALERT_INCIDENT/OFFICER_REVIEW.md).*

```text
Alert A-0388, coercion
+--------------------------------------------+---------------------------+
| [ waveform, flagged part marked ]          | History                   |
| [Play clip] [10 s earlier] [0.75x]         | 10:42:07 Alert raised     |
|                                            | 10:42:31 Acknowledged     |
| Quoted words                               | 10:43:02 Clip played      |
| ಅವನಿಗೆ ಹೇಳು, statement ಕೊಟ್ರೆ ಸರಿ ಇರಲ್ಲ        |                           |
| Machine transcript. Listen before deciding.| Why it was flagged        |
|                                            | Specific: some            |
| Remark                                     | Immediate: no             |
| [ What did you hear?                     ] | Rule result: medium       |
|                                            |                           |
| [Confirmed][False alarm][Unclear][Escalate]| Prompt v1                 |
+--------------------------------------------+---------------------------+
```

## Behaviour

- The three outcome buttons stay disabled until the clip has been played. Say why: "Play the clip to decide."
- The outcome also needs a remark.
- Show the innocent reading next to the reason, with equal weight.
- `alerts` has no columns for specificity and immediacy, which this screen shows. **Proposed:** add both.
- Opening the alert shows the inmate's name and writes an audit entry.
- If the alert changed meanwhile, keep the typed remark and explain what happened.

## Audio player

| Control | Behaviour |
|---|---|
| Play | Starts 5 seconds before the flagged words |
| 10 s earlier | For more context |
| Speed | Includes 0.75x for unclear speech |
| Waveform | Flagged part marked. Click to move |
| Link expired | Get a new link and continue from the same place |

## After a decision

**Proposed:** show the result, then offer the next alert in the queue. Do not open it automatically.
