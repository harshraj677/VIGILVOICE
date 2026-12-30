# Proposals that need approval

**Nothing here runs by itself.** Each one is tested on the merged code.

| File | Changes | Who approves |
|---|---|---|
| `dashboard_access.py` | Migration `0012`, after `0019`: the audit log viewer and closing accounts. Until then, those two screens say what is missing | Shared backend |
| `monitoring_authority.py` | A migration, after `0012`. **It needs a new number before use: `0013` is now taken** by `0013_detection_details.py`. Adds a register of monitoring orders that can be revoked, and a database rule against monitoring a privileged contact. **Enter the orders before use:** with an empty register no call is monitored | Shared backend, Module 02 |
| `4_sign_out_ends_feed.patch` | **Replaced by Module 08.** `live_ws.py` now ends the feed about 5 seconds after its own session ends, not only after the officer's last one. Do not apply both | |
| `5_quiet_session_close.patch` | When Google closes a quiet session, only that session is replaced. Today transcription stops for **every** call for 10 minutes | Module 02 |

Patch 5 helps only after some session has returned a line. Until then, a close with code 1008 is still taken for a
refused key.

**Migrations `0013` to `0019` follow `0008` in order.** Before either migration here is used, change its
`down_revision` (`0012` after `0019`), or `alembic heads` prints two lines.

To try them, from the repository root:

```sh
git apply backend/proposals/5_quiet_session_close.patch
cp backend/proposals/dashboard_access.py backend/migrations/versions/0012_dashboard_access.py
```

## Existing development databases

The order is `0001` to `0007`, `0009` to `0011`, then `0008` and `0013` to `0019`. Stop VIGILVOICE and back up first.

- **From `main`:** `python -m alembic upgrade head`.
- **From Module 04 before it took in `main`** (`0008`, no sign-in tables): run `python -m alembic downgrade 0007`
  **before** pulling, then `python -m alembic upgrade head`. The downgrade refuses if there is an alert; use a fresh
  development database then. If this is skipped, Alembic reports no problem, but the API refuses to start.

`backend/tests/test_migration_paths.py` tests each of these.
