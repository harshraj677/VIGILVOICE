# Alert and incident tasks

**Stage 4. Done when T8 passes.** The audit log belongs to stage 1.

## Before coding

- [ ] M4-01 Agree fixes for [G3](../PROJECT_STATUS.md#known-gaps-in-the-specification), [G4](../PROJECT_STATUS.md#known-gaps-in-the-specification), [G5](../PROJECT_STATUS.md#known-gaps-in-the-specification) and [G6](../PROJECT_STATUS.md#known-gaps-in-the-specification). They change the schema

## Backend

- [ ] M4-02 `audit()` and the append-only table (stage 1)
- [ ] M4-03 `act()`, acknowledge, playback and close
- [ ] M4-04 Escalate and reopen
- [ ] M4-05 Escalation timer
- [ ] M4-06 Alert list with filters and most-urgent-first order
- [ ] M4-07 Publish `alert.created` and `alert.updated` reliably, [G13](../PROJECT_STATUS.md#known-gaps-in-the-specification) and [G21](../PROJECT_STATUS.md#known-gaps-in-the-specification)
- [ ] M4-08 Log refused access, [G12](../PROJECT_STATUS.md#known-gaps-in-the-specification)
- [ ] M4-09 Script that checks the audit chain

## Tests

- [ ] M4-10 T8: closing without playing is refused
- [ ] M4-11 Two officers acknowledge at once. One succeeds and the other gets 409
- [ ] M4-12 A monitor cannot close an escalated alert
- [ ] M4-13 An alert in another prison returns 404 and is logged
- [ ] M4-14 If the audit entry fails, the alert does not change
- [ ] M4-15 The timer still escalates with every browser closed
- [ ] M4-16 Changing an audit row by hand is detected
