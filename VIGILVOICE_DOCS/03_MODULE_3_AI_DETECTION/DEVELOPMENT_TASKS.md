# AI detection tasks

**Stage 3. Done when T2 and T7 pass.** Needs transcripts from stage 2.

## Build

- [x] M3-01 Pydantic models, quote check and severity function, with unit tests (`backend/tests/test_detection.py`)
- [x] M3-02 `classify()` against the real Gemini API (`gemini-3.5-flash-lite`, 29 December 2026)
- [x] M3-03 Detection worker. **Changed:** jobs are a PostgreSQL table with leases, not a Redis Stream, as for transcription
- [x] M3-04 Whole-call detection for recorded files, and for live calls when they end
- [x] M3-05 Live windows: last 40 segments, every 5 seconds at most. Tested with a scripted model only
- [x] M3-06 Merge with findings awaiting review within 60 seconds. Alerts themselves are Module 4
- [ ] M3-07 Save findings with model and prompt version: **done**. Sending `alert.created`: not done, Module 4
- [x] M3-08 Retry invalid output twice, then queue it for a person (`needs_review`)
- [ ] M3-09 Count rejected quotes: **done**, per job. Warning when the count rises: not done

- [x] Sarvam 105B as a second classifier behind the same checks, with fallback (`vigilvoice/sarvam.py`)
- [ ] Reduce its missed findings: a mixed Hindi and Kannada weapon threat came back empty in 2 of 10 repeats

## Test set

- [ ] M3-10 25 written as text: 15 concerning, 9 harmless, 1 with missing words (`backend/tests/data/detection_cases.json`). Not yet as calls to record
- [ ] M3-11 Write one script in Kannada, English and a mix, for T7
- [x] M3-12 Add calls where someone tells the system to ignore its instructions (as text)
- [ ] M3-13 Record them with people who have agreed
- [ ] M3-14 Expected categories written before running: **done**. Expected times: not done
- [x] M3-15 `backend/tests/test_detection_real.py` runs the set and reports results by category

## Demo pair

- [x] M3-16 A harmless call with the word "kill", which must raise no threat alert (as text)
- [x] M3-17 The witness line, which has no violent word and must raise an alert (as text)
- [ ] M3-18 First run: 5 times each, no change. Second run, 10 times each: the joke 10 of 10 unflagged; the witness line coercion in all 6 answers, but 4 requests got Google `503`. Ten unbroken answers not yet seen
