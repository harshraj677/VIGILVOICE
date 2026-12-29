# Database security and integrity review (29 December 2026)

**Status: the fixes were approved and implemented, then verified again, on 29 December 2026.** Migration `0002`, `tests/test_security.py` and `tests/test_verification.py` hold them.

## Verified result of each finding

"Partial" means part of the finding can still happen.

| ID | Result | What was checked | Still open |
|---|---|---|---|
| R1 | Partial | Changed and missing originals, interrupted and concurrent repair | Repair needs the same key. A client that lost it cannot repair |
| R2 | Fixed | Unreachable database, failed check, unsafe role on a new connection | A role changed during a connection is seen on the next one |
| R3 | Partial | Production refuses `DEV_AUTH`; remote, proxied and non-local requests refused; `serve` binds locally | Still not authentication. A proxy that rewrites `Host` and strips headers passes |
| R4 | Fixed, after V1 | Direct and indirect membership, attributes, ownership, switched login | Extra privileges granted directly to an app role are not detected |
| R5 | Fixed | No chosen `seq`, no `setval` or `nextval`, no fork | |
| R6 | Partial | A junk entry is reported by `verify_audit` | An app role can still add a false, correctly chained entry, with any actor and time |
| R7 | Fixed | Both roles can read only `seq` and `hash` | |
| R8 | Partial | Removal and rewriting found against a checkpoint; unreadable checkpoint fails | Not scheduled. Default file is local. A missing file only warns, and later entries are unprotected |
| R9 | Fixed | Other prison, other inmate's contact, contact without inmate; upgrade refuses bad data | `verified_by` has no same-prison check |
| R10 | Fixed | Each protected column, both roles | Both roles can still set any status |
| R11 | Fixed | Changed `recordedAt` is refused, not dropped | |
| R12 | Fixed | Retyped reference is refused unless confirmed | |

## Found during verification

| ID | Issue | Result |
|---|---|---|
| V1 | The role check accepted a database, schema or trigger function owner, `CREATEROLE`, `CREATEDB`, `REPLICATION`, and a superuser login that switched to the app role | Fixed |
| V2 | A call left in `transcribing` with no job was never processed | Fixed for the file queue. Redis is untested |
| V3 | A process killed between saving a file and finishing its record leaves an unreferenced, unencrypted audio file that nothing removes | **Unresolved** |

## Migration

On disposable databases: upgrade, downgrade and upgrade again kept rows.
Downgrade restored the `0001` constraints, indexes, grants, columns and
policies exactly. Upgrade over a forked chain or a cross-prison reference
stopped with nothing changed. Downgrade refuses when confirmed separate calls
share audio and authority reference, and discards idempotency keys. The
development database matched a fresh migration.

## Live calls and sign-in (added 29 December 2026)

Tested in production mode, with real password sign-in (`tests/test_call_page.py`).

| Checked | Result |
|---|---|
| Every live request without a session, as an auditor or administrator, and for another prison's call | Refused. Another prison's call looks like one that does not exist |
| A party's link | Made only by a signed-in monitor or supervisor of that prison, for an open call. Forged, expired, listener and worker tokens are refused by `/v1/device` |
| A party's device with an officer's cookie | The cookie is ignored on `/v1/device` |
| A signed-out or switched-off officer | Refused at once; the event feed closes within 30 seconds |
| A stored recording's key and hash | No role can change them (trigger, `0011`). The owner can drop the trigger |

| Open | Risk |
|---|---|
| No second factor, no limit by network address | A stolen password is enough. Anyone who knows a staff number can lock that account for 15 minutes |
| A party's link works for whoever has it, for 2 minutes, more than once | Someone else could take part as that person. Needs a device sign-in (G7) |
| Nothing checks who is speaking | The officer has to |
| Recordings are not encrypted (M1-02) | Whoever reads the disk hears them |
| No `https://` or `wss://` here | Everything runs on one computer. Both are needed before anything else |
| Free-tier Gemini may use what it is sent | Synthetic or acted audio only |

**This is not ready for real calls.**

## Other open items

- The API does not check the schema version. Run `alembic upgrade head` first.
- Constraints from `0001` have doubled names, such as `calls_calls_status_check_check`. They work.
- Row-level security is on `calls` only.

The rest of this document is the review as first written.

## Confirmed issues (before the fixes)

| ID | Severity | Issue |
|---|---|---|
| R1 | High | Uploading a recording again cannot repair a damaged or missing original. The new good copy is deleted, the call goes back to `queued`, and the bad file stays |
| R2 | High | `check_role` is skipped if the database is down when the API starts. The API then served an upload while connected as superuser |
| R3 | High | The development sign-in can be switched on anywhere by `DEV_AUTH=true`. It checks only the connecting address, so behind a proxy on the same machine a public request was accepted |
| R4 | Medium | `check_role` accepts a role that is a member of the table owner. That role saw all prisons |
| R5 | Medium | The API and worker roles can choose `seq` in `audit_log`. One high number makes later entries chain to it, forking the chain |
| R6 | Medium | Those roles can add entries with any actor and time, or a junk hash that breaks verification for good |
| R7 | Medium | Both roles can read the audit log of every prison |
| R8 | Medium | Nothing verifies the chain outside the tests, and no copy of the latest hash is kept. Removing the newest entries, or rewriting the chain, passes verification |
| R9 | Medium | A call can name another prison's inmate, another inmate's contact, or a contact with no inmate. Nothing writes these columns yet |
| R10 | Medium | Both roles can update every column of `calls`. The worker can move calls to another prison, and the API can rewrite the stored hash or authority reference |
| R11 | Medium | A second upload of the same audio under the same order returns the first call and silently drops the new `recordedAt` |
| R12 | Low | A differently typed authority reference (`o1`, `O1`) creates a second call for the same audio |

## Duplicate uploads

The index `(prison_id, audio_sha256, authority_ref)` treats identical bytes as
the same call. Two real conversations are very unlikely to give identical
files, but silent or unanswered recordings and test tones can. One authority
reference may also cover many calls. The bytes identify a file, not a call.

### Proposed: an idempotency key

- The client sends `Idempotency-Key` (a UUID), one per upload the officer means
  to make, and the same one on every retry.
- New columns `calls.upload_key` and `calls.request_hash`. The hash covers the
  audio hash, authority reference, `recordedAt` as sent, and officer.

| Request | Result |
|---|---|
| Same key, same request | The same call. A failed call is retried |
| Same key, different request | 409 |
| New key, audio already in this prison | 409 with the existing call, unless `confirmSeparate=true`, which is audited |
| New key, new audio | A new call |

A lock on prison and audio hash stops two new keys passing the third check at once.

```sql
ALTER TABLE calls ADD COLUMN upload_key uuid, ADD COLUMN request_hash text;
ALTER TABLE calls ADD CONSTRAINT calls_upload_key_check
  CHECK ((upload_key IS NULL) = (request_hash IS NULL));
DROP INDEX calls_upload_dedupe_key;
CREATE UNIQUE INDEX calls_upload_key_key ON calls (prison_id, upload_key);
CREATE INDEX calls_prison_id_audio_sha256_idx ON calls (prison_id, audio_sha256);
```

This changes the API contract. Existing rows keep a null key.

## Proposed: same-prison references (R9)

```sql
ALTER TABLE inmates ADD CONSTRAINT inmates_id_prison_id_key UNIQUE (id, prison_id);
ALTER TABLE approved_contacts
  ADD CONSTRAINT approved_contacts_id_inmate_id_key UNIQUE (id, inmate_id);
ALTER TABLE calls DROP CONSTRAINT calls_inmate_id_fkey,
  DROP CONSTRAINT calls_contact_id_fkey,
  ADD CONSTRAINT calls_inmate_prison_fkey FOREIGN KEY (inmate_id, prison_id)
    REFERENCES inmates (id, prison_id),
  ADD CONSTRAINT calls_contact_inmate_fkey FOREIGN KEY (contact_id, inmate_id)
    REFERENCES approved_contacts (id, inmate_id),
  ADD CONSTRAINT calls_contact_needs_inmate_check
    CHECK (contact_id IS NULL OR inmate_id IS NOT NULL);
```

The check is needed because PostgreSQL skips a composite foreign key when any
of its columns is null.

- A transferred inmate would get a new row in the new prison.
- `approved_contacts.verified_by` needs a same-prison trigger when contacts are
  built. A foreign key would stop officers being transferred.
- Before the API reads `inmates` or `approved_contacts`, add row-level security
  to them.

## Proposed: permissions (R5, R7, R10, part of R6)

```sql
REVOKE INSERT, SELECT ON audit_log FROM vigilvoice_api, vigilvoice_worker;
GRANT INSERT (at, actor, action, object, detail, prev_hash, hash)
  ON audit_log TO vigilvoice_api, vigilvoice_worker;
GRANT SELECT (seq, hash) ON audit_log TO vigilvoice_api, vigilvoice_worker;
CREATE UNIQUE INDEX audit_log_prev_hash_key ON audit_log (prev_hash);
REVOKE UPDATE ON calls FROM vigilvoice_api, vigilvoice_worker;
GRANT UPDATE (status, failure_reason, failed_at) ON calls
  TO vigilvoice_api, vigilvoice_worker;
```

All proposed SQL ran on a disposable database. The bad inserts and updates were
refused, and `audit.append` still worked. It would become migration `0002`.
Later milestones must grant the further columns they write.

## Proposed: code changes

| For | Change |
|---|---|
| R1 | On a repeat upload, if the stored original is missing or fails its hash, replace it with the new copy and audit that |
| R2, R4 | Check the role on every new database connection, including inherited membership of the owner, a superuser or a `BYPASSRLS` role |
| R3 | Require `APP_ENV=development` (default `production`), and refuse to start otherwise when `DEV_AUTH` is on. Require a localhost `Host` and no forwarding headers |
| R8 | A `verify_audit` command, and a regular copy of the latest `seq` and `hash` to a place the database owner cannot write (place to be decided) |
| R11 | Covered by the idempotency key |
| R12 | Covered by the "audio already in this prison" check |

The R3 change narrows the risk. A proxy that rewrites `Host` and removes the
headers would still pass. Only real sign-in (G7) closes it.

## What the audit log does and does not protect

The app roles cannot update, delete or truncate entries. Triggers also stop an
ordinary `UPDATE`, `DELETE` or `TRUNCATE` by the owner. Thirty concurrent
writers produced one unbroken chain.

It is **not immutable**. A database owner or superuser can disable or drop the
triggers, set `session_replication_role = replica`, drop the table, or edit the
files and backups. The hash uses no secret key, so they can also recompute the
whole chain. The chain shows careless or partial edits, not a deliberate
rewrite. The development database's owner is `postgres`, a superuser.

## Limits that remain after these fixes

- `DEV_AUTH` is not authentication: anyone who can reach it can claim any staff number.
- Row-level security guards against query mistakes. The API role sets its own
  prison, so SQL injection or a compromised API can read every prison.
- A compromised app can still add false, correctly chained audit entries.
- The API role can read every prison's officers.
- A role that holds advisory lock 7 can stall all audited writes.
- Two workers could process one call at once. Run one worker.
- Audio is unencrypted, with no malware scan. Refused access is not logged (G12).
