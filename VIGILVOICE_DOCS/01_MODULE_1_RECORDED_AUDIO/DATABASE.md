# Recorded audio database use

*Specification: Section 8. The full schema is in [Database schema](../06_SHARED_BACKEND/DATABASE_SCHEMA.md).*

## `calls`

One row per recording.

| Column | Value for an upload |
|---|---|
| `source` | `upload` |
| `prison_id` | The uploading officer's prison |
| `inmate_id`, `contact_id` | Empty unless known |
| `authority_ref` | Required, because `monitored` is true |
| `monitored` | `true` |
| `started_at` | When the call took place, or the upload time if unknown |
| `audio_key` | Object store key of the original |
| `audio_sha256` | Hash of the original |
| `delete_after` | From the retention period in [Data privacy](../08_SECURITY_PRIVACY/DATA_PRIVACY.md) |
| `status` | See [Recorded audio workflow](WORKFLOW.md) |

## `segments`

One row per stretch of speech.

- `start_ms` and `end_ms` count from the start of the whole recording, not of a split part.
- `asr_model` records which model wrote the text.
- `tsv` is filled in by PostgreSQL and used for search.

## Example search

**Proposed.** It always filters by prison:

```sql
SELECT s.call_id, s.id, s.start_ms, s.text
FROM segments s JOIN calls c ON c.id = s.call_id
WHERE c.prison_id = $1
  AND s.tsv @@ websearch_to_tsquery('simple', $2)
ORDER BY c.started_at DESC, s.start_ms
LIMIT 50;
```

Deleting a call removes its segments, but fails if the call has alerts. See [G10](../PROJECT_STATUS.md#known-gaps-in-the-specification).
