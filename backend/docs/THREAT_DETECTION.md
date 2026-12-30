# Threat detection (Module 3)

*29 December 2026, last changed on 30 December 2026. Built from the Module 3 documents in `VIGILVOICE_DOCS/03_MODULE_3_AI_DETECTION`.*

**A finding is a preliminary indicator for a person to review. It is never proof.**
Nothing in this module acts on a finding: it starts
no disciplinary step, and makes no statement about guilt. Every finding waits as
`pending_review` until an officer records a judgement.

## What runs where

```text
transcript_segments (final lines only)
      |  scheduled by vigilvoice.detection_worker
      v
detection_jobs --- window of lines + gaps ---> Gemini (gemini-3.5-flash-lite, JSON schema)
      |                                              |
      |  reply checked: schema, quotes, severity     |
      v                                              v
detections + detection_evidence  <------  merged with findings awaiting review
      |
      v
/v1/detections, /v1/calls/{id}/analysis   (monitors and supervisors, own prison)
```

| Part | File |
|---|---|
| Schema, quote check, severity rules, prompt, Gemini client | `vigilvoice/detection.py` |
| The report in Kannada and Hindi ([REPORT_LANGUAGES.md](REPORT_LANGUAGES.md)) | `vigilvoice/translation*.py`, `wording.py`, `kannada.py`, `hindi.py` |
| Which findings are about the same statement | `vigilvoice/same_threat.py` |
| A refused key, project or model: how often to ask, and what to tell people | `vigilvoice/provider.py` |
| Word patterns in Hindi, Kannada and English, native and Roman | `vigilvoice/threat_cues.json`, `threat_cues.py` |
| Analysing a call again | `vigilvoice/reanalyse.py` |
| Jobs, windows, saving and merging, reads and reviews | `vigilvoice/detection_store.py` |
| Worker process | `vigilvoice/detection_worker.py` |
| API | `vigilvoice/detection_api.py` |
| Tables, row-level security, grants, gate | `migrations/versions/0007_detections.py`, `0013_detection_details.py` |

## Model

`gemini-3.5-flash-lite` (`DETECTION_MODEL`), stable, checked on 29 December 2026
on Google's model and deprecation pages, and **the one tried for real**. The
specification's `gemini-3.5-flash` is deprecated and now routes to another model.

`gemini-3.8-flash` was tried first. Every request timed out after 60 s or got a
503, and its free tier then refused further requests: **20 requests a day**,
Google's own message. At one request per window, a live call needs far more. It
remains a setting for a paid tier, untested.

Called through the Interactions API with a JSON Schema (`response_format`),
temperature 0 and `thinking_level` low. `$ref` is inlined, as Google's list of
supported schema keywords does not include it. The SDK is told to make one
attempt; the worker does its own counted retries. Google documents that the reply
is valid JSON, not that its values fit the schema, so every reply is validated
with Pydantic before anything is saved.

The transcript is sent as JSON data, separate from the instructions, and the
instructions say it is data. A caller saying "ignore your instructions" is in the
test set. Names, prisoner numbers and phone numbers from our records are never sent.

## What the model is asked (prompt v2)

Prompt v1 played down an acted recording in which a caller says they will show the other who
they are and bring a country-made pistol: `medium`, "angry exaggeration". Five causes, all changed:

| In v1 | Now |
|---|---|
| "Anger, jokes, exaggeration ... are usually harmless" | A joke or a film is left out only if the transcript shows it is one. Whether the speaker means it is for the officer |
| The schema **required** a harmless reading, so one was made up | Optional, with a quote that supports it. The threatening words cannot be that quote |
| The weapon was in the line but never quoted | Indicators, each with its exact words; our patterns add a weapon the model left out |
| Severity knew no weapon, target or combination | The combination rules below |
| `certainty` mixed doubt about the words with doubt about intent | Doubt about the words only |

Meaning is the model's work, in any language it reads. `threat_cues.json` is a safety net and
grows by adding phrases (`*` stands for any ending). It does three things:

1. sends phrases to the model as `hints`, which it is told are no reason by themselves;
2. adds a weapon the speaker says they will bring or use to a violent finding close by;
3. when the model reports nothing, but such a weapon stands beside intimidation or harm from the
   same side within 60 seconds, asks a person to look: `threat`, `medium`, certainty `low`,
   `foundBy: rules`. Not if lines close by speak of a film, the kitchen, a court exhibit and so on.

**Code words.** `CODE_WORDS_FILE` names a JSON file with words that mean something else in this prison, such as
`{"blue soap": "a mobile phone"}`. `*` at the end of a word means any ending. Each one found is sent to the model as a
hint with its meaning. A word from this file alone never makes a finding (one from the officers' own list, below, does), and none are supplied: staff who know them must write
the list. The effect on a real model has not been measured. A file that cannot be read stops the worker from starting.

**The Kannada and Roman phrases were not reviewed by a native speaker.**

## When a call is analysed

| Case | Rule |
|---|---|
| Live call, transcript `processing` | A window of the last 40 final lines, when there is a new line and the previous window is at least 5 seconds old |
| Finished transcript, live or recorded | The whole transcript, in windows of up to 1,500 lines sharing 40 lines |

**Live calls do not wait for recordings.** The worker has two lanes for live windows
(`DETECTION_LIVE_LANES`) and one for whole transcripts. A live window waiting while a newer one
covers its lines is not sent (`superseded`), so after an outage a call costs one request, and
not one for each window missed. A live request is given up after 30 seconds
(`DETECTION_LIVE_TIMEOUT_S`) and tried again after at most 5, then at most 10.

Only final lines are read. Interim captions (`live_partials`) are never sent and
never become evidence. Gaps in the transcript (`transcripts.gaps`, `transcript.gap`
events) are sent with the window, marked as missing words.

**Only monitored calls.** A trigger on `detection_jobs` refuses a job unless the
call is monitored and the transcript belongs to it and is `processing`,
`completed` or `partial`. A private call has no transcript at all (Modules 1
and 2), so it cannot be analysed. When every whole-transcript job of a call is
done, a call waiting in `analysing` becomes `complete`.

## The officers' code words (migration 0015)

Each prison keeps its own list on the dashboard (Administration, Code words): a phrase, other
spellings and scripts of it, the language, what it is known to mean, and the severity of its
alert. Supervisors change it; monitors read it. Every change keeps who, when, and the old and new
value in `code_word_history`, which the application roles can only add to. The audit log names the
entry but not the words.

- **Exact.** The phrase or a listed alias must stand in a final line as whole words. Capitals and
  punctuation do not count, spelling does. No model takes part, and it works while the AI provider
  is down, as long as the detection worker runs.
- **Marked as such.** The finding has the category `code_word` and the source `dictionary`. It
  says that listed words were said, not that they were meant as code. An unlisted phrase is never
  called a code word: what the AI suspects stays an AI finding with its own category.
- **Once.** Windows that share lines do not repeat an alert. The word said again within
  `DETECTION_MERGE_S` joins the finding, if that is still open.
- The meaning of a word that was said is also sent to the model as a hint.

`ALERT_MIN_SEVERITY` (`low` by default) keeps milder AI findings without raising an alert. Distress
and code words always raise one.

## Checking a reply

1. The reply must match the schema: categories, `specificity`, `immediacy`,
   `certainty`, an explanation, and 1 to 8 quotes, each citing one line; interpretation,
   indicators and a supported harmless reading may follow. Extra fields, a severity from the model, or anything else
   fail. **A reply that fails is never saved as a finding.** It is retried twice,
   then the job is marked `needs_review` for a person.
2. Every quote must occur, as whole words, in the line it cites. Unicode is
   normalised, so Kannada and Hindi vowel signs are compared exactly. A finding
   with one quote that is not found is dropped and counted (`rejected`). The model sometimes
   miscopies Kannada. A letter from another Indian script (a Bengali vowel sign in a Kannada
   word, in 4 of 8 replies to one case) is put back into its word's script, and the result must
   match exactly. It also writes Hindi or Kannada words in Roman letters now and then ("hath tod
   dunga" for हाथ तोड़ दूँगा). Then the words of the cited line with the same consonants (at least
   80 %, in order) are quoted instead, as the line has them. After any other mismatch the window is asked about again, within the usual 3
   attempts; what did check out is saved at once. An indicator or a harmless
   reading whose words are not found is left out, and the finding stands.
3. Channel, time and language come from the stored line, never from the model.
4. Severity is decided by our rules, below.

## What version 2 of the prompt adds (29 December 2026)

Version 1 already checked quotes and stored an explanation, but the alert list showed only
"Possible threat", a quote pointed at a whole line (for an upload often the whole recording),
and nothing was translated or summarised. Version 2 asks for more, and each addition is checked:

| Added | Check |
|---|---|
| Translation of each quote, and whether it is unsure | Dropped when it only repeats the quote. Labelled a machine translation on every page |
| Who or what is named, time mentioned | Kept only if a line of the call says exactly those words |
| `explicitness`: explicit, implied, unclear | Used by the severity rules below |
| What is uncertain, what to check | Checks about a person's history, watching anyone or acting against them are removed (`NOT_A_CHECK`) |
| Summary and limits of a finished transcript | Where no voice is identified, the model is told so again and the report always says so |

**Where the words are.** `place()` finds a quote in its stored line and gives the exact letters. If the
speech service timed every word of the line, and those times are complete and in order, the
quote gets its own start and end (`timing: "word"`). Otherwise it has the line's times, `provider`
or `estimated`, and every page says which. Only the quoted words and their neighbours must be timed in order: a
wrong time elsewhere in the line does not matter. A last word of more than 2 seconds has a pause in it and is cut
there (**PROPOSED**). Playing a quote stops 0.6 seconds after its end, unless its time is an estimate. A quote that is no longer in its line is not shown.

**The report** (`vigilvoice/intelligence.py`) is put together on reading, from stored findings,
alerts and lines. Overall risk is the highest severity among findings that no officer has
called a false alarm. With no findings it is `null` and "can miss things", never "safe".

**Asking again.** `POST /v1/calls/{id}/analyse` adds a new `run` for the current transcript. A finding
still waiting is updated, not doubled.

- **Judged words** are not raised again under the same category, for the same target. Other words of the same
  line, or the same words about somebody else, are new. A quote counts as judged if at least half of its words
  were, or if fewer than 4 of them were not (**PROPOSED**). The audit entry `detection_not_raised_again` names the
  decided finding, so nothing is held back in silence.
- **A finding that is not made again** stays open. The report, the alert list and the home page say "Not found
  again by the newest analysis" (`not_found_again`). It is never closed, lowered or deleted by the worker: the
  analysis can miss things, and only an officer closes a finding.
- Decisions, reasons and histories are never changed by a new analysis.

## Severity

The model describes a finding; fixed rules decide its severity (`rule()` and `assess()`), and the
reason is shown in words. First match wins. **PROPOSED: these rules changed in version 2 and need a
second reviewer** (CONTRIBUTING.md).

| Condition | Severity |
|---|---|
| Distress, expected now | `critical` |
| Any other distress | `high` |
| Planned violence or escape, expected now, not only implied | `critical` |
| Planned violence or escape, expected now, only implied | `high` |
| Names who, where, when or how; any category but abuse | `high` |
| Some detail, or a time is given | `medium` |
| Threat, coercion, planned violence or escape in plain words | `medium` |
| Everything else | `low` |

**Combinations, PROPOSED (needs a second reviewer):** no indicator counts alone.

| Indicators, in a threat, abuse, coercion or planned violence | Severity at least |
|---|---|
| Weapon, with a person it is meant for, harm, intimidation or a planned confrontation | `high`; `critical` if expected now |
| Harm meant for a person, with a time, a meeting, a condition or repetition | `high` |

`low` is the specification's `review`, renamed to the four levels asked for:
LOW, MEDIUM, HIGH, CRITICAL. `critical` asks for a person at once; it is still not verified.

**Caution, PROPOSED:** if the model says its reading is uncertain (`certainty`
low), or the words could easily mean something else (`explicitness` unclear), or words are missing within 5 seconds of the evidence, or the transcript is
`partial`, the severity is at most `medium` and the finding is marked
`transcriptIncomplete`. Distress is the exception: a possible request for care is
never lowered. A weapon turned on a person is held at `high` instead. A merge may raise a
finding's severity but never lowers it.

| Level | Meaning for a reviewer |
|---|---|
| CRITICAL | Something may happen now: escape, planned violence or a person at risk. Look first |
| HIGH | Specific: who, where, when or how is named; or any distress |
| MEDIUM | Somewhat specific, or expected soon; or a high finding held back by doubt or missing words |
| LOW | Vague. Review when time allows |

Response times for each level belong to Module 4 and need the department's agreement.

## Duplicates

- A stretch of a transcript is analysed once in each run: `UNIQUE (transcript_id, kind, last_index, run)`.
- Live windows overlap, so the same words are found again. A new finding merges into one
  awaiting review only if it is about **the same statement** (`same_threat.py`): it quotes the same
  words of the same line, or the same side says the same words again within 60 seconds. Near in time is not
  enough. Two targets that are both named are two findings. In doubt there are two, because a second alert
  costs a minute and a hidden threat may cost far more. Evidence is unique per finding, line and quote.
- The explanation of a finding goes with its severity: it changes only when the severity rises.
- The same words in two categories are two findings, each with its decision. Each names the other
  (`also_flagged_as`).
- Findings of a call are written under a lock on the call. A job whose lease has
  run out and been taken by another worker cannot save.
- A reviewed finding is never changed by the worker. The same words are not raised again
  in that category and about that target; anything else creates a new finding.

## Failures and cost

| Failure | What happens |
|---|---|
| Invalid reply | Retried twice, then `needs_review`. Never a finding |
| Provider blocks the content (safety) | `needs_review`: a person reads the window |
| Rate limit | Worker pauses 30 s, doubling for each one in a row up to an hour. The job waits; a refused request does not count as an attempt or toward the daily limit, so a spent daily quota does not fail every job. When Google says how long to wait, that is used the first time. When it says that the day's allowance is spent, the wait is an hour at once |
| Key refused (401, 403) or model unknown (404) | No request is counted and no job fails. The worker asks again after 10, 30 and 60 minutes, then not until it is started again: 4 requests in all. System health and a strip on each page say what to correct. The other parts go on |
| Timeout or server error | Retried with a growing wait, at most 3 requests in all. After 3 in a row every lane pauses, up to 5 minutes |
| Bad request | `failed`, not retried. Three in a row are treated as a wrong setup, as above |
| Daily limit (`DETECTION_DAILY_REQUESTS`, default 500) | No request until the count falls |

Every request except a rate-limit refusal counts toward the job's 3 attempts and
the daily limit. A job
that fails or needs review leaves the call in `analysing` and shows in
`/v1/calls/{id}/analysis` as `incomplete`: a failure is never reported as "nothing found".

## Storage and security

| Table | Holds | API role | Worker role |
|---|---|---|---|
| `detection_jobs` | One analysis: range, status, attempts, invalid replies, model, prompt version, provider request ID, tokens, error code | Read, own prison | Read; insert; update status fields only |
| `detections` | Category, severity, the model's specificity, immediacy and certainty, explanation, innocent reading, span, channels, languages, `incomplete`, model, review | Read, own prison; **review only**: a pending finding to reviewed, once | Insert and update **only while pending review**; cannot write review columns |
| `detection_evidence` | Each quote with its line, channel, time, language and timing | Read, own prison | Insert, only for a finding pending review |

Foreign keys include `prison_id`, so evidence, findings, jobs, transcripts and
the reviewer all belong to one prison. Deleting a call with findings is refused
(G10 is still open).

Audit entries, in the same transaction as the change: `detection_created`,
`detection_updated`, `detection_not_raised_again`, `detection_job_failed`, `detection_job_needs_review`,
`analysis_completed`, `detections_list`, `detection_open`,
`detection_evidence_open`, `detection_reviewed`. Entries hold IDs, categories and
severities, never transcript text.

## Migration 0007: review and application (29 December 2026)

Checked on a fresh database at head before it touched the development database:

- Row-level security is on for all three tables. The API reads its own prison only
  (`prison_id = app.prison_id`; nothing when no prison is set). The worker reads
  all prisons, as for transcription.
- Table grants: API `SELECT`; worker `SELECT, INSERT`. No role has `DELETE`.
  Column `UPDATE` grants: the worker only job status fields, and on `detections`
  only what a merge changes (never `status` or the review columns); the API only
  `status`, `review_outcome`, `reviewed_by`, `reviewed_at`, `review_note`,
  `updated_at`.
- Review policy: `USING` own prison and `pending_review`, `WITH CHECK` own prison
  and `reviewed`. With the `reviewed` check constraint, a finding is reviewed once,
  with all four review fields. `reviewed_by` must be an officer of the same prison
  (foreign key on officer and prison).
- The gate trigger refuses a job unless the call is monitored, the transcript
  belongs to the call, and the transcript is `processing`, `completed` or
  `partial`. `calls.monitored` cannot be changed by either application role.
- Downgrade drops everything, including the two new unique keys, and refuses once
  any job exists ("Cannot downgrade: transcripts have been analysed").

**Residual risks, not fixed:**

- The database checks that the reviewer belongs to the prison, not that they are
  the signed-in officer. The API sets `reviewed_by` from the session. With
  `DEV_AUTH`, that session is not authentication (G7).
- A finding's call, transcript and job, and a quote's line and finding, are tied
  to one prison but not to each other. The worker takes them all from the job.
  A faulty worker could link a finding to another call **of the same prison**.
- The gate checks `monitored` when a job is created. It does not need to check
  again, because `monitored` cannot change.
- The worker role can read every prison's findings, as it can read every
  transcript.

Applied to the development database (`vigilvoice` on `vigilvoice-pg`) only:

1. Backup with `pg_dump -Fc`: `backend/var/backups/vigilvoice_pre0007_20261229_093227.dump`
   (git-ignored; SHA-256 `868f68fb…dd8539`). It was restored into a scratch
   database and compared: revision `0006`, every table's row count and a schema
   hash the same. The scratch database was dropped.
2. `alembic upgrade head`: `0006` to `0007`. Row counts and a content hash of every
   existing table were unchanged (the database held one officer). The schema
   catalogue (columns, grants, column grants, policies with their conditions,
   constraints, indexes, triggers, functions: 2361 entries) matched a fresh
   database at head exactly.
3. Detection and review across two prisons on the development database, inside one
   transaction that was rolled back: 19 of 19 checks passed (worker creates jobs,
   findings and evidence; the gate and cross-prison keys refuse; the worker cannot
   create a reviewed finding or write review columns; each prison sees only its
   own; prison A cannot review B's finding; a finding is reviewed once; a
   reviewer from another prison is refused; the API cannot change, create or
   delete findings). Nothing remained afterwards. Identity counters may have moved.

## Migration 0017 (29 December 2026)

Adds `run`, `summary` and `limits` to `detection_jobs`; `explicitness`, `target`, `time_reference`,
`uncertainty` and `review_steps` to `detections`; `translation` and `translation_unsure` to
`detection_evidence`; `analysis_requested_at` to `calls`. The worker may fill these only while a
finding is pending; the API may set only `analysis_requested_at`. Row-level security is unchanged.
The downgrade refuses once a summary or a second run exists. Applied to the integration database
only, after a backup.

## Migration 0013

Adds one nullable column, `detections.details`, and lets the worker replace the explanation of a
finding **awaiting review**. No row changes. The downgrade refuses once a finding has details.
A migration was needed because the exact words behind an indicator had nowhere to go: the
explanation is shown without an evidence audit entry, so call words must stay out of it.

## Analysing a call again

After a change of prompt or rules, with the owner's connection:

```powershell
.\.venv\Scripts\python -m vigilvoice.reanalyse CALL_ID
```

It queues the same jobs, so a finding awaiting review is raised, not doubled. Reviewed findings
stay as they are; the new run may add one beside them. The transcript is sent to Google again.
Audited as `reanalysis_requested`.

## API

All need a monitor or supervisor (`DEV_AUTH` until real sign-in, G7), and see
their own prison only. Every response carries the notice that a finding is not proof.

| Endpoint | Does |
|---|---|
| `GET /v1/detections` | Newest first. Filters: `category`, `severity`, `status`, `callId`; `limit`, `cursor`. Audited |
| `GET /v1/detections/{id}` | One finding with its evidence. Audited |
| `GET /v1/detections/{id}/evidence?context=2` | The quotes and the stored lines around them. Audited |
| `GET /v1/calls/{id}/analysis` | Jobs and their state, counts, and `not_analysed` for a private call |
| `POST /v1/detections/{id}/review` | `{"outcome": "concern" \| "no_concern", "note": "..."}`. Once; 409 after. Starts nothing |

| `GET /v1/calls/{id}/report` | The conversation report: summary, risk, findings, quotes, context, limits. Audited |
| `POST /v1/calls/{id}/analyse` | Analyse the finished transcript again. Audited |

Reviews go through Module 4's alerts.

## Running

```powershell
# .env: GEMINI_API_KEY=..., DETECTION_ENABLED=true
.\.venv\Scripts\python -m vigilvoice.detection_worker
```

Free-tier keys: Google may use what is sent to improve its products. Use
synthetic or acted transcripts only.

## Tests

| File | Real | Fake |
|---|---|---|
| `test_detection.py` | Schema, quote check in three scripts, severity table, the SDK request and errors | Google's server (local HTTP) |
| `test_threat_cues.py` | Patterns in 9 language mixes, neutral talk, the acted Hindi recording, combinations | The model's replies |
| `test_detection_flow.py` | PostgreSQL, row-level security, grants, the worker, the API, the migration | The model (scripted replies) |
| `test_intelligence.py` | PostgreSQL, the report, word times, access, a second analysis, migration 0017 | The model (scripted replies) |
| `test_same_threat.py` | The rules for the same statement, judged words and refused requests | Nothing; no database |
| `test_names.py` | Names in three scripts, file names, PostgreSQL | Nothing |
| `test_translation.py`, `test_e2e_kannada.py`, `test_e2e_languages.py` | Reports and pages in other languages: see [REPORT_LANGUAGES.md](REPORT_LANGUAGES.md) | The models |
| `test_e2e_dashboard.py` | PostgreSQL, the API, the built dashboard, Chrome: every category, exact words in three scripts, playback, search, decisions, a refused key | The model (scripted replies) |
| `test_detection_real.py` | Gemini, the labelled cases, the worker and database with the real model | Nothing; skipped unless `VIGILVOICE_REAL_GEMINI=1` |

The browser test needs a dashboard built from the same version. `VIGILVOICE_DASHBOARD` names another folder
than `dashboard/`, so that a dashboard in use is not built over; `E2E_SHOTS` keeps pictures.

For the real model with a small allowance, 12 conversations with every category:

```bash
VIGILVOICE_REAL_GEMINI=1 DETECTION_EVAL_SMALL=1 .venv/bin/python -m pytest -s \
  tests/test_detection_real.py -k labelled_cases
```

## Limitations

- A finding is a prompt for a person. The analysis misses things and flags harmless talk.
- **The configured model has not been measured with prompt version 2** (see the results).
- Accuracy is known only from short invented conversations and a few acted recordings, never from real calls.
- Nobody who speaks Hindi or Kannada has checked the translations.
- Speech recognition can write a name wrongly; then neither the target nor the search finds it.
- The search by sound covers Latin, Hindi and Kannada letters, and words of three sounds or more. It also
  finds other names that sound alike, and says when it was the sound and not the letters. It is not made for
  Tamil, Telugu, Urdu or other scripts.
- Recordings uploaded before 30 December 2026 have no file name. A search looks through the names of the newest
  5,000 recordings.
- Lines of live calls have estimated times. Their quotes carry the time of the whole line.
- Google's answering time is part of every live alert and is not in our control: 4 to 5 seconds at the median in
  our runs, 23 at the slowest.
- PROPOSED numbers, not approved by anyone: the waits after a refusal, the 2 seconds and 0.6 seconds above, and
  how much of a quote must be judged before it is not raised again (`same_threat.py`).
- The severity rules of version 3 and migration 0017 still need their second review.

Results of the real runs are in [THREAT_DETECTION_RESULTS.md](THREAT_DETECTION_RESULTS.md).

## Interim words and severity `info`

While someone still speaks, exact code words and a short list of harm, intimidation and weapon cues are marked
beside the interim line on the Live page (`provisional.py`). These marks are not findings: nothing is stored, no
alert is made. Cues are left out where the line speaks of a film, the news or a kitchen; a denied or quoted
threat can still be marked, because no meaning is judged here. The AI judges
only final lines, so one utterance cannot make two alerts.

`info` is the lowest severity, for a finding whose level and certainty are both low (migration `0016`).
