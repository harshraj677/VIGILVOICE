# Officer review

*Specification: Sections 7 and 8.*

The system suggests what to hear first. The officer decides what it means.

## Steps

1. **Acknowledge** the alert. It is now yours.
2. **Play the clip.** It starts 5 seconds before the flagged words.
3. **Compare** what you hear with the transcript, which may be wrong.
4. **Read the innocent reading.** Is it more likely than the concern?
5. **Decide,** and write what you heard.

| Outcome | Use it when |
|---|---|
| Confirmed | You heard it, and it matches the concern |
| False alarm | The words were wrong, or the meaning was harmless |
| Unclear | You cannot tell from the audio |
| Escalate | A supervisor should decide |

Escalate is an action, not an outcome. The alert stays open.

"Confirmed" means an officer agrees the passage needs attention. It is not a finding of guilt.

## Rules the server enforces

- No outcome without a playback event from the same officer. A supervisor closing an escalated alert must also play it.
- No outcome without a remark of 3 to 2,000 characters.
- Only the owner can close an alert in review. Only a supervisor can close an escalated one.

```python
@app.post("/v1/alerts/{alert_id}/playback")
async def playback(alert_id: UUID, request: Request, officer: Listener) -> dict[str, str]:
    return {"state": await act(request, officer, alert_id, "playback",
        """UPDATE alerts SET state = CASE WHEN state='acknowledged' AND assigned_to=$2
           THEN 'in_review' ELSE state END WHERE id=$1 RETURNING state""")}


class Decision(BaseModel):
    outcome: Literal["confirmed", "false_alarm", "unclear"]
    remark: Annotated[str, StringConstraints(strip_whitespace=True)] = Field(
        min_length=3, max_length=2000)


@app.post("/v1/alerts/{alert_id}/close")
async def close(alert_id: UUID, body: Decision, request: Request, officer: Listener
                ) -> dict[str, str]:
    return {"state": await act(request, officer, alert_id, "close",
        """UPDATE alerts SET state='closed', outcome=$3, closed_at=now() WHERE id=$1 AND (
             (state='in_review' AND assigned_to=$2) OR
             (state='escalated' AND EXISTS (SELECT 1 FROM officers
                                            WHERE id=$2 AND role='supervisor')))
           RETURNING state""", body.outcome, remark=body.remark)}
```

## What the playback rule proves

The browser reports playback, so the rule shows that the clip was started, not that anyone paid attention. **Proposed:** send the event only when the flagged words have actually played. Known test alerts measure attention properly. See [AI evaluation](../09_TESTING_VALIDATION/AI_EVALUATION.md).
