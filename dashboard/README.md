# VIGILVOICE dashboard (Module 5)

The officer's screens for Modules 1 to 4. Next.js static export, React, TypeScript, Tailwind CSS,
shadcn/ui and Recharts. It has no server of its own: FastAPI answers every request.

## Run it

Use acted or synthetic data only. Start the backend first (see `TEAM_SETUP.md`), and tell it the
dashboard's address, which the live connection requires:

```sh
cd backend
DASHBOARD_ORIGIN=http://localhost:3000 .venv/bin/python -m vigilvoice.serve
.venv/bin/python -m vigilvoice.worker live        # live calls
.venv/bin/python -m vigilvoice.worker detection   # AI findings
# recorded audio, only after the recorded-audio branch is merged:
# .venv/bin/python -m vigilvoice.worker upload
```

Or start all of it, with the built dashboard, by `.venv/bin/python -m vigilvoice.dev`.

Then, in another terminal:

```sh
cd dashboard
npm ci
npm run dev                    # http://localhost:3000, reloads on change
npm run build && npm start     # the built files, as they would be deployed
```

Open `http://localhost:3000`, not `127.0.0.1`: the backend compares the address exactly.

| Setting | Default | Meaning |
|---|---|---|
| `VIGILVOICE_API` | `http://127.0.0.1:8000` | the backend, on this machine only |
| `PORT` | `3000` | the dashboard; `DASHBOARD_ORIGIN` must match |

`scripts/serve.mjs` puts the dashboard and `/v1` on one address, as Nginx does in production. It
is for development and listens on this machine only. For deployment, serve `out/` with
`try_files $uri $uri.html $uri/index.html` and proxy `/v1`, with WebSocket upgrade, to FastAPI.

## Two SIP calls on the dashboard, without a phone or a key

```powershell
cd dashboard; npm ci; npm run build; cd ..\backend
.\.venv\Scripts\python tools\sip_demo\dashboard_demo.py     # --check: a browser does and checks it all
```

It starts everything it needs, prints the address and the password, and removes it all at the end. The AI is a
**local stand-in**, and every page says so. [The steps](../deploy/asterisk/README.md#two-calls-on-the-officer-dashboard).

## Sign-in

The dashboard asks the backend which sign-in it has:

- **`/v1/auth` exists**: staff number and password, with an HttpOnly session cookie.
- **It does not**: development sign-in. The backend trusts the staff number. This is not
  authentication, and every screen says so.

## Checks

```sh
npm run typecheck && npm run lint && npm test && npm run build
```

## Where things are

| Path | What |
|---|---|
| `src/app/*/page.tsx` | one file for each screen |
| `src/lib/api/` | typed client, endpoints and answers |
| `src/lib/live.tsx`, `live-core.ts` | the event connection: ticket, retry, repeats, banners |
| `src/lib/phrases.ts` | every phrase in English, Kannada and Hindi. A new phrase must be added here, or the build stops |
| `src/lib/i18n.ts`, `language.tsx`, `report-language.tsx` | the choice of language (`useWords`), messages of the backend (`Said`), the translation of a call's report |
| `src/components/live-calls.tsx` | the open calls, a call's alerts with their evidence, and its log |
| `src/lib/rules.ts` | which actions to offer; the backend always decides |
| `src/lib/stats.ts` | puts the backend's counts in order for the charts |
| `src/components/ui/` | shadcn/ui, generated |

The answer types are written by hand because the endpoints declare no response models, so
`/openapi.json` has no shapes to generate them from.

## What still depends on other work

- **The recorded-audio branch:** password sign-in, transcription of recordings, playback and
  "Transcribe again".
- **A database change that is not approved yet** (`backend/proposals/dashboard_access.py`): the full
  audit log, and closing accounts. Until then those screens say so.
- **No backend yet:** creating accounts, changing roles, and registering prisoners and contacts.

Full state, tests and limits: `VIGILVOICE_DOCS/05_MODULE_5_OFFICER_DASHBOARD/MODULE_05_FINAL_REPORT.md`.
