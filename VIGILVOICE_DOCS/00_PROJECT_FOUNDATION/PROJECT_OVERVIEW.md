# Project overview

*Specification: Section 1. Reviewed 29 December 2026. The event is on 29 and 30 December 2026. See [Problem statement](PROBLEM_STATEMENT.md).*

## The problem

Fifty prison phones in use for 8 hours each would produce 400 hours of audio a day. The 8 hours is an assumption, not a measured figure. Officers cannot listen to all of it, so they need to know what to hear first.

## The product

VIGILVOICE transcribes authorised calls, looks for seven kinds of concern, and puts the most urgent at the top of a queue. Each alert shows the exact words, the reason and the most likely harmless explanation. An officer listens to the clip and decides.

It handles two kinds of audio:

- **Recorded calls,** uploaded as files
- **Live calls,** made from a fixed calling point and transcribed as people speak

## Who uses it

| User | What they do |
|---|---|
| Prisoner | Calls an approved contact from the calling point |
| Monitor | Listens to flagged calls and decides alerts |
| Supervisor | Handles escalated alerts and exports reports |
| Auditor | Reads the audit log. Cannot listen to calls |
| Administrator | Manages users and settings. Cannot listen to calls |

## Main decisions

| Decision | Why |
|---|---|
| Python and FastAPI backend, no Node.js service | One language for the API, audio, detection and evaluation. The Google and LiveKit SDKs and the Indic speech models that may replace Gemini are all used from Python |
| The prisoner app runs only on a fixed device owned by the department | The Model Prisons Act bans prisoners from possessing or using mobile phones (s. 41) |
| Calls to an advocate are never recorded or analysed | Legal communication is privileged. The gate comes before the recorder, so there is nothing to delete later |
| Each side of a call is transcribed separately | Gemini live transcription does not tell speakers apart. Two streams solve this without voice recognition |
| An alert must quote words from the transcript | Code checks each quote and drops any finding that fails |
| Severity comes from a fixed table | A model's own confidence score is not a reliable probability |
| No alert has an automatic consequence | The problem statement requires an officer to verify every alert |

## What is outside the scope

- Identifying a person by voice
- Any automatic action against a prisoner or contact
- Phones owned by prisoners
- Real prison calls during the hackathon

The full list is in [Prototype limitations and assumptions](REQUIREMENTS.md#prototype-limitations-and-assumptions).

The mobile app is an addition to the brief, which asks for a web application. If time runs short, a browser page that joins the same call replaces it and nothing else changes.

## Foundation documents

| Document | Answers |
|---|---|
| [Problem statement](PROBLEM_STATEMENT.md) | What were we asked to build? |
| [Requirements](REQUIREMENTS.md) | What must the system do? |
| [System architecture](SYSTEM_ARCHITECTURE.md) | How do the parts work together? |
| [Technology stack](TECHNOLOGY_STACK.md) | What do we build it with? |
| [Development readiness](DEVELOPMENT_READINESS.md) | Can we start? |
| [Project status](../PROJECT_STATUS.md) | What is unresolved? |
