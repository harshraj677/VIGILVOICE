# Audit logs

*Specification: Sections 8 and 10.*

The audit log shows who did what and when. Each entry includes a hash of the one before, so a change to an old entry breaks the chain.

```python
async def audit(tx: Any, actor: str, action: str, obj: str) -> None:
    await tx.execute("SELECT pg_advisory_xact_lock(7)")     # one writer extends the chain
    prev = await tx.fetchval("SELECT hash FROM audit_log ORDER BY seq DESC LIMIT 1") or ""
    at = await tx.fetchval("SELECT now()")
    digest = hashlib.sha256(json.dumps(
        [prev, at.isoformat(), actor, action, obj]).encode()).hexdigest()
    await tx.execute("""INSERT INTO audit_log(at, actor, action, object, prev_hash, hash)
                        VALUES ($1,$2,$3,$4,$5,$6)""", at, actor, action, obj, prev, digest)
```

The table and its trigger are in [Database schema](../06_SHARED_BACKEND/DATABASE_SCHEMA.md).

## What to log

**Proposed** list. The specification names alert actions, viewing inmate names, private calls and refused access.

| Area | Actions |
|---|---|
| Sign-in | Success, failure, lockout, sign-out |
| Calls | Upload, open transcript, get audio link, search |
| Private calls | That one took place, its time and length. Nothing else |
| Alerts | Acknowledge, play, close, escalate, reopen |
| Personal data | Showing an inmate's name |
| Refusals | Attempts to open another prison's data, [G12](../PROJECT_STATUS.md#known-gaps-in-the-specification) |
| Administration | Users, roles, categories, authority orders, retention, severity rules |
| Exports | Who exported which report |

Never put transcript text, passwords, tokens or keys in the log.

## Protection

- A trigger blocks `UPDATE` and `DELETE`.
- An advisory lock lets one writer extend the chain at a time.
- The latest hash is copied each day to a separate system.
- Only auditors can read the log.

The log is not immutable. A database owner or superuser can bypass the triggers and recompute the whole chain, which uses no secret key. Only a copy of the latest hash kept elsewhere would show that, and no such copy is made yet. The first migration blocks `TRUNCATE` and includes `detail` in the hash ([G14](../PROJECT_STATUS.md#known-gaps-in-the-specification)). Open issues are in [the security review](../../backend/docs/SECURITY_REVIEW.md).

## Checking the chain

For each entry in order of `seq`:

1. `prev_hash` must equal the previous entry's `hash`, or be empty for the first.
2. Recompute SHA-256 over the JSON list `[prev, at, actor, action, object]` and compare it with `hash`.

Use the same formatting as the writer: Python's default `json.dumps`, and `at` in UTC from `isoformat()`. Another time zone gives another hash. Compare the last hash with the daily copy too, or removed entries at the end will not be noticed.
