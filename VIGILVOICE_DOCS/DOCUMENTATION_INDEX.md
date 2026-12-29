# Documentation index

## Project

| Document | Contents |
|---|---|
| [VIGILVOICE documentation](README.md) | Starting point and fixed rules |
| [Project status](PROJECT_STATUS.md) | What is verified, known gaps, open decisions |

## 00 Project foundation

| Document | Contents |
|---|---|
| [Project overview](00_PROJECT_FOUNDATION/PROJECT_OVERVIEW.md) | The product, its users and main decisions |
| [Problem statement](00_PROJECT_FOUNDATION/PROBLEM_STATEMENT.md) | What the hackathon asks for |
| [Requirements](00_PROJECT_FOUNDATION/REQUIREMENTS.md) | Every requirement, its document and its test |
| [System architecture](00_PROJECT_FOUNDATION/SYSTEM_ARCHITECTURE.md) | Components, processes, the call gate |
| [Technology stack](00_PROJECT_FOUNDATION/TECHNOLOGY_STACK.md) | Technology choices, configuration, repository layout |

## 01 Recorded audio

| Document | Contents |
|---|---|
| [Module 1: recorded audio](01_MODULE_1_RECORDED_AUDIO/README.md) | Module entry point |
| [Recorded audio overview](01_MODULE_1_RECORDED_AUDIO/MODULE_OVERVIEW.md) | Purpose and boundaries |
| [Recorded audio requirements](01_MODULE_1_RECORDED_AUDIO/REQUIREMENTS.md) | Requirements and tests |
| [Recorded audio workflow](01_MODULE_1_RECORDED_AUDIO/WORKFLOW.md) | Upload to alert, step by step |
| [Audio upload](01_MODULE_1_RECORDED_AUDIO/AUDIO_UPLOAD.md) | Accepted files, checks, declaration |
| [Audio processing](01_MODULE_1_RECORDED_AUDIO/AUDIO_PROCESSING.md) | Hashing, conversion, splitting |
| [Transcribing recorded files](01_MODULE_1_RECORDED_AUDIO/TRANSCRIPTION.md) | Gemini for recorded files |
| [Recorded audio API](01_MODULE_1_RECORDED_AUDIO/API.md) | Upload, call, transcript and search endpoints |
| [Recorded audio database use](01_MODULE_1_RECORDED_AUDIO/DATABASE.md) | How the module uses the tables |
| [Recorded audio tasks](01_MODULE_1_RECORDED_AUDIO/DEVELOPMENT_TASKS.md) | Task list |

## 02 Live monitoring

| Document | Contents |
|---|---|
| [Module 2: live monitoring](02_MODULE_2_LIVE_MONITORING/README.md) | Module entry point |
| [Live monitoring overview](02_MODULE_2_LIVE_MONITORING/MODULE_OVERVIEW.md) | Purpose and boundaries |
| [Live monitoring requirements](02_MODULE_2_LIVE_MONITORING/REQUIREMENTS.md) | Requirements and tests |
| [LiveKit and WebRTC](02_MODULE_2_LIVE_MONITORING/LIVEKIT_WEBRTC.md) | Rooms, tracks, phone line, notice |
| [Audio streaming](02_MODULE_2_LIVE_MONITORING/AUDIO_STREAMING.md) | Frames, audio clock, buffering |
| [Live transcription](02_MODULE_2_LIVE_MONITORING/LIVE_TRANSCRIPTION.md) | Gemini live sessions and the `LiveLeg` class |
| [Live monitoring events](02_MODULE_2_LIVE_MONITORING/WEBSOCKET_EVENTS.md) | Events this module sends |
| [Live monitoring tasks](02_MODULE_2_LIVE_MONITORING/DEVELOPMENT_TASKS.md) | Task list |
| [Open issues](02_MODULE_2_LIVE_MONITORING/OPEN_ISSUES.md) | Faults and device sign-in, for the backend owner |

## 03 AI detection

| Document | Contents |
|---|---|
| [Module 3: AI detection](03_MODULE_3_AI_DETECTION/README.md) | Module entry point |
| [AI detection overview](03_MODULE_3_AI_DETECTION/MODULE_OVERVIEW.md) | Purpose and boundaries |
| [Gemini integration for detection](03_MODULE_3_AI_DETECTION/GEMINI_INTEGRATION.md) | Prompt, request and data rules |
| [Detection categories](03_MODULE_3_AI_DETECTION/DETECTION_CATEGORIES.md) | The seven categories |
| [Severity levels](03_MODULE_3_AI_DETECTION/SEVERITY_LEVELS.md) | The fixed severity rules |
| [AI detection workflow](03_MODULE_3_AI_DETECTION/AI_WORKFLOW.md) | When detection runs, quote check, merging |
| [AI detection tasks](03_MODULE_3_AI_DETECTION/DEVELOPMENT_TASKS.md) | Task list |

## 04 Alerts and incidents

| Document | Contents |
|---|---|
| [Module 4: alerts and incidents](04_MODULE_4_ALERT_INCIDENT/README.md) | Module entry point |
| [Alert management](04_MODULE_4_ALERT_INCIDENT/ALERT_MANAGEMENT.md) | Response times, ownership, server code |
| [Incident lifecycle](04_MODULE_4_ALERT_INCIDENT/INCIDENT_LIFECYCLE.md) | States and transitions |
| [Officer review](04_MODULE_4_ALERT_INCIDENT/OFFICER_REVIEW.md) | Playback, outcome and remark |
| [Audit logs](04_MODULE_4_ALERT_INCIDENT/AUDIT_LOGS.md) | The hash-chained log |
| [Alert and incident tasks](04_MODULE_4_ALERT_INCIDENT/DEVELOPMENT_TASKS.md) | Task list |

## 05 Officer dashboard

| Document | Contents |
|---|---|
| [Module 5: officer dashboard](05_MODULE_5_OFFICER_DASHBOARD/README.md) | Module entry point |
| [Dashboard overview](05_MODULE_5_OFFICER_DASHBOARD/DASHBOARD_OVERVIEW.md) | The ten screens and the home screen |
| [Interface requirements](05_MODULE_5_OFFICER_DASHBOARD/UI_UX_REQUIREMENTS.md) | Interface and Next.js rules |
| [Live monitoring screen](05_MODULE_5_OFFICER_DASHBOARD/LIVE_MONITORING_UI.md) | Live call screen |
| [Alert queue screen](05_MODULE_5_OFFICER_DASHBOARD/ALERTS_UI.md) | Alert queue |
| [Incident review screen](05_MODULE_5_OFFICER_DASHBOARD/INCIDENT_UI.md) | Alert review screen and audio player |
| [Reports and analytics](05_MODULE_5_OFFICER_DASHBOARD/REPORTING_ANALYTICS.md) | Totals, reports and accuracy figures |
| [Dashboard tasks](05_MODULE_5_OFFICER_DASHBOARD/DEVELOPMENT_TASKS.md) | Task list |
| [Module 05 final report](05_MODULE_5_OFFICER_DASHBOARD/MODULE_05_FINAL_REPORT.md) | What works, what was tested and what is blocked |

## 06 Shared backend

| Document | Contents |
|---|---|
| [FastAPI architecture](06_SHARED_BACKEND/FASTAPI_ARCHITECTURE.md) | Processes, modules, job queue |
| [Database schema](06_SHARED_BACKEND/DATABASE_SCHEMA.md) | Full SQL schema |
| [REST API contracts](06_SHARED_BACKEND/REST_API_CONTRACTS.md) | Every HTTP endpoint |
| [WebSocket contracts](06_SHARED_BACKEND/WEBSOCKET_CONTRACTS.md) | Live event contract, server and client code |
| [Module 06 final report](06_SHARED_BACKEND/MODULE_06_FINAL_REPORT.md) | What works, what was tested and which approvals are needed |
| [Authentication](06_SHARED_BACKEND/AUTHENTICATION.md) | Officer and device sign-in |
| [Error handling](06_SHARED_BACKEND/ERROR_HANDLING.md) | Status codes, retries, failure behaviour |

## 07 Mobile application

| Document | Contents |
|---|---|
| [Mobile app overview](07_MOBILE_APPLICATION/APP_OVERVIEW.md) | What the app is, and its screens |
| [Mobile app requirements](07_MOBILE_APPLICATION/APP_REQUIREMENTS.md) | Rules for device, identity and languages |
| [Calling workflow](07_MOBILE_APPLICATION/CALLING_WORKFLOW.md) | A call from sign-in to end |
| [LiveKit in the app](07_MOBILE_APPLICATION/LIVEKIT_INTEGRATION.md) | Joining the room from the app |
| [Mobile app tasks](07_MOBILE_APPLICATION/DEVELOPMENT_TASKS.md) | Task list |
| [Backend handoff](07_MOBILE_APPLICATION/BACKEND_HANDOFF.md) | The device API that the calling app needs |
| [Module 07 final report](07_MOBILE_APPLICATION/MODULE_07_FINAL_REPORT.md) | What works, what was tested and what is missing |

## 08 Security and privacy

| Document | Contents |
|---|---|
| [Security](08_SECURITY_PRIVACY/SECURITY.md) | Technical controls |
| [Data privacy](08_SECURITY_PRIVACY/DATA_PRIVACY.md) | Legal calls, retention, checks before live use |
| [Access control](08_SECURITY_PRIVACY/ACCESS_CONTROL.md) | Who can do what |
| [Security baseline](08_SECURITY_PRIVACY/SECURITY_BASELINE.md) | What is built, partial or missing, with evidence |
| [Security and privacy tasks](08_SECURITY_PRIVACY/DEVELOPMENT_TASKS.md) | Task list, with what is done |
| [Module 08 final report](08_SECURITY_PRIVACY/MODULE_08_FINAL_REPORT.md) | What was built and tested, what remains, and who must decide |

## 09 Testing and validation

| Document | Contents |
|---|---|
| [Testing strategy](09_TESTING_VALIDATION/TESTING_STRATEGY.md) | Kinds of test and how to run them |
| [AI evaluation](09_TESTING_VALIDATION/AI_EVALUATION.md) | Measuring false alarms, misses and transcription |
| [Acceptance criteria](09_TESTING_VALIDATION/ACCEPTANCE_CRITERIA.md) | Tests T1 to T12 |

## 10 Team and project management

| Document | Contents |
|---|---|
| [Team assignment](10_TEAM_PROJECT_MANAGEMENT/TEAM_ASSIGNMENT.md) | Work areas and owners |
| [Git workflow](10_TEAM_PROJECT_MANAGEMENT/GIT_WORKFLOW.md) | Branches, commits, reviews |
| [Development roadmap](10_TEAM_PROJECT_MANAGEMENT/DEVELOPMENT_ROADMAP.md) | Seven stages and the demo |
| [Integration guidelines](10_TEAM_PROJECT_MANAGEMENT/INTEGRATION_GUIDELINES.md) | How the parts fit together safely |
