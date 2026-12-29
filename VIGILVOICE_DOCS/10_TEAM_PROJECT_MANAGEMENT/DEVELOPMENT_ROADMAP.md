# Development roadmap

*Specification: Section 12.*

| Stage | Build | Done when | Tasks |
|---|---|---|---|
| 1 | FastAPI, database, login, roles, audit log | T9 and T11 pass on empty screens | Below |
| 2 | Upload, transcription, transcript viewer, player | T1 and T3 pass | [Recorded audio tasks](../01_MODULE_1_RECORDED_AUDIO/DEVELOPMENT_TASKS.md) |
| 3 | Detection, quote check, severity | T2 and T7 pass | [AI detection tasks](../03_MODULE_3_AI_DETECTION/DEVELOPMENT_TASKS.md) |
| 4 | Alert queue, incident screen, live events | T8 passes | [Alert and incident tasks](../04_MODULE_4_ALERT_INCIDENT/DEVELOPMENT_TASKS.md), [Dashboard tasks](../05_MODULE_5_OFFICER_DASHBOARD/DEVELOPMENT_TASKS.md) |
| 5 | Browser call page, live transcription | T4, T5 and T6 pass | [Live monitoring tasks](../02_MODULE_2_LIVE_MONITORING/DEVELOPMENT_TASKS.md) |
| 6 | Dashboard, reports, administration | T9 passes with data | [Dashboard tasks](../05_MODULE_5_OFFICER_DASHBOARD/DEVELOPMENT_TASKS.md) |
| 7 | React Native app in place of the browser page | T4 and T10 pass on a device | [Mobile app tasks](../07_MOBILE_APPLICATION/DEVELOPMENT_TASKS.md) |

**After stage 4 there is a complete product to demonstrate.** Live audio carries the most risk, so it comes after the recorded path works. The app comes last because the brief does not require it.

The specification gives no dates. Add them once the hackathon schedule is known.

## Stage 1 tasks

- [ ] S1-01 Repository, development setup and automatic checks
- [ ] S1-02 PostgreSQL, Redis and object store running locally
- [ ] S1-03 Agree the schema changes in [Changes to settle first](../06_SHARED_BACKEND/DATABASE_SCHEMA.md#changes-to-settle-first), then write the first migration
- [ ] S1-04 Sign-in, one-time code, lockout, idle timeout and sign-out
- [ ] S1-05 A permission check for every role
- [ ] S1-06 Row-level security, tested without the API
- [ ] S1-07 Audit log, including refused access
- [ ] S1-08 Sample prisons, officers, inmates and contacts
- [ ] S1-09 One real request to each Gemini model, to confirm names and access

Do S1-09 on the first day. Everything else depends on those models working.

## If time runs short

Cut in this order:

1. React Native app. Keep the browser page
2. SIP phone line. Use two browsers
3. PDF export. Keep CSV
4. Administration screens. Use sample data

Never cut the call gate, the quote check, playback before a decision or the audit log. They are what makes the project trustworthy.

## Six minute demo

| Step | Time | Show |
|---|---|---|
| 1. The problem | 30 s | 50 phones at 8 hours each is 400 hours of audio a day |
| 2. Recorded call | 90 s | Upload a sample, jump to the flagged line, play it |
| 3. Context | 60 s | A harmless call with the word "kill" raises no threat alert. The witness line, with no violent word, does |
| 4. Live call | 90 s | Two teammates talk. Captions appear and an alert arrives |
| 5. Officer decision | 45 s | Try to close without listening. The system refuses. Listen, remark, close |
| 6. Trust | 45 s | Call the advocate and show that nothing is stored. Show the audit log and miss estimate |

- Rehearse step 3 many times, since it depends on the model.
- Time step 2 with the real file. If transcription is slow, upload a short clip and have a finished one ready.
- Record a backup video of the live call in case the venue network fails.
- Use only acted calls by people who have agreed to be recorded.
