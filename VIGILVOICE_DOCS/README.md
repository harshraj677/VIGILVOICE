# VIGILVOICE documentation

VIGILVOICE screens authorised prison calls and shows officers what to listen to first. It is our entry for Problem Statement 7 of the District Innovation Hackathon 2026.

It has four parts:

- a calling app for prisoners, on a fixed device owned by the department
- a Python and FastAPI backend
- transcription and analysis with Gemini
- a Next.js dashboard where officers review alerts

## Where to start

| You want to | Read |
|---|---|
| Understand the product in five minutes | [Project overview](00_PROJECT_FOUNDATION/PROJECT_OVERVIEW.md) |
| See how the parts connect | [System architecture](00_PROJECT_FOUNDATION/SYSTEM_ARCHITECTURE.md) |
| Know what works and what is unresolved | [Project status](PROJECT_STATUS.md) |
| Start building | [Development roadmap](10_TEAM_PROJECT_MANAGEMENT/DEVELOPMENT_ROADMAP.md), then the `DEVELOPMENT_TASKS.md` of your module |
| Find a particular document | [Documentation index](DOCUMENTATION_INDEX.md) |

## Rules that never bend

1. **Calls to an advocate are never recorded or analysed.** The gate runs before the recorder starts.
2. **An alert must quote words that exist in the transcript.** Code checks every quote and drops findings that fail.
3. **Severity comes from a fixed table,** never from a model's confidence score.
4. **No alert has an automatic consequence.** An officer listens and decides.
5. **Only authorised audio enters the system.** Every monitored call names the order that permits it.
6. **Use only acted calls** by people who have agreed to be recorded. No real prison audio goes to Gemini.

## How these documents work

- They are based on *VIGILVOICE Technical Documentation*, version 2, 29 December 2026 ("the specification"). Each file names the sections it draws on.
- Code blocks are copied from the specification unless a note says otherwise.
- **Proposed** marks anything the specification does not say. The team can change it freely.
- Labels such as [G4](PROJECT_STATUS.md#known-gaps-in-the-specification) point to a numbered problem in the specification, listed in [Project status](PROJECT_STATUS.md).
- Each fact has one home. When something changes, edit that file and let the others link to it.
