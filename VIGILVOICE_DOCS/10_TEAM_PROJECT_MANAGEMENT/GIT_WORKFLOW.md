# Git workflow

> **Proposed.** The specification covers only the checks before a merge. The team's
> current branch list and rules are in [CONTRIBUTING.md](../../CONTRIBUTING.md), which
> takes priority over this page.

## Branches

`main` always works and can be demonstrated. Each module has a branch
(`feature/module-03-ai-detection`, `feature/module-04-alerts`,
`feature/module-05-dashboard`, `feature/mobile-app`). For a task, branch from your
module's branch:

```text
feature/module-04-alerts-escalation
fix/G1-live-leg-hang
docs/update-severity-table
```

Merge within a day or two, through a reviewed pull request. Long branches cause painful
merges late in a hackathon.

## Commits

Say what changed, and start with the task number:

```text
M1-01 Add recording upload with authority check
```

## Before merging

- [ ] `mypy --strict vigilvoice` and `pytest` pass
- [ ] The dashboard builds, if the API or dashboard changed
- [ ] Another person has read it
- [ ] Documents match the new behaviour
- [ ] No keys, recordings or personal data are included

Get a second review for the call gate, permissions, audit log, database migrations and severity rules.

## Never commit

```text
.env
*.wav
*.mp3
*.m4a
*.ogg
node_modules/
.next/
out/
__pycache__/
.venv/
```

Keep test recordings in shared storage, not in Git. If a key is committed, replace it at once. Deleting it from the latest version is not enough, because it stays in the history.

## Migrations

Only one person at a time adds an Alembic migration. Claim the next number with the team first (see [CONTRIBUTING.md](../../CONTRIBUTING.md#database-migrations)). Never edit one that others have already run. Add another.

## Before the demo

Tag the version you rehearsed, for example `demo-1`, and present that version. After that, merge only fixes for problems found in rehearsal.
