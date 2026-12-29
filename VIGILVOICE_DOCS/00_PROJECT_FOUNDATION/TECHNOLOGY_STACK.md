# Technology stack

*Specification: Sections 3 and 12, updated with the team's decisions of 29 December 2026.*

`CONFIRMED` means the team has chosen the technology. It does **not** mean that it has been installed or tested here. No integration has been run yet.

## Confirmed stack

| Area | Technology | Status |
|---|---|---|
| Dashboard | Next.js (static export), React, TypeScript | `CONFIRMED` |
| Dashboard styling | Tailwind CSS, shadcn/ui | `CONFIRMED`, new since the specification |
| Prisoner app | React Native with Expo, on Android | `CONFIRMED`. Expo is new since the specification |
| Backend | Python, FastAPI | `CONFIRMED` |
| AI | Google Gemini API through the `google-genai` SDK | `CONFIRMED`. Model names below are `PROPOSED` |
| Live audio | LiveKit and WebRTC | `CONFIRMED` |
| Database | PostgreSQL, SQLAlchemy, Alembic | `CONFIRMED`. SQLAlchemy is new since the specification |
| Queue and events | Redis, only for the uses listed below | `CONFIRMED` |
| Packaging and code hosting | Docker, GitHub | `CONFIRMED` |

The specification reports testing its code on Python 3.13, FastAPI 0.170, PostgreSQL 16, version 3.12 of Google's Python SDK and Next.js 16. Use these as starting versions, and pin exact versions in the repository.

## Supporting parts

These are not alternatives to the stack. The confirmed technologies cannot do these jobs.

| Part | Why it is needed | Status |
|---|---|---|
| ffmpeg | Converts MP3, M4A and OGG files. In the specification | Keep, inside the backend Docker image |
| Uvicorn, Pydantic | FastAPI runs on them | Keep |
| asyncpg | The driver SQLAlchemy uses for async PostgreSQL | Keep, under SQLAlchemy |
| Nginx | Serves the static dashboard and `/v1` on one domain. In the specification | Keep |
| Audio storage | The specification asks for an S3-compatible store, but names no product | `PROPOSED`: a private Docker volume for the prototype, behind a small storage interface. Never serve it directly |
| SIP trunk | Reaches an ordinary phone | `PENDING VERIFICATION`: provider, cost and number. Use a second browser for the demo |

## Where Redis is used

| Use | Reason |
|---|---|
| Job queue | A job must survive an API restart. FastAPI background tasks do not |
| Live event stream | Any API process can serve any dashboard, and a dashboard can catch up after a break |
| LiveKit phone line, if used | LiveKit's SIP setup guide runs with Redis, as does a multi-server LiveKit |

Do not use Redis for sessions, caching or permanent data.

## What the new choices change

### SQLAlchemy

The specification's code uses `asyncpg` directly, with `$1` parameters and an `asyncpg.Pool`. SQLAlchemy supports `asyncpg` through `postgresql+asyncpg://` and `create_async_engine()`.

`PROPOSED`:

- Use one async SQLAlchemy engine for everything. Do not open a second `asyncpg` pool.
- Treat the specification's database code as a reference and rewrite it. It will not run unchanged on a SQLAlchemy session.
- Keep the row lock, the conditional `UPDATE ... RETURNING` and the single transaction exactly as designed. They prevent two officers taking one alert.
- Write triggers, row-level security policies and generated columns in migrations by hand. Alembic's autogenerate documentation does not list triggers or policies among the things it detects.

### Expo

- LiveKit **does not work in Expo Go**. It needs a development build with `expo-dev-client`.
- It also needs the `@livekit/react-native-expo-plugin` and `@config-plugins/react-native-webrtc` plugins.
- An Android build needs the Android SDK or Expo's cloud build service. `PENDING VERIFICATION`: which one the team will use.
- Lock-task mode needs the device to be managed, with the app on its allowlist. `PENDING VERIFICATION` with Expo. For the demo, describe it instead of claiming it.

### Tailwind CSS and shadcn/ui

shadcn/ui has a standard Next.js installation, and its components become part of our own code. Check that the chosen components work with static export. Next.js static export does not support server actions, rewrites, or "Proxy", its current name for middleware.

## Gemini models

Checked against Google's documentation on 29 December 2026. **No model has been called.** The specification used documentation from early November, and Google has since released replacements.

| Setting | Specification | Current position | `PROPOSED` value |
|---|---|---|---|
| `ASR_FILE_MODEL` | `gemini-3.5-transcribe` | Called "previous-generation". No shutdown date announced | `gemini-transcribe-1` |
| `ASR_LIVE_MODEL` | `gemini-3.5-transcribe-live` | Replacement recommended. No shutdown date announced | `gemini-transcribe-live-1` |
| `CLASSIFIER_MODEL` | `gemini-3.5-flash` | Deprecated. Requests are sent to `gemini-3.6-flash` automatically | `gemini-3.8-flash` |

All three proposed models are listed as stable. Google lists structured output as supported on `gemini-3.8-flash`.

Keeping `gemini-3.5-flash` would also make our records wrong. Each alert stores the model that raised it, but a different model would have answered.

### Limits that changed

| Limit | Specification | `gemini-transcribe-1` |
|---|---|---|
| Longest file | 1 hour | 8 hours, including word times |
| Longest file with speaker separation | 30 minutes | **15 minutes** |
| Custom vocabulary with speakers or word times | Not allowed | Allowed |
| Python call | Not stated | `client.interactions.create`, not `generate_content` |

- **The planned 25 minute split is too long** for single-channel files, which need speaker separation. `PROPOSED`: split them at 14 minutes. See [G24](../PROJECT_STATUS.md#found-during-the-foundation-review).
- The live limit is still 10 minutes per session, so the 9 minute changeover stays. The live model still gives no speaker labels or word times.
- Kannada and Hindi are listed for both models. Tamil and Urdu are listed for neither.
- `PENDING VERIFICATION`: whether SDK version 3.12 supports these models and calls.

### Data use

Google's price tables say free-tier content **is** used to improve its products, and paid-tier content is not. Use a paid key, even for acted calls.

## Where Node.js appears

Next.js and Expo use Node.js as a build tool on developers' machines. It does not run in production. Nginx serves the dashboard as static files and passes `/v1` to FastAPI on the same domain.

## Local development

`PROPOSED`: Docker Compose runs PostgreSQL, Redis, LiveKit and the backend. The dashboard and app run directly on the developer's machine.

- LiveKit's development mode (`livekit-server --dev`) uses the fixed key `devkey` and secret `secret`. Never use it on a reachable server.
- It listens only on the same machine unless started with `--bind 0.0.0.0`.
- Browsers generally allow the microphone only on HTTPS or `localhost`. A demo across two laptops therefore needs HTTPS. `PENDING VERIFICATION` on the venue network, including whether it lets WebRTC audio through.

## Repository layout

```text
vigilvoice/
  backend/      Python: api, gate, live, upload, classify, detect, workers, migrations, tests
  dashboard/    Next.js: ten screens, static export
  mobile/       React Native: prisoner calling app
  deploy/       Nginx, LiveKit, PostgreSQL, Redis and object store settings
```

## Configuration

```ini
DATABASE_URL=postgresql+asyncpg://USER:PASSWORD@HOST:5432/vigilvoice
REDIS_URL=
DASHBOARD_ORIGIN=
AUDIO_STORAGE_PATH=
LIVEKIT_URL=
LIVEKIT_API_KEY=
LIVEKIT_API_SECRET=
GEMINI_API_KEY=
ASR_LIVE_MODEL=gemini-transcribe-live-1
ASR_FILE_MODEL=gemini-transcribe-1
CLASSIFIER_MODEL=gemini-3.8-flash
PROMPT_VERSION=v1
LIVE_WINDOW_SEGMENTS=40
BLIND_SAMPLE_PER_DAY=20
```

The model names and `AUDIO_STORAGE_PATH` are `PROPOSED`. If the team chooses an S3-compatible store, use the specification's `S3_ENDPOINT` and `S3_BUCKET` instead.

Never commit the real values. See [Security](../08_SECURITY_PRIVACY/SECURITY.md).

## Sources

Read on 29 December 2026:

- Gemini: [Transcribe 1](https://aistudio.google.com/docs/models/gemini-transcribe-1), [Transcribe Live 1](https://aistudio.google.com/docs/models/gemini-transcribe-live-1), [3.8 Flash](https://aistudio.google.com/docs/models/gemini-3.8-flash), [deprecations](https://aistudio.google.com/docs/deprecations), [file transcription guide](https://aistudio.google.com/docs/transcribe)
- LiveKit: [Expo](https://docs.livekit.io/transport/sdk-platforms/expo/), [SIP server](https://docs.livekit.io/transport/self-hosting/sip-server/), [local server](https://docs.livekit.io/transport/self-hosting/local/)
- [SQLAlchemy asyncpg](https://docs.sqlalchemy.org/en/20/dialects/postgresql.html), [Alembic autogenerate](https://alembic.sqlalchemy.org/en/latest/autogenerate.html)
- [Next.js static exports](https://nextjs.org/docs/app/guides/static-exports), [shadcn/ui for Next.js](https://ui.shadcn.com/docs/installation/next), [Android lock-task mode](https://developer.android.com/work/dpc/dedicated-devices/lock-task-mode)
