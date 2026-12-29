# Proposal: bring recorded audio, alerts and the dashboard together

**Not adopted. Nothing here runs by itself.** It needs the team's approval, because it joins two
branches and, separately, changes Module 02 files.

*Revised on 29 December, after `22e560c` on `feature/recorded-audio` left `0008` to alerts. The first
version of this proposal moved alerts to `0010`. Do not use it.*

> **Out of date since `feature/live-audio` (`2ff507e`), 29 December.** That branch uses `0011` for live
> recordings, so `dashboard_access.py` should become `0012`. It also fixes what patch 3 fixes. Patch 4 still
> applies to it and is needed. Patch 5 is needed but must be rewritten. Patch 1 must be made again. See
> [Open issues](../../../VIGILVOICE_DOCS/02_MODULE_2_LIVE_MONITORING/OPEN_ISSUES.md).

## The order

| Number | Change | From |
|---|---|---|
| `0001` to `0007` | Unchanged | `main` |
| `0008` | Alerts, unchanged | Module 04 |
| `0009` | Officer sign-in. One line changes: it follows `0008` instead of `0007` | Recorded audio |
| `0010` | Reprocessing, unchanged | Recorded audio |
| `0011` | Audit log viewer and closing accounts | `../dashboard_access.py` |

This is the case in CONTRIBUTING.md where Module 04 joins the chain first.

## What each approval covers

| File | Changes | Owner to ask |
|---|---|---|
| `1_merge_resolution.patch` | Settles the conflicts in `api.py`, `auth.py` and `conftest.py` | Recorded audio, shared backend |
| `2_alerts_sign_in.patch` | One alert test that expected no sign-in | Module 04 |
| `adopt_alerts.py`, `test_migration_paths.py` | Adds alerts to a database that ran only recorded audio | Shared backend |
| `../dashboard_access.py` | The two new database permissions in `0011` | Shared backend |
| `3_live_startup_race.patch` | Speech before capture is confirmed waits up to 5 seconds, unsent, instead of ending transcription for the call | Module 02 |
| `4_sign_out_ends_feed.patch` | Live updates end within 30 seconds after an officer's last session ends | Module 02 |
| `5_quiet_session_close.patch` | When Google closes a quiet session, only that session is replaced. Today transcription stops for **every** call for 10 minutes | Module 02 |

Patches 3 and 5 are independent of the merge in content, and are the most useful for a live
demonstration.

## Try it without risk

This builds the merged backend in a new folder. It makes no commit and contacts no server.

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
- **From recorded audio** (sign-in, but no alerts): the upgrade fails at `0011` and changes nothing,
  because alerts never ran. Do this once:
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
| Empty | Reaches `0011` |
| `0007`, `0008` with alerts, merged `0009` and `0010` | Direct upgrade |
| Recorded audio's `0009` and `0010`, without alerts | After adoption |
| The same two under their old numbers, `0008` and `0009` | After the stamp and adoption |
| Adoption while services are running, or of the wrong database | Refused |

This order has not been tried on a copy of a real development database. The first version was.

Merged backend without the Module 02 fixes: 544 passed, 1 skipped as intended. With them, the files
they touch: 110 passed. The browser flows were run on the first version, not on this order.
