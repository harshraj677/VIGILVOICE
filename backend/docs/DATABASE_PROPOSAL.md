# Database proposal: first migration (for review)

**Status: APPROVED and implemented on 29 December 2026.** The code is in `vigilvoice/models.py` and `migrations/versions/0001_initial.py`, which now take priority over the listings below. Migration `0002` later changed some of them: see [the security review](SECURITY_REVIEW.md).

## Changes made at implementation

| Change | Reason |
|---|---|
| `calls.failure_reason` and `calls.failed_at`, with a check that they are set exactly when `status` is `failed` | Asked for at approval |
| Unique index on `calls (prison_id, audio_sha256, authority_ref)` for uploads | Stops duplicate records. A retry reuses the call, and the audit log links the attempts |
| `vigilvoice_api` may select from `officers` | The prison and role must come from the signed-in officer, not from the request |
| A failed queue keeps the call as `failed` | Approved |

Covers only `officers`, `inmates`, `approved_contacts`, `calls` and `audit_log`, as approved.

## Database roles

| Role | Used by | Rights |
|---|---|---|
| Owner (`postgres` in development) | Alembic only | Owns the tables. Never used by the app |
| `vigilvoice_api` | API | `calls`: select, insert, update, own prison only. `audit_log`: select, insert |
| `vigilvoice_worker` | Upload worker | `calls`: select, update, all prisons. `audit_log`: select, insert |

Neither app role can delete calls, or touch `officers`, `inmates` or `approved_contacts`. Rights are added when code needs them.

A setup script creates the two login roles with passwords from the environment. The migration only grants rights, and stops with a clear message if a role is missing. No password goes into a migration.

## SQLAlchemy models

```python
import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (BigInteger, CheckConstraint, ForeignKey, Identity, Index,
                        MetaData, Text, UniqueConstraint, func, text)
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMES = {"pk": "%(table_name)s_pkey", "uq": "%(table_name)s_%(column_0_N_name)s_key",
         "fk": "%(table_name)s_%(column_0_name)s_fkey",
         "ck": "%(table_name)s_%(constraint_name)s_check",
         "ix": "%(table_name)s_%(column_0_N_name)s_idx"}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMES)
    type_annotation_map = {str: Text, uuid.UUID: UUID(as_uuid=True),
                           datetime: TIMESTAMP(timezone=True)}


def uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(primary_key=True, server_default=func.gen_random_uuid())


class Officer(Base):
    __tablename__ = "officers"
    __table_args__ = (CheckConstraint(
        "role IN ('monitor','supervisor','auditor','admin')", name="role"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    staff_no: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    role: Mapped[str]
    prison_id: Mapped[str]
    active: Mapped[bool] = mapped_column(server_default=text("true"))


class Inmate(Base):
    __tablename__ = "inmates"
    __table_args__ = (UniqueConstraint("prison_id", "prisoner_no"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    prison_id: Mapped[str]
    prisoner_no: Mapped[str]
    name: Mapped[str]
    preferred_lang: Mapped[str] = mapped_column(server_default=text("'kn'"))


class ApprovedContact(Base):
    __tablename__ = "approved_contacts"
    __table_args__ = (UniqueConstraint("inmate_id", "phone_e164"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    inmate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inmates.id"))
    phone_e164: Mapped[str]
    relation: Mapped[str]
    privileged: Mapped[bool] = mapped_column(server_default=text("false"))
    verified_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("officers.id"))
    verified_at: Mapped[datetime | None]


class Call(Base):
    __tablename__ = "calls"
    __table_args__ = (
        CheckConstraint("source IN ('live','upload')", name="source"),
        CheckConstraint("status IN ('queued','live','transcribing','analysing',"
                        "'complete','partial','failed')", name="status"),
        CheckConstraint("NOT monitored OR authority_ref IS NOT NULL", name="monitored_authority"),
        CheckConstraint("monitored OR audio_key IS NULL", name="private_no_audio"),
        Index(None, "prison_id", "started_at"),
        Index(None, "status"))
    id: Mapped[uuid.UUID] = uuid_pk()
    source: Mapped[str]
    prison_id: Mapped[str]
    inmate_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("inmates.id"))
    contact_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("approved_contacts.id"))
    authority_ref: Mapped[str | None]
    notice_played_at: Mapped[datetime | None]
    monitored: Mapped[bool]
    started_at: Mapped[datetime]
    ended_at: Mapped[datetime | None]
    audio_key: Mapped[str | None]
    audio_sha256: Mapped[str | None]
    delete_after: Mapped[date | None]
    status: Mapped[str]


class AuditLog(Base):
    __tablename__ = "audit_log"
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    at: Mapped[datetime] = mapped_column(server_default=func.now())
    actor: Mapped[str]
    action: Mapped[str]
    object: Mapped[str]
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    prev_hash: Mapped[str]
    hash: Mapped[str] = mapped_column(unique=True)
```

## Constraints and indexes

All constraints are the specification's own. **None is added**: an upload is not forced to be monitored or to have audio, so intermediate and failed states are valid. The two existing rules stay: a monitored call needs an authority reference, and an unmonitored call has no audio.

The only additions are the two approved indexes on `calls`. Generated SQL:

```sql
CREATE TABLE audit_log (
  seq BIGINT GENERATED ALWAYS AS IDENTITY, 
  at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
  actor TEXT NOT NULL, 
  action TEXT NOT NULL, 
  object TEXT NOT NULL, 
  detail JSONB DEFAULT '{}'::jsonb NOT NULL, 
  prev_hash TEXT NOT NULL, 
  hash TEXT NOT NULL, 
  CONSTRAINT audit_log_pkey PRIMARY KEY (seq), 
  CONSTRAINT audit_log_hash_key UNIQUE (hash)
);

CREATE TABLE inmates (
  id UUID DEFAULT gen_random_uuid() NOT NULL, 
  prison_id TEXT NOT NULL, 
  prisoner_no TEXT NOT NULL, 
  name TEXT NOT NULL, 
  preferred_lang TEXT DEFAULT 'kn' NOT NULL, 
  CONSTRAINT inmates_pkey PRIMARY KEY (id), 
  CONSTRAINT inmates_prison_id_prisoner_no_key UNIQUE (prison_id, prisoner_no)
);

CREATE TABLE officers (
  id UUID DEFAULT gen_random_uuid() NOT NULL, 
  staff_no TEXT NOT NULL, 
  name TEXT NOT NULL, 
  role TEXT NOT NULL, 
  prison_id TEXT NOT NULL, 
  active BOOLEAN DEFAULT true NOT NULL, 
  CONSTRAINT officers_pkey PRIMARY KEY (id), 
  CONSTRAINT officers_role_check CHECK (role IN ('monitor','supervisor','auditor','admin')), 
  CONSTRAINT officers_staff_no_key UNIQUE (staff_no)
);

CREATE TABLE approved_contacts (
  id UUID DEFAULT gen_random_uuid() NOT NULL, 
  inmate_id UUID NOT NULL, 
  phone_e164 TEXT NOT NULL, 
  relation TEXT NOT NULL, 
  privileged BOOLEAN DEFAULT false NOT NULL, 
  verified_by UUID, 
  verified_at TIMESTAMP WITH TIME ZONE, 
  CONSTRAINT approved_contacts_pkey PRIMARY KEY (id), 
  CONSTRAINT approved_contacts_inmate_id_phone_e164_key UNIQUE (inmate_id, phone_e164), 
  CONSTRAINT approved_contacts_inmate_id_fkey FOREIGN KEY(inmate_id) REFERENCES inmates (id), 
  CONSTRAINT approved_contacts_verified_by_fkey FOREIGN KEY(verified_by) REFERENCES officers (id)
);

CREATE TABLE calls (
  id UUID DEFAULT gen_random_uuid() NOT NULL, 
  source TEXT NOT NULL, 
  prison_id TEXT NOT NULL, 
  inmate_id UUID, 
  contact_id UUID, 
  authority_ref TEXT, 
  notice_played_at TIMESTAMP WITH TIME ZONE, 
  monitored BOOLEAN NOT NULL, 
  started_at TIMESTAMP WITH TIME ZONE NOT NULL, 
  ended_at TIMESTAMP WITH TIME ZONE, 
  audio_key TEXT, 
  audio_sha256 TEXT, 
  delete_after DATE, 
  status TEXT NOT NULL, 
  CONSTRAINT calls_pkey PRIMARY KEY (id), 
  CONSTRAINT calls_source_check CHECK (source IN ('live','upload')), 
  CONSTRAINT calls_status_check CHECK (status IN ('queued','live','transcribing','analysing','complete','partial','failed')), 
  CONSTRAINT calls_monitored_authority_check CHECK (NOT monitored OR authority_ref IS NOT NULL), 
  CONSTRAINT calls_private_no_audio_check CHECK (monitored OR audio_key IS NULL), 
  CONSTRAINT calls_inmate_id_fkey FOREIGN KEY(inmate_id) REFERENCES inmates (id), 
  CONSTRAINT calls_contact_id_fkey FOREIGN KEY(contact_id) REFERENCES approved_contacts (id)
);

CREATE INDEX calls_prison_id_started_at_idx ON calls (prison_id, started_at);

CREATE INDEX calls_status_idx ON calls (status);
```

## Row-level security, rights and audit triggers

```sql
-- Row-level security (calls only)
ALTER TABLE calls ENABLE ROW LEVEL SECURITY;

CREATE POLICY calls_api_own_prison ON calls TO vigilvoice_api
  USING      (prison_id = NULLIF(current_setting('app.prison_id', true), ''))
  WITH CHECK (prison_id = NULLIF(current_setting('app.prison_id', true), ''));

CREATE POLICY calls_worker_all ON calls TO vigilvoice_worker
  USING (true) WITH CHECK (true);

-- Privileges. Nothing on officers, inmates or approved_contacts yet: no code reads them.
GRANT USAGE ON SCHEMA public TO vigilvoice_api, vigilvoice_worker;
GRANT SELECT, INSERT, UPDATE ON calls TO vigilvoice_api;
GRANT SELECT, UPDATE ON calls TO vigilvoice_worker;
GRANT SELECT, INSERT ON audit_log TO vigilvoice_api, vigilvoice_worker;

-- Audit log: no changes, deletes or truncation
CREATE FUNCTION audit_is_append_only() RETURNS trigger LANGUAGE plpgsql AS
  $$ BEGIN RAISE EXCEPTION 'audit_log is append-only'; END $$;
CREATE TRIGGER audit_lock BEFORE UPDATE OR DELETE ON audit_log
  FOR EACH ROW EXECUTE FUNCTION audit_is_append_only();
CREATE TRIGGER audit_no_truncate BEFORE TRUNCATE ON audit_log
  FOR EACH STATEMENT EXECUTE FUNCTION audit_is_append_only();
```

The API sets the prison inside each transaction with `SELECT set_config('app.prison_id', :prison, true)`. It ends with the transaction, so a pooled connection cannot carry it to the next request. `NULLIF` matters: after a transaction the setting reads as an empty string, not as null.

### Results on the disposable database

| Check | Result |
|---|---|
| API with no prison set | Sees no rows, before and after a transaction |
| API in prison A | Sees only A. Cannot insert for B |
| API delete or truncate of `calls`, or reading `officers` | Refused |
| API or anyone changing, deleting or truncating the audit log | Refused. The triggers also stop the owner |
| Worker | Sees all prisons and can update. Cannot insert or delete |
| Failed upload state | Allowed |
| Unmonitored call with audio | Refused |

### Limits

- Row-level security covers `calls` only.
- It protects against a missing filter, not against a compromised API, which can set any prison.
- Foreign key checks ignore row-level security, so a future insert must check that the inmate belongs to the same prison.
- The database owner can drop the triggers. The hash chain and an outside copy of the last hash are what reveal that.

## Audit hash

```python
payload = json.dumps([prev_hash, at.astimezone(UTC).isoformat(), actor, action, obj, detail],
                     ensure_ascii=False, separators=(",", ":"), sort_keys=True)
digest = hashlib.sha256(payload.encode()).hexdigest()
```

- `prev_hash` is empty for the first entry.
- One writer at a time, with `pg_advisory_xact_lock(7)`.
- `at` is read from the database and stored as hashed.
- `detail` may hold text, whole numbers, true or false, null, lists and objects. Decimals are refused, because JSONB can rewrite them and break the hash.

## Sessions and configuration

One SQLAlchemy async engine per process, using `asyncpg`.

| Setting | For |
|---|---|
| `DATABASE_URL` | API, as `vigilvoice_api` |
| `WORKER_DATABASE_URL` | Worker, as `vigilvoice_worker` |
| `MIGRATION_DATABASE_URL` | Alembic, as the owner |
| `TEST_DATABASE_URL` | Tests. Creates and drops its own database |

At start-up, the API and worker refuse to run as a superuser, table owner or role that bypasses row-level security.

## Upload workflow

The HTTP request, responses and messages stay the same.

1. Check the fields and file, then store the original. No row exists yet.
2. In one transaction, insert the call as `queued` and add the audit entry.
3. If that fails, remove the stored file and return 503.
4. Add the job. If that fails, mark the call `failed`, add an `upload_failed` audit entry and return 503. **This changes current behaviour: see the question below.**
5. If the process dies between steps 2 and 4, the call stays `queued` with no job. The worker re-queues such calls when it starts.

The worker moves a call from `queued` to `transcribing`, and back or to `failed`, as now. Each change updates only the `status` column.

## Migration plan

1. Add `deploy/compose.yaml`: `postgres:16` as `vigilvoice-pg`, on `127.0.0.1:5433`, with its own volume and project name. `agentvision-pg` is not touched.
2. Add the role setup script, and add SQLAlchemy, asyncpg and Alembic with pinned versions.
3. Add the models, engine and session handling.
4. Write migration `0001` by hand, including the policies, rights and triggers. Alembic autogenerate does not cover them.
5. Replace the JSON call records and audit lines with PostgreSQL ones. Unit tests use in-memory fakes. The file job queue stays.
6. Test on port 5433: upgrade, downgrade and upgrade again; models match the migration; constraints; prison isolation; worker rights; audit chain including Kannada text; upload persistence; worker status changes.

The downgrade drops these tables, including the audit log. It is for development only. Existing JSON test data is not imported.

## Question for review

**If the job cannot be queued, should the call be kept as `failed`, or deleted as now?**

Recommended: **keep it as `failed`**. The audit log already refers to the call, you asked for failed states to be supported, and the API role then needs no delete right. The stored file is kept with it, so a retry by the officer creates a second call.
