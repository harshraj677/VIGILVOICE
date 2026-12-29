# Live monitoring tasks

**Stage 5. Done when T4, T5 and T6 pass.** Needs stages 1 to 4.

A backend for most of this was built and tested on 29 December, including real
speech-to-text with synthetic speech. **Module 2 is not complete.** A box is
ticked only when the whole task is done and tested; the table says what remains.
Evidence: `backend/docs/LIVE_MONITORING.md` (checklist) and
`backend/docs/LIVE_TRANSCRIPTION.md` (real Google results).

| Task | State | Remains |
|---|---|---|
| M2-01 | Done: Chrome and Edge hold a call through LiveKit 1.14.1 (`test_two_browsers_hold_a_monitored_call`), on one computer | Two computers: needs a certificate and a reachable LiveKit |
| M2-02 | Gate built and tested for an unknown inmate, a non-contact, an unverified contact, another prison, privilege, missing authority, one call per inmate and no live worker | A test where the check itself fails; time-of-day and weekly limits |
| M2-03 | Done: one room per call, 2-minute join tokens, tested | |
| M2-04 | Done: `/call`, with sign-in, contact choice, 2-minute links, notice, timer and end button | A device sign-in (G7) instead of links |
| M2-05 | The notice is shown to each side in English, Hindi and Kannada, and accepting it is recorded | **Speaking it.** The wording needs the department's approval and native speakers |
| M2-06 | **Blocked**: no SIP trunk or PBX, credentials, number, Redis or public address. The exact list is in `backend/docs/LIVE_MONITORING.md` | All |
| M2-07 | Done: subscribes to each side's microphone only after both notices; tested with real LiveKit and real speech | |
| M2-08 | Done: stereo WAV from the tracks, SHA-256 stored once (migration `0011`), playback and an integrity check | Encryption at rest (M1-02) |
| M2-09 | `LiveLeg` replaced by `SidePipeline`. G2 (frame lost when a session fails): covered by sending unanswered audio again, tested | G1 (connection drops while ending) not tested as such |
| M2-10 | Final lines saved and `transcript.final` sent, tested with real speech. Detection jobs are created from stored lines by the Module 3 worker | Live windows tested with a scripted model only, not the real one |
| M2-11 | Gap markers, transcription state, worker heartbeats, `GET /v1/live/health` | `system.health` event |
| M2-12 | Not built | All, after the G11 decision |
| M2-13 | Done in migration `0003`; `0006` also refuses a provider session for such a call | |
| M2-14 | Delay measured with synthetic speech: 0.26 to 1.13 s from end of audio to final line. Two browsers with real Google tested | T4 to T6 as written: a spoken notice, 12 minutes of human speech, and alerts (Module 4) |
| M2-15 | Done: a private call with the real transcriber attached made no request, and one between two browsers left no recording and no words | |
| M2-16 | Provider outages tested with a fake Google server: gaps recorded, call continues | Real network block; "gap filled later" needs M2-12 |
| M2-17 | Tested with a fake Google server that stops answering | Real network block |
| M2-18 | Not done | All |

The three timing tests reported here before are explained and fixed, and a very likely
cause of the end-to-end failure was found and fixed. Three of these four were faults in the product: a line lost or given the wrong
time when Google's answer came late, a wait at the end of a call that was too short, and a
side that was never transcribed when someone spoke in the first second. Details:
`backend/docs/LIVE_TRANSCRIPTION.md`.

## Calls

- [x] M2-01 Run LiveKit and connect two browsers
- [ ] M2-02 Call gate with a test for every refusal, including a failed check
- [x] M2-03 Room tokens: one call, one room, 2 minutes to join
- [x] M2-04 Browser call page with contact choice, notice, timer and end button
- [ ] M2-05 Notice to both sides, then `notice_played_at`
- [ ] M2-06 SIP trunk to an ordinary phone

## Audio and transcription

- [x] M2-07 Audio worker that subscribes to both tracks after the notice
- [x] M2-08 Two-channel recording with SHA-256
- [ ] M2-09 `LiveLeg` with [G1](../PROJECT_STATUS.md#known-gaps-in-the-specification) and [G2](../PROJECT_STATUS.md#known-gaps-in-the-specification) fixed
- [ ] M2-10 Save final segments, queue detection, send events
- [ ] M2-11 Gap markers and `system.health`
- [ ] M2-12 Transcribe again after the call, following the decision on [G11](../PROJECT_STATUS.md#known-gaps-in-the-specification)
- [x] M2-13 Reject segments for unmonitored calls in the database, [G15](../PROJECT_STATUS.md#known-gaps-in-the-specification)

## Second provider

- [x] Live transcription with Sarvam AI `saaras:v4` (Realtime API, one session per side), with fallback (`vigilvoice/sarvam_live.py`, `backend/docs/AI_PROVIDERS.md`). *Synthetic speech only*
- [ ] A live call between two browsers with Sarvam, and a long one

## Tests

- [ ] M2-14 T4, T5 and T6, recording the measured delay
- [x] M2-15 T10: a private call makes no request to Gemini
- [ ] M2-16 Block the network to Gemini during a call. The call continues and the gap is filled later
- [ ] M2-17 End a call while Gemini is unreachable. The worker finishes
- [ ] M2-18 Record a backup video of a working live call for the demo

The SIP trunk is not ready: use two browsers for the demo and say so.
