# Recorded audio tasks

**Stage 2. Done when T1 and T3 pass.** Needs stage 1: database, login, roles and audit log.

## Backend

- [ ] M1-01 `POST /v1/recordings` with type, size, authority and declaration checks
- [ ] M1-02 Store the original with its SHA-256 and its own encryption key
- [ ] M1-03 Upload worker that takes jobs from the Redis Stream and confirms them after saving
- [ ] M1-04 Malware scan, and ffmpeg conversion in an isolated container
- [ ] M1-05 Detect two-sided files and split the channels
- [ ] M1-06 Split files over 25 minutes, then join timestamps and speaker labels
- [ ] M1-07 Call the recorded-file model and save segments in one transaction
- [ ] M1-08 Transcript, audio link and search endpoints, each limited to the officer's prison
- [ ] M1-09 Queue detection for the whole call

## Dashboard

- [ ] M1-10 Upload form with progress and clear errors
- [ ] M1-11 Transcript viewer: search, speakers, tap a line to hear it
- [ ] M1-12 Audio player: waveform, jump, speed, 10 seconds back, renewed links
- [ ] M1-13 Let an officer say which speaker is which

## Tests

- [ ] M1-14 T1 with a 12 minute recording
- [ ] M1-15 T3 with a Kannada word and an English word
- [ ] M1-16 A renamed text file, a file over the limit and a damaged file are all refused cleanly
- [ ] M1-17 Stopping the worker halfway and restarting it leaves no duplicate segments
- [ ] M1-18 One real request to Gemini with acted Kannada speech, as early as possible

M1-18 matters most. Nothing has yet been tested against the real API.
