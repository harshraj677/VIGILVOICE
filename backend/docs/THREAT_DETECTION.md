# Threat detection (Module 3)

*29 December 2026. Built from the Module 3 documents in `VIGILVOICE_DOCS/03_MODULE_3_AI_DETECTION`.*

**A finding is a preliminary indicator for a person to review. It is never proof.**
Nothing in this module acts on a finding: it raises no alert (Module 4), starts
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
| Jobs, windows, saving and merging, reads and reviews | `vigilvoice/detection_store.py` |
| Worker process | `vigilvoice/detection_worker.py` |
| API | `vigilvoice/detection_api.py` |
| Tables, row-level security, grants, gate | `migrations/versions/0007_detections.py` |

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

## When a call is analysed

| Case | Rule |
|---|---|
| Live call, transcript `processing` | A window of the last 40 final lines, when there is a new line and the previous window is at least 5 seconds old |
| Finished transcript, live or recorded | The whole transcript, in windows of up to 1,500 lines sharing 40 lines |

Only final lines are read. Interim captions (`live_partials`) are never sent and
never become evidence. Gaps in the transcript (`transcripts.gaps`, `transcript.gap`
events) are sent with the window, marked as missing words.

**Only monitored calls.** A trigger on `detection_jobs` refuses a job unless the
call is monitored and the transcript belongs to it and is `processing`,
`completed` or `partial`. A private call has no transcript at all (Modules 1
and 2), so it cannot be analysed. When every whole-transcript job of a call is
done, a call waiting in `analysing` becomes `complete`.

## Checking a reply

1. The reply must match the schema: categories, `specificity`, `immediacy`,
   `certainty`, an explanation, an innocent reading, and 1 to 5 quotes, each
   citing one line. Extra fields, a severity from the model, or anything else
   fail. **A reply that fails is never saved as a finding.** It is retried twice,
   then the job is marked `needs_review` for a person.
2. Every quote must occur, as whole words, in the line it cites. Unicode is
   normalised, so Kannada and Hindi vowel signs are compared exactly. A finding
   with one quote that is not found is dropped and counted (`rejected`).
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
or `estimated`, and every page says which. A quote that is no longer in its line is not shown.

**The report** (`vigilvoice/intelligence.py`) is put together on reading, from stored findings,
alerts and lines. Overall risk is the highest severity among findings that no officer has
called a false alarm. With no findings it is `null` and "can miss things", never "safe".

**Asking again.** `POST /v1/calls/{id}/analyse` adds a new `run` for the current transcript. A finding
still waiting is updated, not doubled. Words that an officer has already judged are not
raised again under the same category.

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

`low` is the specification's `review`, renamed to the four levels asked for:
LOW, MEDIUM, HIGH, CRITICAL. `critical` asks for a person at once; it is still not verified.

**Caution, PROPOSED:** if the model says its reading is uncertain (`certainty`
low), or the words could easily mean something else (`explicitness` unclear), or words are missing within 5 seconds of the evidence, or the transcript is
`partial`, the severity is at most `medium` and the finding is marked
`transcriptIncomplete`. Distress is the exception: a possible request for care is
never lowered. Severity is never raised by these rules, and a merge may raise a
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
- Live windows overlap, so the same words are found again. A new finding merges
  into one awaiting review with the same category, within 60 seconds, instead of
  creating another. Evidence is unique per finding, line and quote.
- Findings of a call are written under a lock on the call. A job whose lease has
  run out and been taken by another worker cannot save.
- A reviewed finding is never changed by the worker. The same words are not raised again
  in that category; other words, or another category, create a new finding.

## Failures and cost

| Failure | What happens |
|---|---|
| Invalid reply | Retried twice, then `needs_review`. Never a finding |
| Provider blocks the content (safety) | `needs_review`: a person reads the window |
| Rate limit | Worker pauses 30 s, doubling for each one in a row up to an hour. The job waits; a refused request does not count as an attempt or toward the daily limit, so a spent daily quota does not fail every job. When Google says that the day's allowance is spent, the wait is an hour at once |
| Invalid key or permission | Worker pauses 10 minutes; job retried, then `failed` |
| Timeout or server error | Retried with a growing wait, at most 3 requests in all |
| Bad request | `failed`, not retried |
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
`detection_updated`, `detection_job_failed`, `detection_job_needs_review`,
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

## Migration 0014 (29 December 2026)

Adds `run`, `summary` and `limits` to `detection_jobs`; `explicitness`, `target`, `time_reference`,
`uncertainty` and `review_steps` to `detections`; `translation` and `translation_unsure` to
`detection_evidence`; `analysis_requested_at` to `calls`. The worker may fill these only while a
finding is pending; the API may set only `analysis_requested_at`. Row-level security is unchanged.
The downgrade refuses once a summary or a second run exists. Applied to the integration database
only, after a backup.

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
| `test_detection_flow.py` | PostgreSQL, row-level security, grants, the worker, the API, the migration | The model (scripted replies) |
| `test_intelligence.py` | PostgreSQL, the report, word times, access, a second analysis, migration 0014 | The model (scripted replies) |
| `test_detection_real.py` | Gemini, the labelled cases, the worker and database with the real model | Nothing; skipped unless `VIGILVOICE_REAL_GEMINI=1` |

Results of the real runs are in [THREAT_DETECTION_RESULTS.md](THREAT_DETECTION_RESULTS.md).
