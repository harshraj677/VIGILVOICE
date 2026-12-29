# Requirements

*Specification: Section 2. Reviewed 29 December 2026.*

Each requirement below has a source:

- **Official:** in the problem statement, as our specification reports it. Do not change these. The original wording is `PENDING VERIFICATION`.
- **Specification:** added by our own design.
- **`PROPOSED`:** suggested here and not yet approved.

## Official requirements

Every requirement in the problem statement, where it is documented and which test proves it. Tests are defined in [Acceptance criteria](../09_TESTING_VALIDATION/ACCEPTANCE_CRITERIA.md).

| Source | Requirement | Document | Test |
|---|---|---|---|
| Module 1 | Upload recordings and convert speech to text | [Audio upload](../01_MODULE_1_RECORDED_AUDIO/AUDIO_UPLOAD.md), [Transcribing recorded files](../01_MODULE_1_RECORDED_AUDIO/TRANSCRIPTION.md) | T1 |
| Module 1 | Identify suspicious conversations and highlight timestamps | [AI detection workflow](../03_MODULE_3_AI_DETECTION/AI_WORKFLOW.md), [Incident review screen](../05_MODULE_5_OFFICER_DASHBOARD/INCIDENT_UI.md) | T2 |
| Module 1 | Search and retrieve earlier recordings | [Recorded audio API](../01_MODULE_1_RECORDED_AUDIO/API.md) | T3 |
| Module 2 | Connect to an authorised live feed | [LiveKit and WebRTC](../02_MODULE_2_LIVE_MONITORING/LIVEKIT_WEBRTC.md) | T4 |
| Module 2 | Near real-time text with timestamps | [Live transcription](../02_MODULE_2_LIVE_MONITORING/LIVE_TRANSCRIPTION.md) | T5 |
| Module 2 | Immediate alerts to designated officers | [Alert management](../04_MODULE_4_ALERT_INCIDENT/ALERT_MANAGEMENT.md) | T6 |
| Module 3 | Contextual detection in seven categories | [Detection categories](../03_MODULE_3_AI_DETECTION/DETECTION_CATEGORIES.md) | T2 |
| Module 3 | Kannada and English | [Gemini integration for detection](../03_MODULE_3_AI_DETECTION/GEMINI_INTEGRATION.md) | T7 |
| Module 3 | Classify and prioritise | [Severity levels](../03_MODULE_3_AI_DETECTION/SEVERITY_LEVELS.md) | T2 |
| Module 4 | Acknowledge, escalate, remark, track actions | [Incident lifecycle](../04_MODULE_4_ALERT_INCIDENT/INCIDENT_LIFECYCLE.md) | T8 |
| Module 5 | Dashboard totals, category reports, history, audit logs | [Reports and analytics](../05_MODULE_5_OFFICER_DASHBOARD/REPORTING_ANALYTICS.md), [Audit logs](../04_MODULE_4_ALERT_INCIDENT/AUDIT_LOGS.md) | T9 |
| Section 4 | Ten screens | [Dashboard overview](../05_MODULE_5_OFFICER_DASHBOARD/DASHBOARD_OVERVIEW.md) | T9 |
| Section 6 | Working end-to-end prototype with sample recordings | [Development roadmap](../10_TEAM_PROJECT_MANAGEMENT/DEVELOPMENT_ROADMAP.md) | T1 to T9 |
| Section 8 | Authorised feeds only | [The call gate](SYSTEM_ARCHITECTURE.md#the-call-gate) | T10 |
| Section 8 | Restricted access, encryption, audit logs | [Security](../08_SECURITY_PRIVACY/SECURITY.md), [Access control](../08_SECURITY_PRIVACY/ACCESS_CONTROL.md) | T11 |
| Section 8 | Human verification | [Officer review](../04_MODULE_4_ALERT_INCIDENT/OFFICER_REVIEW.md) | T8 |
| Section 8 | Measurable false positives and negatives | [AI evaluation](../09_TESTING_VALIDATION/AI_EVALUATION.md) | T12 |
| Section 8 | Voice is not proof of identity | [Mobile app requirements](../07_MOBILE_APPLICATION/APP_REQUIREMENTS.md) | T10 |

## Functional requirements

These break the official requirements into things to build.

### Module 1: recorded audio

| ID | The system must | Source |
|---|---|---|
| FR-1.1 | Accept WAV, MP3, M4A and OGG recordings up to 500 MB, checking the real file type | Specification |
| FR-1.2 | Refuse an upload without an authority reference and a "not a legal call" declaration | Specification |
| FR-1.3 | Keep the original unchanged, with its SHA-256 | Specification |
| FR-1.4 | Convert speech to text with timestamps | Official |
| FR-1.5 | Search and open earlier recordings, in Kannada and English | Official |

### Module 2: live monitoring

| ID | The system must | Source |
|---|---|---|
| FR-2.1 | Connect only to an authorised feed, through the call gate | Official |
| FR-2.2 | Play the notice to both sides before capturing audio | Specification |
| FR-2.3 | Show text from each side in near real time, with timestamps | Official |
| FR-2.4 | Mark gaps, and show when transcription is not working | Specification |
| FR-2.5 | Never record, transcribe or analyse a private legal call | Specification |

### Module 3: AI detection

| ID | The system must | Source |
|---|---|---|
| FR-3.1 | Detect concerns from context in seven categories | Official |
| FR-3.2 | Work in Kannada, English and a mix of both | Official |
| FR-3.3 | Classify and prioritise findings | Official |
| FR-3.4 | Drop any finding whose quote is not in the transcript | Specification |
| FR-3.5 | Set severity from the fixed table, never from the model's confidence | Specification |
| FR-3.6 | Show the most plausible innocent reading | Specification |

### Module 4: alerts and incidents

| ID | The system must | Source |
|---|---|---|
| FR-4.1 | Alert designated officers immediately | Official |
| FR-4.2 | Let officers acknowledge, escalate and add remarks, and track every action | Official |
| FR-4.3 | Give each alert one owner, even when two officers act at once | Specification |
| FR-4.4 | Refuse a decision until that officer has played the clip and written a remark | Specification |
| FR-4.5 | Escalate late alerts from the server | Specification |

### Module 5: dashboard

| ID | The system must | Source |
|---|---|---|
| FR-5.1 | Provide the ten screens | Official |
| FR-5.2 | Show totals, category reports, history and audit logs | Official |
| FR-5.3 | Export reports as PDF or CSV | Specification |
| FR-5.4 | Show false alarm and missed call estimates with their sample sizes | Official (measurable errors), format from the specification |

## Non-functional requirements

| ID | Area | Requirement | State |
|---|---|---|---|
| NFR-1 | Alert speed | On the dashboard within 10 seconds of the words ending | Target, not measured |
| NFR-2 | Time accuracy | Flagged time within 5 seconds | Target, not measured |
| NFR-3 | Continuity | A call never stops or slows down because Gemini fails | Specification |
| NFR-4 | Reliability | A restarted worker loses no job and creates no duplicate alert | Specification |
| NFR-5 | Visible failure | A failure in transcription shows on every dashboard | Specification |
| NFR-6 | Usability | Works by keyboard. Severity is shown as a word as well as a colour | Specification |
| NFR-7 | Languages | Kannada displays correctly on every screen and in exports | `PROPOSED` |
| NFR-8 | Code quality | Type checks and tests pass before each merge | Specification |
| NFR-9 | Capacity | Number of calls at once, users and stored hours | `PENDING VERIFICATION`. No figure is given |

## User roles and permissions

| Role | Can | Cannot |
|---|---|---|
| Monitor | Listen to calls in their own prison, upload, search, decide alerts | Export reports, read the audit log, manage users |
| Supervisor | Everything a monitor can. Decide escalated alerts, export reports, propose retention and authority changes | Read the audit log, approve their own proposals |
| Auditor | Read the audit log, export reports without names | Listen to calls, decide alerts |
| Administrator | Manage users and categories, approve retention and authority changes | Listen to calls, decide alerts, read the audit log |
| Prisoner | Call approved contacts from a fixed device | Use the dashboard |
| Outside party | Hear the notice, talk or hang up | Sign in to anything |

The full table is in [Access control](../08_SECURITY_PRIVACY/ACCESS_CONTROL.md). FastAPI enforces every permission.

`PENDING VERIFICATION`: who receives distress alerts, because no welfare or medical role exists.

## Main workflows

| Workflow | Steps | Details |
|---|---|---|
| Recorded call | Upload, transcribe, detect, alert | [Workflow](../01_MODULE_1_RECORDED_AUDIO/WORKFLOW.md) |
| Live call | Request, gate, notice, connect, caption, detect | [Calling workflow](../07_MOBILE_APPLICATION/CALLING_WORKFLOW.md) |
| Private legal call | Request, gate, connect, store only time and length | [Data flow](SYSTEM_ARCHITECTURE.md#private-legal-call) |
| Alert review | Acknowledge, play, decide, remark | [Officer review](../04_MODULE_4_ALERT_INCIDENT/OFFICER_REVIEW.md) |
| Escalation | Time passes or an officer escalates, then a supervisor decides | [Incident lifecycle](../04_MODULE_4_ALERT_INCIDENT/INCIDENT_LIFECYCLE.md) |

## Security and privacy requirements

| ID | Requirement | Source |
|---|---|---|
| SEC-1 | Restrict access by role and by prison | Official |
| SEC-2 | Encrypt data in transit and at rest | Official |
| SEC-3 | Keep an audit log that cannot be changed unnoticed | Official, method from the specification |
| SEC-4 | Require an officer to verify every alert. No automatic consequence | Official |
| SEC-5 | Never treat a voice as proof of identity | Official |
| SEC-6 | Keep keys on the server and out of Git | Specification |
| SEC-7 | Send Gemini no names, prisoner numbers or phone numbers from our records | Specification |
| SEC-8 | Use only acted calls by people who have agreed | Specification |
| SEC-9 | Use a paid Gemini key, because free-tier content is used to improve Google's products | `PROPOSED` |

See [Security](../08_SECURITY_PRIVACY/SECURITY.md) and [Data privacy](../08_SECURITY_PRIVACY/DATA_PRIVACY.md).

## Prototype limitations and assumptions

### Limitations to state openly

- No accuracy has been measured. Kannada word error rates published for other systems range from 18% to 33%. No independent figure was found for the Gemini transcription models.
- Acted calls are clearer than real ones, so results will look better than real use.
- Most alerts may be false in real use, because real concerns are rare. The research paper explains why.
- Tamil and Urdu are not on Google's language list for either transcription model.
- Audio goes to a cloud service. Real use needs approval that we do not have.
- There is no connection to ePrisons or any police system. Do not claim one.

### `PROPOSED` prototype scope

The event lasts 36 hours, so agree this list first.

| Priority | Included |
|---|---|
| Must have | Sign-in and roles, upload, transcript, detection, quote check, alert review with playback, audit log |
| Should have | Live call between two browsers, private call demonstration, dashboard totals, CSV export |
| If time allows | Expo app, phone line, PDF export, blind sample screen |
| Describe only | Lock-task mode, key management service, malware scan, automatic deletion |

SEC-2 is an official requirement. If the prototype relies on disk encryption instead of a key for each recording, say so.

### Assumptions

- The specification reports the official requirements correctly.
- The venue internet can carry Gemini and WebRTC traffic.
- A paid Gemini key is available.
- Volunteers have agreed to be recorded.
