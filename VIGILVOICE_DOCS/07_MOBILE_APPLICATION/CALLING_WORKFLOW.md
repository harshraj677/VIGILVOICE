# Calling workflow

*Specification: Sections 3 and 4.*

```mermaid
sequenceDiagram
  actor P as Prisoner
  participant A as App
  participant S as Server and gate
  participant L as LiveKit
  actor O as Outside party
  P->>A: Prisoner number and PIN
  A->>S: POST /v1/device/session
  S-->>A: Session token, contacts
  P->>A: Choose a contact
  A->>S: POST /v1/device/calls
  S->>S: Call gate
  S-->>A: Call ID, room token, monitored
  A->>P: Show and speak the notice
  A->>S: POST notice-ack
  S->>L: Dial the outside party
  L->>O: Play the notice
  O-->>L: Stays on the line
  L-->>P: Connected
  Note over S,L: Recording starts now, and only if monitored
  P->>A: End call
  A->>S: POST end
  A->>A: Clear everything
```

The endpoints are in [Device API](../06_SHARED_BACKEND/REST_API_CONTRACTS.md#device-api).

## When things go differently

| Situation | What happens |
|---|---|
| The gate refuses | Say that the call cannot be made and to ask an officer. Do not give internal reasons |
| Nobody answers | Offer to try again. Do not count the call |
| The outside party hangs up during the notice | End. Nothing has been recorded |
| Private call | Show "Private call, not monitored" throughout |
| Network lost | Reconnect for 20 seconds, then end without counting the call |
| Time nearly over | **Proposed:** speak a warning one minute before the end |
| Help pressed | Alert the duty officer, and tell the prisoner it was sent. The call continues |

## Private calls

- The `monitored` value from the server decides what the screen shows. The app never decides this itself.
- The help button still works. The alert says that help was requested, never what was said. See [G6](../PROJECT_STATUS.md#known-gaps-in-the-specification).

The weekly limit and call length appear on the screens, but the schema has no settings for them. Add them with [G8](../PROJECT_STATUS.md#known-gaps-in-the-specification).
