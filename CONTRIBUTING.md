# Contributing to VIGILVOICE

For a 36-hour hackathon team. Getting set up: [TEAM_SETUP.md](TEAM_SETUP.md).

## Branches

| Branch | For |
|---|---|
| `main` | The stable default branch. It must always run and be demonstrable. **No direct commits** |
| `feature/recorded-audio` | The original backend work (Modules 1 to 3). On `main`; kept for history |
| `feature/live-audio` | Module 2: live calls. On `main` |
| `feature/module-03-ai-detection` | Module 3 changes and fixes |
| `feature/module-04-alerts` | Module 4: alerts and incidents |
| `feature/module-05-dashboard` | Module 5: officer dashboard (Next.js) |
| `feature/ui-police-portal` | Module 3 threat reports, three languages and the dashboard's new look |
| `feature/mobile-app` | Calling app |
| `feature/sip-pbx-setup` | Option 2, Phase 1: a test telephone exchange (`deploy/asterisk`) |
| `feature/sip-live-audio` | Option 2, Phase 2: phones on that exchange in a live call (`sip_bridge.py`) |
| `feature/sip-ai-multi-call` | Option 2, Phase 3: several calls at once, with transcription and alerts |
| `feature/sip-dashboard-mvp` | Option 2, Phase 4: those calls on the officer dashboard |

- Work on the branch for your module. For a larger task, branch from it
  (`feature/module-04-alerts-escalation`) and merge back.
- Bring `main` into your branch often (`git pull origin main`), so conflicts stay small.
- Merge into `main` only through a **pull request** that someone else has reviewed.
- Never force-push a shared branch. Never delete someone else's branch.

## Commits

Start with the task number from the module's `DEVELOPMENT_TASKS.md`, and say what
changed:

```text
M4-02 Create alerts from reviewed-severity detections
```

## Before opening a pull request

Run from `backend/`:

```powershell
.\.venv\Scripts\python -m pytest
.\.venv\Scripts\python -m mypy --strict vigilvoice migrations tests
```

- Say in the pull request which tests you ran and their result, including failures
  and skips. Do not report a test as passing unless you ran it.
- `test_browser_call.py` measures real audio to a tenth of a second. Run it alone: on a busy computer its times are off.
- `test_e2e_dashboard.py`, `test_e2e_kannada.py` and `test_e2e_languages.py` need a dashboard built from the same version (`npm run build` in `dashboard/`).
- One test is intermittent ([PROJECT_STATUS.md](PROJECT_STATUS.md#test-status)). Any other
  failure is yours to explain.
- Update the documents that describe what you changed.
- Check that no key, password, recording or personal data is included
  (`git diff --staged`).

A second reviewer is required for changes to the call gate, permissions and
row-level security, the audit log, database migrations, and the severity rules.

## Database migrations

- Migrations live in `backend/migrations/versions/`. `0001` to `0007` and `0009` to `0011` are on `main`.

  | Number | For | Branch |
  |---|---|---|
  | `0008` | Module 4, alerts and incidents | `feature/module-04-alerts` |
  | `0009` | Officer sign-in | `main` |
  | `0010` | Module 1, reprocessing | `main` |
  | `0011` | Module 2, the recording of a live call | `main` |
  | `0012` | Proposed, not approved: dashboard audit viewer and closing accounts | `backend/proposals/` |
  | `0013` | Module 3, what a finding is made of (`detections.details`). Awaiting a second reviewer | `feature/live-audio` |
  | `0014` | Two AI providers: the worker may correct provider names (rights only). Awaiting a second reviewer | `feature/live-audio` |
  | `0015` | Module 2 and 3, code words and the state of each side of a live call | `main` |
  | `0016` | Module 3, severity `info` | `main` |
  | `0017` | Module 3, conversation report and second analysis. **Needs a second reviewer** | `feature/ui-police-portal` |
  | `0018` | Module 3, reports in Kannada and Hindi: one new table. **Needs a second reviewer** | `feature/ui-police-portal` |
  | `0019` | Module 3, how the voice sounds: one new table. **Needs a second reviewer** | `feature/ui-police-portal` |

- **Claim the next number with the team before writing one**, by adding it here.
- `0009` to `0011` reached `main` first, so Module 4 joined the chain: `0008_alerts.py` has
  `down_revision = "0011"`. `alembic heads` must then print one line. Chained this way, `0008`
  upgraded and downgraded cleanly on an empty test database.
- **If your database is already at `0008`**, back it up and run `alembic downgrade 0007`
  *before* you pull that change, then `alembic upgrade head` after it. Otherwise Alembic would treat
  `0009` to `0011` as applied and never run them. The downgrade refuses once an alert exists;
  in that case use a fresh development database.
- `0009` and `0010` were pushed as `0008` and `0009` for a few hours on 29 December. If
  you ran them on a local database then, correct its version once: `alembic stamp 0009`
  if it says `0008`, or `alembic stamp 0010` if it says `0009`.
- `0013` follows `0008`, and each number up to `0019` follows the one before it. If the proposed `0012` is adopted, it must follow `0019`.
- **If you ran `feature/ui-police-portal` before it took in `main`:** its `0014`, `0015` and `0016` are now `0017`, `0018` and
  `0019`. Alembic cannot tell the old ones from those on `main`, so do not upgrade that database: make a new one.
- Never edit a migration that is already on `main`. Add a new one.
- Each migration needs an upgrade, a downgrade (or a downgrade that refuses safely,
  as `0006` to `0008` do), and a test.
- Give new tables row-level security by `prison_id`, and grant the API and worker
  roles only what they need.

## Shared API contracts

[API_CONTRACTS.md](API_CONTRACTS.md) lists every implemented endpoint and event that
another module uses.

- **Do not change an implemented contract without the team's agreement.** Update that
  page in the same pull request.
- Add fields instead of renaming or removing them.
- Module 3 owns the detection data; Module 4 reads it and creates alerts; Module 5
  displays alerts and incidents.

## Rules that never bend

1. **AI detections are preliminary indicators, not proof.** Never add code that
   acts on a detection automatically: no automatic punishment, disciplinary step or
   statement of guilt. An authorised officer reviews every one.
2. Calls to an advocate are never recorded, transcribed or analysed.
3. A finding must quote words that exist in the transcript.
4. Severity comes from the fixed rules, never from a model's confidence.
5. Use only synthetic or acted audio and text, from people who have agreed.
6. **Never commit secrets.** No `.env` file, API key, database password, token,
   certificate, database dump or recording. If a key is committed, tell the team at
   once and replace the key: deleting the file does not remove it from Git history.

## Things not to touch

- Other projects' databases or containers on your machine. VIGILVOICE uses its own:
  `vigilvoice-pg` (port 5433) and `vigilvoice-livekit` (7880 to 7882), and for SIP tests
  `vigilvoice-pbx-asterisk-1` (5060, 5038 and 10000 to 10019).
- Another developer's database. Each developer runs their own.
