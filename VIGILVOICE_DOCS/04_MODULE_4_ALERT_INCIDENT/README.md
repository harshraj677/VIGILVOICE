# Module 4: alerts and incidents

> **Built on 29 December 2026, with differences.** These pages are the original
> specification. The backend follows the later Module 4 brief: other state names, and an
> incident is its own record that groups alerts. What exists is in
> [API_CONTRACTS.md](../../API_CONTRACTS.md#module-4-alerts-and-incidents), and the differences are
> [listed there](../../API_CONTRACTS.md#module-4-what-is-left).

Make sure every alert is owned, listened to, decided and recorded.

An *alert* is what the system raises. It becomes an *incident* when an officer reviews it. They are one database record, the `alerts` row, seen at different stages.

| Read | For |
|---|---|
| [Alert management](ALERT_MANAGEMENT.md) | Response times, ownership and server code |
| [Incident lifecycle](INCIDENT_LIFECYCLE.md) | States and allowed changes |
| [Officer review](OFFICER_REVIEW.md) | How a decision is made |
| [Audit logs](AUDIT_LOGS.md) | How actions are recorded |
| [Alert and incident tasks](DEVELOPMENT_TASKS.md) | What to build |

**Build stage:** 4, with the audit log in stage 1. **Done when:** T8 passes.
