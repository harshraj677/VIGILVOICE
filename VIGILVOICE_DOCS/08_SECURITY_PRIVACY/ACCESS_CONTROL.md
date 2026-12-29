# Access control

*Specification: Section 10.*

| Action | Monitor | Supervisor | Auditor | Admin |
|---|---|---|---|---|
| Listen to calls in own prison | Yes | Yes | No | No |
| Decide alerts | Yes | Yes | No | No |
| Export reports | No | Yes | Yes, without names | No |
| Read the audit log | No | No | Yes | No |
| Manage users and categories | No | No | No | Yes |
| Change retention or authority orders | No | Proposes | No | Approves |

Administrators cannot listen to calls, and people who listen cannot edit the log. No single account can both misuse audio and hide it.

An administrator could still create a monitor account for themselves. **Proposed:** log every new account and role change, and have auditors review them.

## Rules

- FastAPI checks permission on every request. The dashboard only hides what a user cannot use.
- Every call, transcript, alert and event belongs to one prison. Officers see only their own.
- Another prison's record returns 404, exactly like one that does not exist, and the attempt is logged.
- The last administrator cannot be removed.
- Nobody can approve their own proposal.
- Disabling an account takes effect at once, because the session check requires an active officer.

## Screens by role

**Proposed,** based on the table above:

| Screen | Monitor | Supervisor | Auditor | Admin |
|---|---|---|---|---|
| Dashboard totals | Yes | Yes | Yes | Yes |
| Live, recorded, alerts, incidents, transcripts, player | Yes | Yes | No | No |
| Reports | No | Yes | Without names | No |
| Audit log | No | No | Yes | No |
| Administration | No | Proposals only | No | Yes |

The ten screens do not include one for the audit log, though auditors need it. Add it as a tab in Reports or Administration. Auditors and administrators should see totals only, not the alert queue.
