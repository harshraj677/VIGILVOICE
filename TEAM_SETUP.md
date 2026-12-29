# Team setup

Getting a working copy of VIGILVOICE, from nothing to passing tests. About 20 minutes.

The commands are **PowerShell on Windows**, as tested on this project. macOS and Linux
notes follow each step; they have **not** been tested here.

You need: **Git**, **Python 3.13**, **Docker Desktop** (running).

## 1. Clone the repository

```powershell
git clone https://github.com/harshraj677/VIGILVOICE.git vigilvoice
cd vigilvoice
```

## 2. Create your feature branch

Use your module's branch (see [CONTRIBUTING.md](CONTRIBUTING.md#branches)):

```powershell
git fetch origin
git switch feature/module-04-alerts        # or your module's branch
git pull
```

For a task of your own, branch from it: `git switch -c feature/module-04-alerts-queue`.

## 3. Install backend dependencies

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
```

macOS/Linux: `python3.13 -m venv .venv`, then use `.venv/bin/python` wherever these
steps say `.\.venv\Scripts\python`.

## 4. Configure your environment

```powershell
Copy-Item .env.example .env
Copy-Item ..\deploy\.env.example ..\deploy\.env
```

macOS/Linux: `cp .env.example .env` and `cp ../deploy/.env.example ../deploy/.env`.

Then edit both files. **Choose your own values; never copy anyone else's `.env`, and
never commit yours.**

| File | Setting | Value |
|---|---|---|
| `deploy/.env` | `POSTGRES_PASSWORD` | A password of your choice (letters, digits, `-`, `_`) |
| `deploy/.env` | `LIVEKIT_KEYS` | `devkey: <a secret of 32 or more characters>` |
| `backend/.env` | `MIGRATION_DATABASE_URL`, `TEST_DATABASE_URL` | Replace `CHANGE_ME` with your `POSTGRES_PASSWORD` |
| `backend/.env` | `DATABASE_URL`, `WORKER_DATABASE_URL` | Replace `CHANGE_ME` with a password for each app role (you choose) |
| `backend/.env` | `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | The same key and secret as `LIVEKIT_KEYS` |
| `backend/.env` | `GEMINI_API_KEY` | Optional. Your **own** key; see step 8 |

PostgreSQL keeps the first password it is given in its data volume, so changing
`POSTGRES_PASSWORD` later has no effect.

## 5. Start your development database

There is **no shared development database**. Each developer runs their own, in
Docker, on their own machine:

```powershell
docker compose -f ..\deploy\compose.yaml up -d --wait
```

This starts `vigilvoice-pg` on `127.0.0.1:5433` and `vigilvoice-livekit` on ports 7880 to
7882. It does not touch other databases or containers you may have.

## 6. Run migrations safely

```powershell
.\.venv\Scripts\python -m vigilvoice.setup_db           # creates the two app roles
.\.venv\Scripts\python -m alembic upgrade head          # applies all of them
.\.venv\Scripts\python -m alembic current               # should print 0008 (head): it is the last
.\.venv\Scripts\python -m vigilvoice.setup_db --dev-officer TEST-001 --prison prison-a
```

When you later pull a new migration, back up your database first, then upgrade:

```powershell
mkdir var\backups -Force
docker exec vigilvoice-pg pg_dump -U postgres -d vigilvoice -Fc -f /tmp/before.dump
docker cp vigilvoice-pg:/tmp/before.dump var\backups\before.dump
.\.venv\Scripts\python -m alembic upgrade head
```

`backend/var/` is ignored by Git, so backups are never committed. Do not run
`alembic downgrade` unless you mean to; some downgrades refuse once data exists.

## 7. Run the tests

```powershell
.\.venv\Scripts\python -m pytest
.\.venv\Scripts\python -m mypy --strict vigilvoice migrations tests
```

The tests create and drop their own databases (`vigilvoice_test_…`) and some temporary
roles, so run them only against your development server. Expect 17 skipped tests (real
Google calls) and no failures. The LiveKit tests need the `vigilvoice-livekit` container
running, and the browser tests Chrome or Edge.

## 8. Start the backend

```powershell
$env:APP_ENV = "development"; $env:DEV_AUTH = "true"
.\.venv\Scripts\python -m vigilvoice.serve
```

The API is on `http://127.0.0.1:8000` (`/openapi.json` lists the endpoints). Send the
header `x-dev-officer: TEST-001`. This development sign-in works only on your own
machine and is **not authentication**.

Live calls can be made in the browser at `http://127.0.0.1:8000/call`, after
`.\.venv\Scripts\python -m vigilvoice.officers set-password TEST-001`.

To check the settings, or to start the API, the workers and the built dashboard together
(tried on macOS only):

```powershell
.\.venv\Scripts\python -m vigilvoice.check
.\.venv\Scripts\python -m vigilvoice.dev        # Ctrl+C stops it
```

Or start the workers yourself, each in its own terminal:

```powershell
.\.venv\Scripts\python -m vigilvoice.worker live        # live calls
.\.venv\Scripts\python -m vigilvoice.worker detection   # needs DETECTION_ENABLED=true and GEMINI_API_KEY
```

Gemini is optional. If you use it, create **your own** key, use only synthetic or acted
material (the free tier may use what you send), and never paste a key into code,
documents, issues or chat. Real-Google tests: `$env:VIGILVOICE_REAL_GEMINI = "1"`, then
`.\.venv\Scripts\python -m pytest tests\test_gemini_real.py -s`. They use your quota.

Worked examples (upload, live call, detections): [backend/README.md](backend/README.md).

## 9. Follow module ownership

| Area | Branch | Start with |
|---|---|---|
| Module 2: live calls | `feature/live-audio` | [Task list](VIGILVOICE_DOCS/02_MODULE_2_LIVE_MONITORING/DEVELOPMENT_TASKS.md), [design](backend/docs/LIVE_MONITORING.md) |
| Module 3: detection | `feature/module-03-ai-detection` | [Task list](VIGILVOICE_DOCS/03_MODULE_3_AI_DETECTION/DEVELOPMENT_TASKS.md), [design](backend/docs/THREAT_DETECTION.md) |
| Module 4: alerts and incidents | `feature/module-04-alerts` | [Task list](VIGILVOICE_DOCS/04_MODULE_4_ALERT_INCIDENT/DEVELOPMENT_TASKS.md), [contracts](API_CONTRACTS.md#module-4-alerts-and-incidents) |
| Module 5: dashboard | `feature/module-05-dashboard` | [Task list](VIGILVOICE_DOCS/05_MODULE_5_OFFICER_DASHBOARD/DEVELOPMENT_TASKS.md), [implemented contracts](API_CONTRACTS.md) |
| Calling app | `feature/mobile-app` | [Task list](VIGILVOICE_DOCS/07_MOBILE_APPLICATION/DEVELOPMENT_TASKS.md) |

Owners are recorded in
[Team assignment](VIGILVOICE_DOCS/10_TEAM_PROJECT_MANAGEMENT/TEAM_ASSIGNMENT.md).
Agree contract changes and migration numbers with the team
([CONTRIBUTING.md](CONTRIBUTING.md)).

## 10. Submit a pull request

```powershell
git status                      # check nothing unexpected is included
git diff --staged               # no keys, passwords, recordings or dumps
git add <the files you changed>
git commit -m "M4-01 Short description of the change"
git push -u origin <your branch>
```

Then open a pull request into `main` on GitHub, say which tests you ran and their
results, and ask a teammate to review it.
