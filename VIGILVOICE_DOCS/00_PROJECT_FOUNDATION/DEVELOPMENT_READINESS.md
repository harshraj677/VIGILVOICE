# Development readiness

*Assessed 29 December 2026.*

## Answer

**Not ready to start Module 1.** The foundation documents are complete, but the schema decisions need approval, no Gemini request has been made, and Module 1 needs the shared backend first.

A ticked box means the item is written down or was checked. It never means that software was built or tested, unless it says so.

## Before Module 1

Do these in order. Items 1 to 4 can be shared out and done at the same time.

| # | Blocker | Who | Finished when |
|---|---|---|---|
| 1 | Check the official problem statement | Team | [Requirements](REQUIREMENTS.md) matches the original |
| 2 | Approve the [schema decisions](../PROJECT_STATUS.md#settle-before-the-first-migration) | Team | Every row is approved or changed |
| 3 | Make one real request to each Gemini model, with acted Kannada speech | AI developer | Each returns a usable answer, and the result is recorded |
| 4 | Get Docker running with PostgreSQL and Redis | Backend developer | Both accept connections |
| 5 | Build the shared foundation: first migration, sign-in, roles, audit log, job queue, storage | Backend developer | T11 passes, and T9 passes on empty screens |

## Architecture

- [x] Components and responsibilities defined
- [x] Communication between parts defined
- [x] Data flow for recorded, live and private calls defined
- [x] Shared services and module dependencies identified
- [ ] Team has approved the `PROPOSED` items in [System architecture](SYSTEM_ARCHITECTURE.md)
- [ ] Gate rule 3 clarified: what happens to a call with no authority

## Technology

- [x] Stack confirmed by the team
- [x] Main compatibility points checked in vendor documentation
- [x] Python 3.13, Node.js 22, Git and the Docker client found on this computer
- [ ] Docker engine running. It was not when checked
- [ ] ffmpeg available. It is missing here, and planned for the backend image
- [ ] Audio storage chosen
- [ ] Exact versions pinned
- [ ] GitHub repository created, with access for everyone
- [ ] Every developer's computer checked

## Database design

- [x] Base schema documented
- [x] Missing tables and columns identified
- [ ] Schema decisions approved
- [ ] Schema run on PostgreSQL. It has only been read
- [ ] Row-level security policies written
- [ ] First migration reviewed

**Do not write the first migration until the decisions are approved.**

## API contracts

- [x] Officer, device and WebSocket contracts listed
- [x] Missing endpoints identified
- [ ] Missing endpoints approved. See [REST API contracts](../06_SHARED_BACKEND/REST_API_CONTRACTS.md#endpoints-still-missing)
- [ ] Module 1 request and response formats approved. See [Recorded audio API](../01_MODULE_1_RECORDED_AUDIO/API.md)
- [ ] TypeScript types generated from `/openapi.json`

## AI integration

- [x] Prompt, output format and quote check documented
- [x] Severity rules and quote check run on their own, without Gemini
- [x] Current model names and limits checked in Google's documentation
- [ ] Model choice approved. See [Technology stack](TECHNOLOGY_STACK.md#gemini-models)
- [ ] Paid API key available
- [ ] Real request made to each of the three models
- [ ] Kannada quality judged by a native speaker
- [ ] Acted test calls recorded with permission

## Live audio

Needed for Module 2, not for Module 1.

- [x] Rooms, tokens, notice order and audio format documented
- [x] Two defects in the transcription code identified, G1 and G2
- [ ] G1 and G2 fixed and tested
- [ ] LiveKit server running
- [ ] Two browsers connected on the venue network
- [ ] HTTPS arranged for the second laptop
- [ ] Phone line chosen, or the two-browser demo accepted
- [ ] Android build method chosen for Expo

## Modules

| Module | Ready to start? | Waiting for |
|---|---|---|
| Shared foundation | After decisions | Blockers 2 and 4 |
| 1 Recorded audio | **No** | Blockers 1 to 5 |
| 2 Live monitoring | No | Shared foundation, LiveKit, G1, G2, G6, G11, G15 |
| 3 AI detection | No | Blockers 2 and 3. Test scripts can be written now |
| 4 Alerts and incidents | No | Shared foundation, G3, G4, G5, G21 |
| 5 Dashboard | No | Shared foundation. Layout can be planned now |
| Mobile app | No | Module 2, and time left over |
