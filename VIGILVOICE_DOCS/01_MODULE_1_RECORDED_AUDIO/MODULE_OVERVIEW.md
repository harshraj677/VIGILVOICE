# Recorded audio overview

*Specification: Sections 3 and 5.*

This module handles calls that already exist as files. It comes before live audio because it carries less risk and gives the detection and alert modules real transcripts to work with.

| | |
|---|---|
| **Input** | WAV, MP3, M4A or OGG, with an authority reference and a declaration that it is not a legal call |
| **Output** | An unchanged original, a converted copy, and transcript segments with times and speakers |
| **Runs in** | The API (receiving the file) and `vigilvoice.upload_worker` (everything after) |
| **Hands over to** | [Module 3: AI detection](../03_MODULE_3_AI_DETECTION/README.md), through the job queue |

## Boundaries

- It does not decide whether speech is suspicious. Module 3 does.
- It does not identify speakers. It labels them "Speaker 1" and "Speaker 2" until an officer says who is who.
- The dashboard screens for upload, playback and transcripts are listed in [Dashboard overview](../05_MODULE_5_OFFICER_DASHBOARD/DASHBOARD_OVERVIEW.md).

The same transcription step runs again on the saved audio of a live call, to supply exact word times. See [G11](../PROJECT_STATUS.md#known-gaps-in-the-specification) before building that.
