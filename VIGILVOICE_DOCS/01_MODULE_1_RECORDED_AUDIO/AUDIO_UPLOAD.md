# Audio upload

*Specification: Sections 5 and 10.*

## Accepted files

| Rule | Value |
|---|---|
| Formats | WAV, MP3, M4A, OGG |
| Largest size | 500 MB |
| Type check | Read the file's contents, not its extension |
| Malware scan | Before conversion |

## What the officer must supply

- the **authority reference** that permits analysing this recording
- a **declaration** that it is not a legal call

The form does not submit without both. The server checks them again, because the browser can be bypassed. An uploaded call is stored with `monitored = true`, and the database refuses that without an authority reference.

## Steps

1. Check the officer's role and prison.
2. Check the authority reference and declaration.
3. Check the size while receiving the file, and stop once it passes the limit.
4. Check the real file type.
5. Compute SHA-256 on the original and store it unchanged.
6. Create the `calls` row with `source = 'upload'` and `status = 'queued'`.
7. Add the job and return the call ID.
8. Write an audit entry.

Set the matching body limit in Nginx, or large files will be refused before they reach FastAPI.

## Messages to show

**Proposed** wording:

| Situation | Message |
|---|---|
| Unsupported type | This file is not a WAV, MP3, M4A or OGG recording. |
| Too large | This file is over 500 MB. Split it and upload the parts. |
| No authority | Enter the order that permits analysing this recording. |
| No declaration | Confirm that this is not a call with a lawyer. |
| Partly transcribed | Part of this recording could not be transcribed. The gaps are marked. |
