# Database schema

*Specification: Section 8.*

> **What is built differs from this page.** The migrations in `backend/migrations/versions/` are the source. Two branches both continue from `0007`: read [the proposed order](../../backend/proposals/integration/README.md) before adding or running one.

PostgreSQL 16, queried with `asyncpg`. Changes go through Alembic migrations, starting from this schema.

```mermaid
erDiagram
  officers ||--o{ sessions : has
  inmates ||--o{ approved_contacts : has
  inmates |o--o{ calls : makes
  approved_contacts |o--o{ calls : receives
  calls ||--o{ segments : contains
  calls ||--o{ alerts : raises
  alerts ||--o{ alert_actions : records
  officers ||--o{ alert_actions : performs
```

## Schema

> This is the specification's schema, unchanged. It was read but not run for these documents. Settle the changes listed below before writing the first migration.

### People and access

```sql
CREATE TABLE officers (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  staff_no text UNIQUE NOT NULL, name text NOT NULL,
  role text NOT NULL CHECK (role IN ('monitor','supervisor','auditor','admin')),
  prison_id text NOT NULL, active boolean NOT NULL DEFAULT true);

CREATE TABLE sessions (
  token_sha256 text PRIMARY KEY, officer_id uuid NOT NULL REFERENCES officers,
  expires_at timestamptz NOT NULL);

CREATE TABLE inmates (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  prison_id text NOT NULL, prisoner_no text NOT NULL, name text NOT NULL,
  preferred_lang text NOT NULL DEFAULT 'kn', UNIQUE (prison_id, prisoner_no));

CREATE TABLE approved_contacts (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  inmate_id uuid NOT NULL REFERENCES inmates, phone_e164 text NOT NULL,
  relation text NOT NULL, privileged boolean NOT NULL DEFAULT false,
  verified_by uuid REFERENCES officers, verified_at timestamptz,
  UNIQUE (inmate_id, phone_e164));
```

### Calls and transcripts

```sql
CREATE TABLE calls (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  source text NOT NULL CHECK (source IN ('live','upload')),
  prison_id text NOT NULL, inmate_id uuid REFERENCES inmates,
  contact_id uuid REFERENCES approved_contacts,
  authority_ref text,                    -- order that permits monitoring
  notice_played_at timestamptz,          -- both parties heard the notice
  monitored boolean NOT NULL,
  started_at timestamptz NOT NULL, ended_at timestamptz,
  audio_key text, audio_sha256 text, delete_after date,
  status text NOT NULL CHECK (status IN
    ('queued','live','transcribing','analysing','complete','partial','failed')),
  CHECK (NOT monitored OR authority_ref IS NOT NULL),
  CHECK (monitored OR audio_key IS NULL));  -- a privileged call has no recording

CREATE TABLE segments (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  call_id uuid NOT NULL REFERENCES calls ON DELETE CASCADE,
  channel text NOT NULL CHECK (channel IN ('inmate','outside','unknown')),
  start_ms int NOT NULL, end_ms int NOT NULL CHECK (end_ms >= start_ms),
  text text NOT NULL, lang text, asr_model text NOT NULL,
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED);
CREATE INDEX ON segments USING gin (tsv);
CREATE INDEX ON segments (call_id, start_ms);
```

### Alerts

```sql
CREATE TABLE alerts (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  call_id uuid NOT NULL REFERENCES calls, category text NOT NULL,
  severity text NOT NULL CHECK (severity IN ('review','medium','high','critical')),
  start_ms int NOT NULL, end_ms int NOT NULL,
  evidence jsonb NOT NULL, rationale text NOT NULL, innocent_reading text NOT NULL,
  model text NOT NULL, prompt_version text NOT NULL,
  state text NOT NULL DEFAULT 'new' CHECK (state IN
    ('new','acknowledged','in_review','escalated','closed')),
  outcome text CHECK (outcome IN ('confirmed','false_alarm','unclear')),
  assigned_to uuid REFERENCES officers, created_at timestamptz NOT NULL DEFAULT now(),
  acknowledged_at timestamptz, closed_at timestamptz,
  UNIQUE (call_id, category, start_ms),  -- a retried job cannot duplicate an alert
  CHECK ((state = 'closed') = (outcome IS NOT NULL)));
CREATE INDEX ON alerts (state, severity, created_at);

CREATE TABLE alert_actions (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  alert_id uuid NOT NULL REFERENCES alerts, officer_id uuid NOT NULL REFERENCES officers,
  action text NOT NULL, remark text, at timestamptz NOT NULL DEFAULT now());
```

### Audit log

```sql
CREATE TABLE audit_log (
  seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  at timestamptz NOT NULL DEFAULT now(), actor text NOT NULL, action text NOT NULL,
  object text NOT NULL, detail jsonb NOT NULL DEFAULT '{}',
  prev_hash text NOT NULL, hash text NOT NULL UNIQUE);
CREATE FUNCTION audit_is_append_only() RETURNS trigger LANGUAGE plpgsql AS
  $$ BEGIN RAISE EXCEPTION 'audit_log is append-only'; END $$;
CREATE TRIGGER audit_lock BEFORE UPDATE OR DELETE ON audit_log
  FOR EACH ROW EXECUTE FUNCTION audit_is_append_only();
```

## Rules the database enforces

| Rule | How |
|---|---|
| A monitored call has an authority | `CHECK (NOT monitored OR authority_ref IS NOT NULL)` |
| A private call has no recording | `CHECK (monitored OR audio_key IS NULL)` |
| A retried job cannot duplicate an alert | `UNIQUE (call_id, category, start_ms)` |
| An alert is closed exactly when it has an outcome | `CHECK ((state = 'closed') = (outcome IS NOT NULL))` |
| The app cannot change or delete audit entries. An owner or superuser can bypass this | Permissions and trigger |

## Changes to settle first

| Change | Gap |
|---|---|
| Sign-in and PIN columns | [G7](../PROJECT_STATUS.md#known-gaps-in-the-specification) |
| Authority orders, retention settings, contact management | [G8](../PROJECT_STATUS.md#known-gaps-in-the-specification) |
| Automatic actions without an officer | [G3](../PROJECT_STATUS.md#known-gaps-in-the-specification) |
| Keep each outcome in the history | [G4](../PROJECT_STATUS.md#known-gaps-in-the-specification) |
| Help-button alerts | [G6](../PROJECT_STATUS.md#known-gaps-in-the-specification) |
| Blind samples, test alerts and invalid output | [G9](../PROJECT_STATUS.md#known-gaps-in-the-specification) |
| Deleting calls that have alerts | [G10](../PROJECT_STATUS.md#known-gaps-in-the-specification) |
| Replaced live segments | [G11](../PROJECT_STATUS.md#known-gaps-in-the-specification) |
| Hash the audit `detail` and block `TRUNCATE` | [G14](../PROJECT_STATUS.md#known-gaps-in-the-specification) |
| No segments for private calls | [G15](../PROJECT_STATUS.md#known-gaps-in-the-specification) |
| Row-level security | [G16](../PROJECT_STATUS.md#known-gaps-in-the-specification) |

Other documents also propose `segments.speaker_label` ([Transcribing recorded files](../01_MODULE_1_RECORDED_AUDIO/TRANSCRIPTION.md)), and `alerts.specificity` and `alerts.immediacy` ([Incident review screen](../05_MODULE_5_OFFICER_DASHBOARD/INCIDENT_UI.md)).

## Search

Search uses PostgreSQL's `simple` configuration, which splits Kannada into words but does not reduce them to a root form. See [Recorded audio API](../01_MODULE_1_RECORDED_AUDIO/API.md).
