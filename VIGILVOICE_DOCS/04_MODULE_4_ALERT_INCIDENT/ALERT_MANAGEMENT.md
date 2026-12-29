# Alert management

*Specification: Sections 7 and 8.*

## Response times

Proposed by the specification, for the department to confirm.

| Severity | How it appears | Acknowledge within | If not |
|---|---|---|---|
| Critical | Full-width banner and sound, on every on-duty dashboard | 1 minute | Supervisor, by dashboard and phone |
| High | Banner and sound for the assigned officer | 5 minutes | Supervisor |
| Medium | Top of the queue | 1 hour | Stays, marked overdue |
| Review | In the queue | End of shift | Next shift |

The system does not yet know who is on duty or who a new alert is assigned to. See [G17](../PROJECT_STATUS.md#known-gaps-in-the-specification).

## Rules

- Acknowledging an alert assigns it to that officer.
- Two officers cannot take the same alert. The update succeeds only while the state is still `new`, and the second officer gets a 409.
- Escalation timers run on the server, so closing a browser does not stop them.
- An alert never causes anything to happen to a prisoner or contact by itself.

## Shared code for every action

The alert change, its history row and its audit entry succeed or fail together. `audit()` is in [Audit logs](AUDIT_LOGS.md) and `Listener` is in [Authentication](../06_SHARED_BACKEND/AUTHENTICATION.md).

```python
async def act(request: Request, officer: asyncpg.Record, alert_id: UUID, action: str,
              sql: str, *args: str, remark: str | None = None) -> str:
    """Run one alert change, its history row and its audit entry together."""
    async with request.app.state.db.acquire() as tx, tx.transaction():
        # Another prison's alert looks exactly like one that does not exist.
        if not await tx.fetchval(
                """SELECT 1 FROM alerts a JOIN calls c ON c.id = a.call_id
                   WHERE a.id = $1 AND c.prison_id = $2 FOR UPDATE OF a""",
                alert_id, officer["prison_id"]):
            raise HTTPException(404, "Alert not found")
        if action == "close" and not await tx.fetchval(
                """SELECT 1 FROM alert_actions WHERE alert_id = $1 AND officer_id = $2
                   AND action = 'playback'""", alert_id, officer["id"]):
            raise HTTPException(422, "Listen to the clip first")
        state = await tx.fetchval(sql, alert_id, officer["id"], *args)
        if state is None:
            raise HTTPException(409, "This alert has changed. Refresh and try again")
        await tx.execute("""INSERT INTO alert_actions(alert_id, officer_id, action, remark)
                            VALUES ($1,$2,$3,$4)""", alert_id, officer["id"], action, remark)
        await audit(tx, str(officer["id"]), action, f"alert:{alert_id}")
    await request.app.state.redis.xadd(f"events:{officer['prison_id']}", {
        "type": "alert.updated", "alertId": str(alert_id), "state": state},
        maxlen=100_000, approximate=True)
    return str(state)
```

Gaps in this function: refused access is not logged ([G12](../PROJECT_STATUS.md#known-gaps-in-the-specification)), `assignedTo` is not sent ([G13](../PROJECT_STATUS.md#known-gaps-in-the-specification)), and a Redis failure leaves dashboards out of date ([G21](../PROJECT_STATUS.md#known-gaps-in-the-specification)).

## Acknowledge

```python
@app.post("/v1/alerts/{alert_id}/acknowledge")
async def acknowledge(alert_id: UUID, request: Request, officer: Listener) -> dict[str, str]:
    return {"state": await act(request, officer, alert_id, "acknowledge",
        """UPDATE alerts SET state='acknowledged', assigned_to=$2, acknowledged_at=now()
           WHERE id=$1 AND state='new' RETURNING state""")}
```

Playback and closing are in [Officer review](OFFICER_REVIEW.md).

## Escalation timer

**Proposed.** The specification requires a server-side timer but gives no code.

- One process checks every 10 seconds for `new` critical and high alerts past their limit.
- It changes them with `UPDATE ... WHERE state = 'new'`, so an officer who acknowledges at the same moment wins cleanly.
- It takes a PostgreSQL advisory lock, so only one copy acts.
- It records the actor as `system`, which needs [G3](../PROJECT_STATUS.md#known-gaps-in-the-specification) fixed first.
