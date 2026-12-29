# Incident lifecycle

*Specification: Section 7.*

```mermaid
stateDiagram-v2
  [*] --> new
  new --> acknowledged: officer takes it
  new --> escalated: not acknowledged in time
  acknowledged --> in_review: owner plays the clip
  in_review --> closed: outcome and remark
  in_review --> escalated: officer escalates
  escalated --> closed: supervisor decides
  closed --> in_review: reopened
```

The specification says a closed alert can be reopened, but not which state it returns to. `in_review` is **proposed**.

## States

| State | Meaning | Who acts next |
|---|---|---|
| `new` | Nobody has taken it | Any monitor or supervisor |
| `acknowledged` | An officer owns it | The owner |
| `in_review` | The owner has played the clip | The owner |
| `escalated` | Waiting for a supervisor | A supervisor |
| `closed` | Decided | Nobody, unless reopened |

## Allowed changes

| Change | Conditions | Otherwise |
|---|---|---|
| Acknowledge | State is `new` | 409 |
| Start review | State is `acknowledged` and the owner plays the clip | State does not change |
| Close from review | The owner, who has played the clip, with an outcome and remark | 409 or 422 |
| Close from escalated | A supervisor, who has played the clip, with an outcome and remark | 409 or 422 |
| Escalate by hand | State is `in_review` | 409 |
| Escalate by timer | State is `new` and the time has passed | No change |
| Reopen | State is `closed`. The first decision stays in the history | Not built, [G4](../PROJECT_STATUS.md#known-gaps-in-the-specification) |

## Points to handle

- **Playing before acknowledging** does not start a review later. See [G5](../PROJECT_STATUS.md#known-gaps-in-the-specification).
- **An acknowledged alert can sit forever.** The timer covers only `new` alerts. **Proposed:** show the owner and time since acknowledgement in the queue, so supervisors can see stuck alerts.
- **An owner may go off shift.** Nothing lets a supervisor take over an alert in review. **Proposed:** let supervisors escalate any open alert.
- The database guarantees that an alert is closed exactly when it has an outcome.
