# Dashboard overview

*Specification: Section 9.*

## The ten screens

| Screen | Main content | Must also handle |
|---|---|---|
| Login | Staff number, password, one-time code | Lockout after repeated failures |
| Dashboard | Four totals, urgent queue, categories, system health | First day, with no data yet |
| Recorded audio | Upload with authority and declaration, progress, results | Unsupported file, part transcribed |
| Live monitoring | Active calls, two-sided captions, flagged lines | Gap in transcription, call ended |
| AI alerts | Queue with filters by severity, category and state | Alert taken by another officer |
| Audio player | Waveform, jump to flag, speed, 10 seconds back | Link expired |
| Transcript viewer | Search, speakers, timestamps, tap a line to hear it | Low-quality audio warning |
| Incident management | Evidence, remark, outcome, escalation, history | Clip not yet played |
| Reports | Date range, category, prison, export | Large export prepared in the background |
| Administration | Users, roles, categories, authority orders, retention | Removing the last administrator |

The side menu has eight items: Dashboard, Live monitoring, Recorded audio, AI alerts, Incidents, Transcripts, Reports and Administration. Login comes before it, and the audio player sits inside other screens.

## The home screen

The queue is the main element, because deciding what to hear next is the officer's main job.

```text
+------------+-------------------------------------------------------------+
| VIGILVOICE | Today, Central Prison                                       |
|            | [Recordings analysed] [Live now] [Flagged today] [Awaiting] |
| Dashboard  |                                                             |
| Live       | Needs review, most urgent first     | Flags by category     |
| Recorded   | Critical  Distress    C-1042  0:21  | Coercion  ########### |
| Alerts     | High      Coercion    C-1039  4 min | Threat    ########    |
| Incidents  | Medium    Prohibited  C-1031 12 min | Abuse     #######     |
| Transcripts| Review    Abuse       C-1027 26 min | ...                   |
| Reports    |                                                             |
| Admin      | Flags confirmed, blind sample result, transcription status  |
+------------+-------------------------------------------------------------+
```

- Clicking a row opens the alert.
- The bottom line always shows whether transcription is working.
- On the first day, show "No calls analysed yet" and a link to upload a recording, not a row of zeros.

## Who sees what

The menu shows only what a role can use. FastAPI makes the actual decision. See [Access control](../08_SECURITY_PRIVACY/ACCESS_CONTROL.md).
