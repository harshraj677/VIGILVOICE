# Proposal: bring recorded audio, alerts and the dashboard together

**Not adopted. Nothing here runs by itself.** It needs the team's approval, because it joins two
branches and, separately, changes Module 02 files.

*Made again on 29 December for `feature/live-audio` (`2ff507e`), which contains all of
`feature/recorded-audio`. Earlier versions of this proposal used other numbers. Do not use them.*

## The order

| Number | Change | From |
|---|---|---|
| `0001` to `0007` | Unchanged | `main` |
| `0008` | Alerts, unchanged | Module 04 |
| `0009` | Officer sign-in. One line changes: it follows `0008` instead of `0007` | Recorded audio |
| `0010` | Reprocessing, unchanged | Recorded audio |
| `0011` | Recording of a live call, unchanged | Live audio |
| `0012` | Audit log viewer and closing accounts. **Can be left out**: the two screens then say what is missing | `../dashboard_access.py` |

This is the case in CONTRIBUTING.md (on `feature/live-audio`) where Module 04 joins the chain first.
The one changed line is in a migration that is already pushed, so it needs approval.

## What each approval covers

| File | Changes | Owner to ask |
|---|---|---|
| `1_merge_resolution.patch` | Settles all 11 conflicts: `api.py`, `auth.py`, `conftest.py` and eight documents | Recorded and live audio, shared backend |
| `2_alerts_sign_in.patch` | One alert test that expected no sign-in | Module 04 |
| `adopt_alerts.py`, `test_migration_paths.py` | Adds alerts to a database that ran only recorded or live audio | Shared backend |
| `../dashboard_access.py` | The two new database permissions in `0012` | Shared backend |
| `4_sign_out_ends_feed.patch` | Live updates end within 30 seconds after an officer's last session ends | Module 02 |
| `5_quiet_session_close.patch` | When Google closes a quiet session, only that session is replaced. Today transcription stops for **every** call for 10 minutes | Module 02 |

Without patch 5, one quiet call can switch off transcription everywhere, so it matters most for a live
demonstration. It helps only after some session has returned a line: until then, a close with code 1008 is
still taken for a refused key. Patch 3 is gone, because `feature/live-audio` fixes that fault itself.

## Try it without risk

This builds the merged backend in a new folder. It uses the committed state of this
branch, makes no commit and contacts no server.

```sh
sh backend/proposals/integration/try.sh /path/to/new-folder               # without the Module 02 fixes
sh backend/proposals/integration/try.sh /path/to/new-folder --module-02   # with them
```

Then add a `backend/.env` there and run the tests. They create and drop their own databases.

## Existing development databases

Stop VIGILVOICE and back up first:
`docker exec vigilvoice-pg pg_dump -U postgres -d vigilvoice -Fc -f /tmp/before.dump`, then
`docker cp vigilvoice-pg:/tmp/before.dump var/backups/before.dump`

- **From `main` or Module 04** (`0007`, or `0008` with alerts): `python -m alembic upgrade head`.
- **From recorded or live audio** (`0009` to `0011`, sign-in but no alerts): do this once, **also if
  `upgrade head` reports no problem**. Without `0012` it does nothing and says nothing; the API then
  refuses to start because the alert tables are missing. With `0012` it fails and changes nothing.
  1. `python tools/adopt_alerts.py` says whether it can be adopted, or which `alembic stamp` it needs
     first if it ran the old numbers.
  2. `python tools/adopt_alerts.py --apply`
  3. `python -m alembic upgrade head`

Then run `python -m vigilvoice.check`.

## Tested

On throwaway databases, with synthetic rows. Every path ends with the same schema, every row
unchanged and the audit chain intact.

| Start | Result |
|---|---|
| Empty | Reaches the newest migration |
| `0007`, `0008` with alerts, merged `0009`, `0010` and `0011` | Direct upgrade |
| `0009`, `0010` or `0011` from the other branches, without alerts | After adoption |
| The first two under their old numbers, `0008` and `0009` | After the stamp and adoption |
| Adoption while services are running, or of the wrong database | Refused |

All were run with and without `0012`. The order has not been tried on a copy of a real development database.
For the test results of the merged code, see the pull request.
