# Recorded audio tasks

**Stage 2. Done when T1 and T3 pass.** Needs stage 1: database, login, roles and audit log.

## Backend

- [x] M1-01 `POST /v1/recordings` with type, size, authority and declaration checks (`tests/test_upload.py`)
- [ ] M1-02 Store the original with its SHA-256 and its own encryption key. *SHA-256 and read-only originals done; **no encryption yet***
- [ ] M1-03 Upload worker that takes jobs from the Redis Stream and confirms them after saving. *Done with the file queue; Redis code untested against a real server*
- [ ] M1-04 Malware scan, and ffmpeg conversion in an isolated container
- [ ] M1-05 Detect two-sided files and split the channels
- [x] M1-06 Split files, then join timestamps and speaker labels. *Parts are at most 235 s, not 25 minutes: longer inline requests got 503 every time on 29 Dec 2026 (G24)*
- [x] M1-07 Call the recorded-file model and save segments in one transaction (`gemini-transcribe-1`, `vigilvoice/gemini_file.py`)
- [ ] M1-08 Transcript, audio link and search endpoints, each limited to the officer's prison. *Transcript and audio (`GET /v1/recordings/{id}/audio`, with Range) done and audited; **search not built***
- [ ] M1-09 Queue detection for the whole call

- [x] Sarvam AI `saaras:v4` as a second provider (Batch API, word times and speakers), with fallback (`vigilvoice/sarvam.py`). *Synthetic speech only*

## Dashboard

- [ ] M1-10 Upload form with progress and clear errors
- [ ] M1-11 Transcript viewer: search, speakers, tap a line to hear it
- [ ] M1-12 Audio player: waveform, jump, speed, 10 seconds back, renewed links
- [ ] M1-13 Let an officer say which speaker is which

## Tests

- [ ] M1-14 T1 with a 12 minute recording
- [ ] M1-15 T3 with a Kannada word and an English word
- [x] M1-16 A renamed text file, a file over the limit and a damaged file are all refused cleanly
- [x] M1-17 Stopping the worker halfway and restarting it leaves no duplicate segments (`test_a_killed_worker_leaves_no_duplicates`)
- [x] M1-18 One real request to Gemini with acted Kannada speech, as early as possible. *Done with **synthetic** (text-to-speech) Kannada, Hindi and English, and a 4.7-minute file in 2 parts: `tests/test_gemini_file_real.py`. Not yet with human speakers*

Also built, outside the original list (29 Dec 2026): officer sign-in (migration 0009),
`POST /v1/recordings/{id}/reprocess` for a failed transcription (supervisors, migration
0010), and `python -m vigilvoice.cleanup` for files nothing uses.

**Real results, synthetic speech, 29 Dec 2026** (word similarity to the script; one worker pass,
conversion and storage included): English 0.985 (11.3 s audio, 5.7 s), Hindi 0.981
(9.6 s, 5.0 s), Kannada 0.976 (9.5 s, 4.5 s; no speaker labels returned); a 279.5 s
file in two parts, 16.1 s. These are not real-world accuracy figures.

**Module 1 is not complete:** encryption (M1-02), malware scan and isolation (M1-04),
two-sided files (M1-05), search (M1-08), the dashboard (M1-10 to M1-13) and tests with
human speakers (M1-14, M1-15) remain.
