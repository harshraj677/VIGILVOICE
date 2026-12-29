# Transcript storage design (Module 1)

**Status: APPROVED and implemented on 29 December 2026, except the Gemini client.** Read [Implementation decisions](#implementation-decisions) first: where it differs from the sections below, it is correct. The rest is the design as approved, and the migration and code now take priority over its listings.

Labels: **FOUND** is in the code or database now. **PROVIDER** comes from Google's
documentation, never tried. **ASSUMPTION** is unverified. **OPEN** needs a decision
([section 10](#10-open-decisions)).

## Implementation decisions

Code: `migrations/versions/0003_transcripts.py`, `vigilvoice/transcripts.py`,
`assembly.py`, `read_api.py`, `upload_worker.py`. Tests: `tests/test_transcripts.py`.

### Changes to the schema

| Change | Reason |
|---|---|
| `transcripts.failures`, `next_attempt_at` | Errors before any part exists also need a count and a wait |
| `transcription_parts.sent_at` (one time per request) | The daily limit needs to know when audio was sent |
| Check names follow `<table>_<rule>_check` | Stable names, unlike migration 0001 |

### Answers to the open decisions

The proposed answers were used. The daily limit is **120 minutes in any 24
hours** (`DAILY_AUDIO_MINUTES`), chosen at implementation and not agreed by the
team. No endpoint reprocesses a call.

### Worker

- With no transcriber connected, it still checks and converts each recording
  once, so a damaged file is reported, then exits with code 1. It no longer
  repeats every 10 seconds.
- Missing ffmpeg, or a refused key, billing or model: it stops at once, exit
  code 1. A refused request gives its attempt back. It still counts towards the
  daily limit.
- A rate limit pauses the whole worker for the given time, at least 30 s.
- Any other error from the transcriber counts as a failed attempt on that part.
  Logs hold the error type only.
- Other unexpected errors are counted on the run. After 5, the transcript and
  call fail with `processing_error`.
- A part is claimed under a database lock, and only the holder of that attempt
  may save its result.

### Building segments (all numbers untested on real speech)

- Where parts overlap, the earlier part gives the words up to the middle of the
  overlap and the later one the rest.
- Speakers are matched across parts by identical words in the overlap. Unmatched
  labels become new speakers, so one person may appear twice.
- A new segment starts on a change of speaker or part, a pause over 1 s, or at
  15 s.

### API

- `status` returns `waitingToRetry` instead of part counts. It does not say when
  the daily limit is holding work back.
- Time ranges include segments that touch either end.
- A version that exists but is unfinished gives `No transcript yet`.

### Known limits

- A recording that fails its file checks during a run leaves that transcript
  `pending`, while the call is `failed`.
- A call whose transcript failed for good cannot be redone until reprocessing
  exists.
- With Redis (untested) a waiting job is delivered again only after an hour.

## 1. Existing architecture

### What happens to an upload now (FOUND)

1. The API stores the original and creates a `calls` row (`queued`).
2. A job holding only the call ID goes to the queue (files; Redis untested).
3. The worker sets `transcribing`, checks the hash, converts to 16 kHz mono WAV
   and splits files over 235 s at a pause, with 5 s overlap (G24, below).
4. `Transcriber.transcribe(wav)` returns `Word(text, start_ms, end_ms, speaker)`.
   With `GEMINI_FILE_ENABLED=true` and a key this is `GeminiFileTranscriber`
   (`gemini-transcribe-1`, `vigilvoice/gemini_file.py`); otherwise
   `PendingTranscriber`, and the call goes back to `queued`.

### What the design has to deal with (FOUND)

| Finding | Effect on this design |
|---|---|
| No table holds transcripts, segments, attempts or results | All new |
| A blocked call is retried every 10 s with no limit. Nothing counts attempts | With a paid API this must change first |
| An unexpected error leaves the call `transcribing` and the job in the queue, retried every 10 s | Same |
| Two workers can process one call. Only the file queue's one-worker rule prevents it | Needs a database claim |
| Uploading again with the same key moves any `failed` call to `queued` | Must not reset the paid attempt budget |
| A confirmed separate call with identical audio is a new call | It would be transcribed and billed again |
| Stereo is mixed to mono | Channel is always `unknown` |
| The worker can read `calls` and update `status`, `failure_reason`, `failed_at` only | Needs new grants on new tables only |
| `calls` has RLS. It has no unique `(id, prison_id)` | Migration 0003 adds it, for foreign keys |
| `Word` has no language field | The interface must grow |
| The API has one dependency, `require_uploader` | Reading needs its own |

The specification has one `segments` table with `channel`, `lang`, `asr_model`
and a search column. This design splits it into a transcript and its segments,
and keeps those features.

### What Gemini provides (PROVIDER)

Read on 29 December 2026 from the
[transcription guide](https://aistudio.google.com/docs/transcribe),
[model page](https://aistudio.google.com/docs/models/gemini-transcribe-1) and
[deprecations](https://aistudio.google.com/docs/deprecations).

| Topic | Documentation says |
|---|---|
| Model | `gemini-transcribe-1`, stable. The older `gemini-3.5-transcribe` in `TRANSCRIPTION.md` is replaced |
| Result | Text, and in verbatim mode `word_info` annotations with `speaker` (such as `spk:0`), `language_code`, and offsets when word timestamps are asked for |
| Segments | None described |
| Confidence | Not stated |
| File-level language | Not stated |
| Languages | Includes `kn-IN`, `hi-IN`, `en-IN`, with code-switching |
| Length | 8 hours; **15 minutes with speaker separation**, as documented. Measured 29 Dec 2026 with inline audio: 2 and 4 minute parts worked; 5.5, 7 and 14 minute parts got 503 "high demand" every time (WAV and FLAC), while small requests between them worked. So parts are at most 235 s (G24) |
| Silence or no speech | Output not stated |
| Errors, finish reasons, rate limits | Not stated on the pages read |
| Deduplication, billing of failed requests | Not stated |
| Price | Paid tier about US$0.0032 a minute. Free tier: data **is** used to improve products |

The exact JSON field names and the `"0.100s"` offset format were read from a
summary of part of the guide. **Confirm them with one real request (M1-18)
before writing the parser.**

## 2. Proposed schema

Two tables as asked, plus `transcription_parts`. A long file is several paid
requests, and each needs its own attempts and saved result, so that one failure
does not pay for the others again.

### Changes to the suggested fields

| Suggestion | Change | Why |
|---|---|---|
| `detected_language` | `detected_languages text[]` | Calls mix languages. Built by us from word labels |
| `transcription_status` | `status` | The table already says what it is |
| `full_text` | Kept, built from the segments | Overlaps make the joined provider text repeat words |
| `confidence` | Kept, nullable, **always null with Gemini**. Removing it is reasonable | Not documented |
| `speaker_label` | Plus `provider_speaker` and `part_index` | Labels restart in every request |
| Errors | `error_code` only, a short code | Error messages can quote content |
| Added | `prison_id`, `version`, `is_current`, `gaps`, `audio_duration_ms`, `lang`, `channel`, `words` | RLS, reprocessing, checks and Module 3 |

### Where each value comes from

| Provider returns | Application creates |
|---|---|
| Word text | Segments, their index and boundaries |
| Word offsets within one part | `start_ms`, `end_ms` in the whole recording |
| `speaker`, as `provider_speaker` | `speaker_label` after matching across overlaps |
| `language_code` | Segment `lang`, transcript `detected_languages` |
| Response `id`, if present | All IDs, times, status, versions, attempts, `full_text` |

`model_name` and `provider` are what we requested.

### SQL

```sql
ALTER TABLE calls ADD CONSTRAINT calls_id_prison_id_key UNIQUE (id, prison_id);

CREATE TABLE transcripts (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  call_id uuid NOT NULL,
  prison_id text NOT NULL,
  version int NOT NULL CHECK (version >= 1),
  is_current boolean NOT NULL DEFAULT false,
  status text NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending','processing','completed','partial','failed')),
  provider text NOT NULL,
  model_name text NOT NULL,
  audio_duration_ms int CHECK (audio_duration_ms > 0),
  full_text text,
  detected_languages text[] NOT NULL DEFAULT '{}',
  gaps jsonb NOT NULL DEFAULT '[]',  -- untranscribed time ranges
  error_code text,
  processing_started_at timestamptz,
  completed_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT transcripts_call_fkey FOREIGN KEY (call_id, prison_id)
    REFERENCES calls (id, prison_id) ON DELETE CASCADE,
  CONSTRAINT transcripts_call_version_key UNIQUE (call_id, version),
  CONSTRAINT transcripts_id_prison_key UNIQUE (id, prison_id),
  CONSTRAINT transcripts_current_check
    CHECK (NOT is_current OR status IN ('completed','partial')),
  CONSTRAINT transcripts_text_check
    CHECK ((status IN ('completed','partial')) = (full_text IS NOT NULL)),
  CONSTRAINT transcripts_done_check
    CHECK ((status IN ('completed','partial','failed')) = (completed_at IS NOT NULL)),
  CONSTRAINT transcripts_error_check
    CHECK (status <> 'failed' OR error_code IS NOT NULL));

-- One result is shown, and one run is in progress, for each call.
CREATE UNIQUE INDEX transcripts_current_key ON transcripts (call_id) WHERE is_current;
CREATE UNIQUE INDEX transcripts_open_key ON transcripts (call_id)
  WHERE status IN ('pending','processing');

CREATE TABLE transcript_segments (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  transcript_id uuid NOT NULL,
  prison_id text NOT NULL,
  segment_index int NOT NULL CHECK (segment_index >= 0),
  start_time_ms int NOT NULL CHECK (start_time_ms >= 0),
  end_time_ms int NOT NULL,
  text text NOT NULL CHECK (btrim(text) <> ''),
  lang text,
  channel text NOT NULL DEFAULT 'unknown'
    CHECK (channel IN ('inmate','outside','unknown')),
  speaker_label text,
  provider_speaker text,
  part_index int NOT NULL CHECK (part_index >= 0),
  confidence real CHECK (confidence BETWEEN 0 AND 1),
  words jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED,
  CONSTRAINT transcript_segments_order_check CHECK (end_time_ms >= start_time_ms),
  CONSTRAINT transcript_segments_index_key UNIQUE (transcript_id, segment_index),
  CONSTRAINT transcript_segments_transcript_fkey FOREIGN KEY (transcript_id, prison_id)
    REFERENCES transcripts (id, prison_id) ON DELETE CASCADE);
CREATE INDEX transcript_segments_time_idx
  ON transcript_segments (transcript_id, start_time_ms);
CREATE INDEX transcript_segments_tsv_idx ON transcript_segments USING gin (tsv);

CREATE TABLE transcription_parts (
  transcript_id uuid NOT NULL REFERENCES transcripts ON DELETE CASCADE,
  part_index int NOT NULL CHECK (part_index >= 0),
  start_time_ms int NOT NULL CHECK (start_time_ms >= 0),
  end_time_ms int NOT NULL,
  status text NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending','sending','done','failed')),
  attempts int NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  next_attempt_at timestamptz NOT NULL DEFAULT now(),
  lease_until timestamptz,
  provider_request_id text,
  response jsonb,  -- transcript content; cleared once segments are saved
  error_code text,
  PRIMARY KEY (transcript_id, part_index),
  CONSTRAINT transcription_parts_order_check CHECK (end_time_ms > start_time_ms),
  CONSTRAINT transcription_parts_lease_check
    CHECK ((status = 'sending') = (lease_until IS NOT NULL)));

-- Finished transcripts stay as they were. Only is_current may move.
CREATE FUNCTION transcripts_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NOT (SELECT monitored FROM calls WHERE id = NEW.call_id) THEN
      RAISE EXCEPTION 'a call that is not monitored has no transcript';
    END IF;
  ELSIF OLD.status IN ('completed','partial','failed')
        AND to_jsonb(NEW) - '{is_current,updated_at}'::text[]
            IS DISTINCT FROM to_jsonb(OLD) - '{is_current,updated_at}'::text[] THEN
    RAISE EXCEPTION 'a finished transcript cannot be changed';
  END IF;
  NEW.updated_at := now();
  RETURN NEW;
END $$;
CREATE TRIGGER transcripts_guard BEFORE INSERT OR UPDATE ON transcripts
  FOR EACH ROW EXECUTE FUNCTION transcripts_guard();

CREATE FUNCTION segments_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (SELECT status FROM transcripts WHERE id = NEW.transcript_id) <> 'processing' THEN
    RAISE EXCEPTION 'segments are added only while processing';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER segments_guard BEFORE INSERT ON transcript_segments
  FOR EACH ROW EXECUTE FUNCTION segments_guard();

ALTER TABLE transcripts ENABLE ROW LEVEL SECURITY;
ALTER TABLE transcript_segments ENABLE ROW LEVEL SECURITY;
ALTER TABLE transcription_parts ENABLE ROW LEVEL SECURITY;
CREATE POLICY transcripts_api_own_prison ON transcripts FOR SELECT TO vigilvoice_api
  USING (prison_id = NULLIF(current_setting('app.prison_id', true), ''));
CREATE POLICY segments_api_own_prison ON transcript_segments FOR SELECT TO vigilvoice_api
  USING (prison_id = NULLIF(current_setting('app.prison_id', true), ''));
CREATE POLICY transcripts_worker_all ON transcripts TO vigilvoice_worker
  USING (true) WITH CHECK (true);
CREATE POLICY segments_worker_all ON transcript_segments TO vigilvoice_worker
  USING (true) WITH CHECK (true);
CREATE POLICY parts_worker_all ON transcription_parts TO vigilvoice_worker
  USING (true) WITH CHECK (true);

GRANT SELECT ON transcripts, transcript_segments TO vigilvoice_api;
GRANT SELECT, INSERT ON transcripts TO vigilvoice_worker;
GRANT UPDATE (status, is_current, audio_duration_ms, full_text, detected_languages,
              gaps, error_code, processing_started_at, completed_at) ON transcripts
  TO vigilvoice_worker;
GRANT SELECT, INSERT ON transcript_segments TO vigilvoice_worker;
GRANT SELECT, INSERT ON transcription_parts TO vigilvoice_worker;
GRANT UPDATE (status, attempts, next_attempt_at, lease_until, provider_request_id,
              response, error_code) ON transcription_parts TO vigilvoice_worker;
```

### Rules

- **Versions.** A call can have several transcripts. Reprocessing adds a version.
  In one transaction the worker clears `is_current` on the old one and sets it on
  the new one. A failed run leaves the old one in place.
- **Duplicates.** The part primary key, the segment index key, and one open
  transcript per call. All segments of a version are saved in one transaction.
- **Ordering.** The database checks each segment. The application checks that
  index order follows start time and that no time passes the audio length.
  Speakers may overlap, so overlap is allowed.
- **No speech.** `completed`, `full_text = ''`, no segments. This differs from
  `failed`. A part counts as empty only for a well-formed response with no words.
- **Partial.** Some parts failed for good and at least one succeeded. The gaps are
  the time ranges of the failed parts.
- **Deletion.** Deleting a call removes its transcripts. The app roles cannot
  delete calls. What survives retention is **OPEN** (G10).
- **Officer speaker names** (M1-13) would go in a later table, leaving segments
  unchanged.

The SQL ran on an empty PostgreSQL 16 database with a stand-in `calls` table,
and the bad writes tried were refused. It has not run against the real schema
or through Alembic.

## 3. Entity relationships

```mermaid
erDiagram
  calls ||--o{ transcripts : "has versions"
  transcripts ||--o{ transcript_segments : contains
  transcripts ||--o{ transcription_parts : "is made from"
  calls {
    uuid id PK
    text prison_id
    text status
  }
  transcripts {
    uuid id PK
    uuid call_id FK
    text prison_id FK
    int version
    boolean is_current
    text status
    text model_name
    text full_text
  }
  transcript_segments {
    bigint id PK
    uuid transcript_id FK
    int segment_index
    int start_time_ms
    int end_time_ms
    text text
    text speaker_label
  }
  transcription_parts {
    uuid transcript_id PK
    int part_index PK
    int attempts
    text status
  }
```

## 4. API contracts

Monitors and supervisors only. The prison comes from the officer. Another
prison's call and an unknown ID both give `404 {"detail": "Not found"}`. All
responses send `Cache-Control: no-store`.

The documented path is `GET /v1/calls/:id/segments`. The paths below are the
ones requested. **OPEN:** pick one set.

### `GET /v1/recordings/{call_id}/transcript/status`

```json
{
  "callId": "6f0c2c1e-8d7a-4c43-9a55-2f0c4d1b7a10",
  "callStatus": "transcribing",
  "transcription": {
    "status": "processing", "version": 1,
    "partsDone": 1, "partsTotal": 3, "errorCode": null
  },
  "currentVersion": null
}
```

`transcription` describes the newest run and is `null` before the first one.
Not audited, because it is polled and holds no content. The API has no access to
`transcription_parts`, so `partsDone` and `partsTotal` would be two added
columns on `transcripts`, or be left out. **Proposed: leave them out at first.**

### `GET /v1/recordings/{call_id}/transcript`

```json
{
  "callId": "6f0c2c1e-8d7a-4c43-9a55-2f0c4d1b7a10",
  "transcriptId": "b1a0...", "version": 1, "status": "completed",
  "machineTranscript": true,
  "provider": "google", "modelName": "gemini-transcribe-1",
  "detectedLanguages": ["kn-IN", "en-IN"],
  "durationMs": 184000, "segmentCount": 42,
  "gaps": [],
  "text": "...",
  "completedAt": "2026-12-29T10:15:00Z"
}
```

Returns the current version, or `?version=n`. A `partial` transcript lists
`gaps` as `{"startMs", "endMs"}`, from the `gaps` column.

### `GET /v1/recordings/{call_id}/transcript/segments`

Query: `limit` (default 100, most 500), `cursor`, `fromMs`, `toMs`, `version`.
A time range returns every segment that overlaps it.

```json
{
  "transcriptId": "b1a0...", "version": 1,
  "segments": [
    { "id": "812", "index": 0, "startMs": 1200, "endMs": 4350,
      "speaker": "Speaker 1", "channel": "unknown", "language": "kn-IN",
      "text": "...", "words": [{ "text": "...", "startMs": 1200, "endMs": 1600 }] }
  ],
  "nextCursor": "b1a0...:100"
}
```

The cursor names the transcript, so reprocessing during paging cannot mix
versions. Order is `index`.

| Status | When |
|---|---|
| 200 | Success, including an empty transcript |
| 401, 403 | Not signed in, or the role may not read |
| 404 `Not found` | Unknown call, another prison, unknown version |
| 404 `No transcript yet` | Own call with no finished transcript. The body has `"code": "no_transcript"` |
| 422 | Bad ID, cursor, range or limit |
| 503 | Database unavailable, or the audit entry cannot be written |

Reading the transcript or its segments writes a `transcript_open` audit entry
first (**OPEN:** once per request, or once per officer, call and hour).

## 5. Workflow

```mermaid
flowchart TD
  J[Job: call ID] --> C{Finished, or budget spent?}
  C -- yes --> X[Confirm job. No request]
  C -- no --> P[Convert and split. Create transcript and parts if missing]
  P --> N{Next part due and unclaimed?}
  N -- not yet --> L[Leave job. No request]
  N -- yes --> S[Commit: sending, attempts + 1, lease]
  S --> G[Call Gemini]
  G -- success --> D[Commit: response, done]
  G -- error --> E[Commit: retry time, or failed]
  D --> A{All parts settled?}
  E --> A
  A -- no --> N
  A -- yes --> B[One transaction: segments, transcript, call status, audit]
  B --> Q[Confirm job]
```

- The claim is one conditional `UPDATE` on the part, so only one worker sends it.
- The check comes before conversion, so waiting jobs cost nothing.
- Splitting must give the same parts each time. Parts are saved on the first run
  and reused.
- Call status after success: `analysing`, because Module 3 has not run
  (**OPEN**). `partial` or `failed` otherwise.
- Module 3 reads the current version's segments, and should store `transcript_id`
  with each finding, so a later version does not change old evidence.

## 6. Retries and failures

All numbers are **proposed** settings.

| Error (**ASSUMPTION**: usual HTTP meanings) | Action |
|---|---|
| Timeout, connection lost, 500, 502, 503, 504 | Retry |
| 429 | Retry after the given delay, and pause the worker |
| Response that cannot be parsed, or times outside the part | Retry once, then fail the part |
| 400, 413, unsupported audio | Fail the part at once |
| 401, 403, unknown model, billing | **Stop the worker and raise a warning.** Calls stay `queued`; no attempt is used up beyond this one |
| Missing ffmpeg or configuration | No request, no attempt counted |

- **Limit:** 5 attempts per part. Wait 30 s, 1, 2, 4 minutes, each with up to 20%
  random extra. A longer outage fails the part; an explicit reprocess can follow.
- **Counted before sending**, in the database. A crash loop cannot exceed the
  limit, and a repeat upload cannot reset it.
- **Permanent failure:** transcript `failed`, call `failed` with
  `transcription_failed`. Same-key upload may still move the call to `queued`;
  the worker then finds the spent budget and fails it again with no request.
- **Reprocessing** is a deliberate action that creates a new version. It has no
  endpoint yet (**OPEN**: who may do it).
- **Crash recovery:** a `sending` part whose lease has passed is claimable again.
  Request timeout 10 minutes, lease 15.
- **Spending:** a daily limit on audio minutes sent. When reached, the worker
  stops sending and reports it.

**Charges cannot be made exactly-once.** If the worker dies after Gemini
receives a request and before the result is saved, the retry may be billed
again. No deduplication is documented. The design limits this to one part and at
most 5 attempts.

Unexpected errors in the worker must also count an attempt and back off, instead
of repeating every 10 seconds as now.

## 7. Security and access

- **Prison isolation:** `prison_id` on transcripts and segments, tied to the
  call by composite foreign keys, so it cannot disagree. Same RLS setting as
  `calls`.
- **Least privilege:** the API only reads. It cannot see `transcription_parts`.
  The worker cannot delete, or change segment text. Existing grants are unchanged.
- **Immutability is limited.** The triggers stop the app from changing finished
  work. A database owner or superuser can bypass them.
- **A compromised worker** can read and add transcripts for every prison.
- **Audit actions:** `transcription_started`, `transcription_completed`,
  `transcription_partial`, `transcription_failed`, `transcript_replaced`,
  `transcript_open`. Detail holds IDs, model, version and counts, never text.
- **Logs** hold IDs only. Provider error bodies are not logged.
- **Content is sensitive** and unencrypted in the database and its backups.
  `response` is cleared after the segments are saved.
- **Sending audio to Google** publishes it outside the department. Use acted test
  audio only. Never use the free tier with anything sensitive. Whether real audio
  may go to a cloud service is an open project decision.
- **ASSUMPTION to check:** whether the request API keeps inputs or outputs on
  Google's side by default, and how to turn that off.
- **Speech can contain instructions.** Module 3 must treat transcript text as data.
- **Sign-in is still the development stand-in**, which is not authentication.

## 8. Migration 0003

**Upgrade** (one transaction):

1. Check the app roles exist.
2. Add `calls_id_prison_id_key`. It cannot fail, since `id` is already unique.
3. Create the three tables, indexes, functions, triggers, policies and grants.

No existing row, column, grant or policy changes. The audit log is untouched.
Calls already `queued` are picked up by the worker at its next start.

**Downgrade:** refuse if `transcripts` holds any row, as that would destroy
evidence and paid work. Otherwise drop the new tables, functions and the new
constraint. Exporting or deleting transcripts first would be a separate, approved
step.

Constraint names must be marked final in Alembic (`op.f`), to avoid the doubled
names of migration 0001.

## 9. Testing strategy

All on disposable PostgreSQL 16 databases. Gemini is a fake with scripted
results until one approved real request.

| Area | Tests |
|---|---|
| Migration | Upgrade, downgrade, upgrade; catalog equal to 0002 after downgrade; existing rows kept; refusal with transcripts present; models match |
| RLS and grants | Other prison sees nothing, by table and by API; API cannot write; worker cannot delete or edit; parts hidden from API |
| Constraints | Each check and unique index; finished transcript unchangeable; unmonitored call refused; prison mismatch refused |
| Assembly | Part offsets, overlap removal, speaker matching, index order, Kannada and mixed text, no speech |
| Retries | Each error class; backoff times with a fake clock; budget survives restart and re-upload; daily limit |
| Crashes | Process killed before send, after send, after save and during assembly; no duplicate segments (M1-17); request count |
| Concurrency | Two workers on one call send each part once |
| API | Paging across a new version, time ranges, 404 rules, audit entry, no content in logs |
| Real request | M1-18: acted Kannada, Hindi and English. Confirms fields, offsets and empty output |

## 10. Open decisions

| # | Question | Proposed |
|---|---|---|
| 1 | Several versions per call, or one transcript | Versions |
| 2 | Keep the third table, `transcription_parts` | Yes |
| 3 | `/v1/recordings/{id}/transcript...` or `/v1/calls/{id}/segments` | The requested paths, and update the documents |
| 4 | Keep `confidence` though nothing fills it | Keep, nullable |
| 5 | Store word times in `words` | Yes, the player needs them |
| 6 | Speaker separation on (15 minute limit) | On |
| 7 | Attempts and daily limit | 5 per part; daily limit to be set by the team |
| 8 | Call status after transcription, before Module 3 | `analysing` |
| 9 | `gaps jsonb` on `transcripts` for partial results, as in the SQL | Keep it |
| 10 | Who may reprocess | Supervisor, later |
| 11 | How often to audit reading | Every request |
| 12 | Separate calls with identical audio: transcribe again or reuse | Transcribe again |
| 13 | Retention and deletion of transcripts (G10) | Undecided. Needs counsel |
| 14 | May any non-acted audio be sent to Google | No |
| 15 | Model | `gemini-transcribe-1`, after M1-18 |
