# Proposal: bring recorded audio, alerts and the dashboard together

**Not adopted. Nothing here runs by itself.** Joining Modules 04 to 08 with `main` needs a second reviewer.

*Made again on 29 December for `main` at `7ba230d`, which contains recorded audio and live audio. Earlier
versions of this proposal used other orders. Do not use them.*

## The order

As CONTRIBUTING.md on `main` says, Module 04 joins last. No migration on `main` changes.

| Order | Number | Change | From |
|---|---|---|---|
| 1 | `0001` to `0007`, `0009` to `0011` | Unchanged | `main` |
| 2 | `0008` | Alerts. One line changes: it follows `0011` instead of `0007` | Module 04 |
| 3 | `0012` | Audit log viewer and closing accounts. **Can be left out**: the two screens then say what is missing | `../dashboard_access.py` |

The first plan was `0008`, `0009`, `0010`, `0011`, `0012`. It also worked, but needs a change to `0009`, which is
now on `main`.

## What each approval covers

| File | Changes | Owner to ask |
|---|---|---|
| `1_merge_resolution.patch` | Settles all 11 conflicts: `api.py`, `auth.py`, `conftest.py` and eight documents | Shared backend, Modules 01 and 02 |
| `2_alerts_sign_in.patch` | One alert test that expected no sign-in | Module 04 |
| `test_migration_paths.py` | Tests of every starting point | Shared backend |
| `../dashboard_access.py` | The two new database permissions in `0012` | Shared backend |
| `4_sign_out_ends_feed.patch` | Live updates end within 30 seconds after an officer's last session ends | Module 02 |
| `5_quiet_session_close.patch` | When Google closes a quiet session, only that session is replaced. Today transcription stops for **every** call for 10 minutes | Module 02 |

Without patch 5, one quiet call can switch off transcription everywhere, so it matters most for a live
demonstration. It helps only after some session has returned a line: until then, a close with code 1008 is
still taken for a refused key. Patch 3 is gone, because `main` fixes that fault itself.

## Try it without risk

This builds the merged backend in a new folder. It uses the committed state of this
branch, makes no commit and contacts no server.

```sh
sh backend/proposals/integration/try.sh /path/to/new-folder               # what can merge after review
sh backend/proposals/integration/try.sh /path/to/new-folder --with-proposals   # and 0012, patches 4 and 5
```

Then add a `backend/.env` there and run the tests. They create and drop their own databases.

## Existing development databases

Stop VIGILVOICE and back up first:
`docker exec vigilvoice-pg pg_dump -U postgres -d vigilvoice -Fc -f /tmp/before.dump`, then
`docker cp vigilvoice-pg:/tmp/before.dump var/backups/before.dump`

- **From `main`** (`0007` to `0011`): `python -m alembic upgrade head`.
- **From Module 04** (`0008`, no sign-in tables): run `python -m alembic downgrade 0007` **before** pulling the
  merged code, then `python -m alembic upgrade head` after it. The downgrade refuses if there is an alert; use a
  fresh development database then. If the first step is skipped, Alembic reports no problem, but the API refuses to
  start because tables are missing.

Then run `python -m vigilvoice.check`.

## Tested

On throwaway databases, with synthetic rows. Every path ends with the same schema, every kept row
unchanged and the audit chain intact, with and without `0012`.

| Start | Result |
|---|---|
| Empty, `0007`, `0009`, `0010`, `0011`, merged `0008` | Direct upgrade |
| Module 04's `0008`, without alerts | After the downgrade to `0007` |
| Module 04's `0008`, with alerts | The downgrade refuses and changes nothing |
| Module 04's `0008`, downgrade skipped | The API does not start, and says why |

The order has not been tried on a copy of a real development database. For the test results of the merged code,
see the pull request.
