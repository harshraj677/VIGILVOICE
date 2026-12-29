# Testing strategy

*Specification: Sections 11 and 12.*

| Kind | Covers | Needs |
|---|---|---|
| Type checks | All Python and TypeScript | Nothing |
| Unit tests | Quote check, severity, gate rules, time offsets | Nothing |
| Integration tests | API, database rules, events, workers | PostgreSQL, Redis, simulated Gemini |
| Real Gemini tests | Transcription and detection quality | API key, acted recordings |
| Acceptance tests | T1 to T12 | The whole system |

Before every merge:

```sh
mypy --strict vigilvoice
pytest                          # needs PostgreSQL and Redis, simulates Gemini
```

Simulated Gemini keeps tests fast and free, but proves nothing about quality or about the real API's behaviour. Run the real tests separately, on purpose, before each demo rehearsal. They cost money and can vary between runs.

## Cases that matter most

| Area | Case |
|---|---|
| Gate | Each refusal, and a check that fails with an error |
| Private calls | No recording, no segments, no Gemini request |
| Quote check | Kannada vowel signs, punctuation, part of a word, invented quote |
| Alerts | Two officers at once, closing without playback, another prison |
| Live audio | Reconnection, 9 minute changeover, drop at the end of a call ([G1](../PROJECT_STATUS.md#known-gaps-in-the-specification)) |
| Workers | Crash halfway, same job twice |
| Audit | Altered entry detected, failed entry blocks the action |
| Roles | Every endpoint in every role |

**Proposed:** make the role test read the endpoint list from `/openapi.json`, so a new endpoint without a permission rule fails the build.

## Test recordings

Use acted calls by people who have agreed to be recorded. Never use real prison calls. Keep the script and expected result beside each recording.
