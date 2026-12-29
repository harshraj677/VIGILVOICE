# Transcribing recorded files

*Specification: Section 5. Limits come from Google documentation dated 1 and 2 November 2026. Check them again before the demo.*

| Property | Value |
|---|---|
| Model | `gemini-3.5-transcribe`, from `ASR_FILE_MODEL` |
| Connection | One request per file |
| Longest input | 1 hour, or 30 minutes with speakers or word times |
| Speaker separation | Up to 8. Three or more is experimental |
| Timestamps | Per word |
| Custom vocabulary | Up to 1,000 terms, best near 100. Not available together with speakers or word times |
| Kannada (`kn-IN`) | Listed |

Live calls use a different model. See [Live transcription](../02_MODULE_2_LIVE_MONITORING/LIVE_TRANSCRIPTION.md).

## Languages

Kannada, Hindi, Telugu, Malayalam and Marathi were on the list. Tamil and Urdu were not, and both matter in Bengaluru.

## Options by file type

| File | Speaker separation | Channel saved |
|---|---|---|
| One channel | On. Labels are "Speaker 1" and "Speaker 2" | `unknown`, until an officer assigns them |
| Two channels, one side each | Off. Each channel is transcribed separately | `inmate` and `outside`, once it is known which is which |

Always ask for word times, because the player jumps to flagged words. That means custom vocabulary cannot be used for recorded files.

The schema has no column for "Speaker 1" or "Speaker 2". **Proposed:** add `speaker_label text` to `segments`.

## Custom vocabulary

This applies to live calls. Use about 100 place names, prison terms and common English words heard in Kannada speech.

**Do not add threat words.** They make the recogniser more likely to hear violent words that nobody said.

## Accuracy

Published word error rates for Kannada range from about 18% to 33%, depending on the system and test. Expect visible mistakes, and label every transcript "Machine transcript". [AI evaluation](../09_TESTING_VALIDATION/AI_EVALUATION.md) explains how to measure ours.
