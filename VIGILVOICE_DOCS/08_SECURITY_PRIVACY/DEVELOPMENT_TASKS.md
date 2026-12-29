# Security and privacy tasks

*Prepared on 29 December 2026. **Not started.** Evidence is in the [security baseline](SECURITY_BASELINE.md).
IDs are proposed.*

**Done when** T9, T10 and T11 pass on the merged code, and the hackathon list in [Security](SECURITY.md) is
ticked. That allows a demonstration with synthetic data only, not real calls.

## Can start now, without the other branch

These do not touch files that the other branch changes, except SEC-01.

- [ ] SEC-01 Turn off `/openapi.json` outside development, with a test. One line in `api.py` (shared backend; also changed on the other branch)
- [ ] SEC-02 Content Security Policy for the dashboard, tested on every screen
- [ ] SEC-03 Check Python packages for known faults, and review the 7 in `mobile/`
- [ ] SEC-04 Test every route with every role and with another prison's ID, from the route list itself, so that a new route cannot be missed (T9, T11)
- [ ] SEC-05 Test private calls from start to end: no file, transcript, analysis or request to Gemini (T10 without a device)
- [ ] SEC-06 Transcripts that give instructions to the model, including ones that try to hide a threat. Few requests, invented text
- [ ] SEC-07 Limit `backend/.env` and backups to one user (the person who owns the machine)
- [ ] SEC-08 Search for keys before each commit

## After the teammate's update is merged

- [ ] SEC-10 Password sign-in in the dashboard and officer app, with development sign-in off
- [ ] SEC-11 Live updates stop at sign-out (Module 02)
- [ ] SEC-12 Limit sign-in by network address
- [ ] SEC-13 Second factor
- [ ] SEC-14 Audit viewer and closing accounts: migration `0012`, was `0011`
- [ ] SEC-15 Schedule `verify_audit`, with its copy on another machine
- [ ] SEC-16 HTTPS and `wss://` for the demonstration, if any second device connects
- [ ] SEC-17 Device and prisoner sign-in (G7)
- [ ] SEC-18 Repeat this baseline on the merged code

## Needs a decision first

| Task | Question | Who |
|---|---|---|
| SEC-20 Retention and deletion | Periods, "unclear" alerts, and what survives a deletion (G10) | Counsel, then database owner |
| SEC-21 Encrypt recordings, one key each | Which key service? For the demonstration, disk encryption only? | Shared backend, Module 01 |
| SEC-22 Advocates' numbers, and destroying a mistaken recording | Who checks a number, and who may destroy? | Department |
| SEC-23 Supervisors and the audit log | Is seeing officers' alert actions acceptable? | Team |
| SEC-24 Accounts and roles | Who creates them, and who reviews? | Team |
| SEC-25 Malware scan and isolated conversion | Needed for the demonstration, or stated as simplified? | Team |
| SEC-26 Gemini | Paid service, spending limit, region | Owner of the Google account, department |

The six items in [Data privacy](DATA_PRIVACY.md#before-any-live-use) cannot be closed by code.

## Suggested order

SEC-04, SEC-05 and SEC-01 first: they protect the most important rules and need no decision. Then SEC-02,
SEC-03 and SEC-06. Agree the decisions while waiting for the merge.

## Rules for this module

- Synthetic data only. Back up and ask before any migration on a development database.
- Ask the owner before changing another module's files.
- Never switch off a control to make a test pass.
- If something is simplified for the demonstration, say so.
