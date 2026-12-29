# Security

*Specification: Section 10. This is the plan. What exists is in the [security baseline](SECURITY_BASELINE.md).*

| Area | Control |
|---|---|
| In transit | TLS 1.3 for web traffic, DTLS-SRTP for calls |
| At rest | AES-256 on disk, plus one key per recording in a key management service. Deleting the key destroys the recording |
| Sign-in | See [Authentication](../06_SHARED_BACKEND/AUTHENTICATION.md) |
| Browser requests | Dashboard and API share one domain, so no cross-origin access is enabled. The WebSocket also checks the `Origin` header |
| Prison boundary | PostgreSQL row-level security by prison, tested separately from the API. Built on every table that holds a prison's records: see the [baseline](SECURITY_BASELINE.md) |
| Audit log | See [Audit logs](../04_MODULE_4_ALERT_INCIDENT/AUDIT_LOGS.md) |
| Secrets | Kept in a secrets manager. Never in code, the app or the browser |
| Uploads | Type check, size limit, malware scan, conversion in an isolated container |
| Gemini | Paid service under a signed agreement. See [Gemini integration for detection](../03_MODULE_3_AI_DETECTION/GEMINI_INTEGRATION.md) |

## Main risks

| Risk | Protection |
|---|---|
| An officer opens another prison's call | Every query filters by prison, row-level security backs it up, and the attempt is logged |
| A legal call is recorded | The gate, no worker in the room, and database rules |
| Someone changes the audit log | Hash chain, trigger, daily copy elsewhere |
| A caller manipulates the model | Data kept apart from instructions, strict output, blind samples |
| A harmful file is uploaded | Checks, scan, isolated conversion |
| A link to audio is shared | It works for 5 minutes, and each request is logged |

## Row-level security

**Proposed** points that are easy to miss:

- The application must not connect as the table owner, or use `FORCE ROW LEVEL SECURITY`. Owners skip the policies by default.
- Set the prison with `SET LOCAL` inside a transaction. Connections are shared, so a normal `SET` would leak to the next request.
- Workers need their own database user with only the rights they use.

## For the hackathon

- [ ] Real keys only in an ignored `.env` file, with an `.env.example` in the repository
- [ ] A separate Gemini key with a spending limit
- [ ] HTTPS on the demo server
- [ ] `/docs` and `/openapi.json` turned off
- [ ] No real names, numbers or calls in the sample data

If a control is simplified for the demo, such as the key management service or malware scan, say so when asked.
