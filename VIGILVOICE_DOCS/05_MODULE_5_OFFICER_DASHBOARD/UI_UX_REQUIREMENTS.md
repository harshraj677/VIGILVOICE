# Interface requirements

*Specification: Section 9.*

## Interface rules

- Show severity as a word as well as a colour.
- Use red only for critical alerts.
- Label every transcript "Machine transcript".
- Hide inmate names in lists. Show the name when an alert is opened, and log the view.
- Make everything work by keyboard: `J` and `K` to move, `Space` to play.
- Turn shortcuts off while someone is typing a remark. Otherwise `Space` would start the clip.
- Show "Reconnecting" while the live connection is down.
- Show distress as a request for care, never as an offence.

**Proposed** additions:

- Use a font that includes Kannada, such as Noto Sans Kannada, and serve it ourselves.
- Mark Kannada text with `lang="kn"`.
- Browsers block sound until the user has clicked something. Ask officers to turn alert sounds on after signing in, and show whether they are on.
- Announce new critical alerts to screen readers.

## Next.js rules

- Set `output: "export"`. Do not use route handlers, server actions or middleware. They need a Node.js server and would create a second backend.
- Get all data from FastAPI. Generate TypeScript types from `/openapi.json` with `openapi-typescript`, so the build fails if the two sides disagree.
- Open an alert at `/alerts?id=...`. A path such as `/alerts/[id]` needs every ID to be known when the site is built.
- Hiding a button is a convenience, not a permission check.

## The five references

Taken from their titles only. Compare with the real screenshots before starting.

| Reference in the brief | Use it for | Keep from our requirements |
|---|---|---|
| HypeScribe, transcription tool | Recorded audio and transcript viewer | Authority field, evidence marks |
| SWSAM AI, critical industries | Live monitoring | Two-sided captions, monitoring status |
| Advanced threat detection | AI alerts | Seven categories, innocent reading |
| Security operations centre alerts | Alert queue and incident detail | Playback before a decision |
| Analytics dashboard, light mode | Dashboard and reports | The brief's own totals and categories |

Borrow layout and density, not logos, names or artwork.
