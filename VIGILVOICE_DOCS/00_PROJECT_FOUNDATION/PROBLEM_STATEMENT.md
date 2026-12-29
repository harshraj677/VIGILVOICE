# Problem statement

*Sources: specification Sections 1, 2 and 9, the companion research paper and the event FAQ. Reviewed 29 December 2026.*

> `PENDING VERIFICATION`: the official Problem Statement 7 document has not been found in the project files. This page is a summary taken from our own documents. Compare it with the original wording before relying on any requirement here.

**Problem:** PS 7, "AI-Powered Prison Voice Intelligence & Real-Time Threat Detection Web Application" (title as cited in the research paper)

## Event

| | |
|---|---|
| Event | Code for the District, District Innovation Hackathon 2026 |
| Dates | 29 and 30 December 2026, 36 hours |
| Venue | PESITM Campus, Shivamogga, Karnataka |
| Judges | Police and technical juries |
| Internet | Provided, but speed and stability may vary |
| Submission time and format | `PENDING VERIFICATION`. Not stated in the FAQ text |

### Judging criteria

1. Innovation and creativity
2. Technical complexity and implementation
3. Feasibility and practicality
4. Relevance to the given problem statement
5. Overall quality and effectiveness

The FAQ forbids plagiarism and copied projects. `PENDING VERIFICATION`: ask the organisers whether code and documents prepared before the event may be used.

## What it asks for

A web application that analyses prison calls, both recorded and live, and helps officers find conversations that need attention.

| Part | Request |
|---|---|
| Module 1 | Upload recordings, convert speech to text, mark suspicious passages with timestamps, search earlier recordings |
| Module 2 | Connect to an authorised live feed, show text in near real time, alert designated officers immediately |
| Module 3 | Detect concerns from context in seven categories, in Kannada and English, then classify and prioritise them |
| Module 4 | Acknowledge, escalate, add remarks and track actions |
| Module 5 | Dashboard totals, category reports, history and audit logs |
| Section 4 | Ten screens |
| Section 6 | A working end-to-end prototype with sample recordings |
| Section 8 | Authorised feeds only, restricted access, encryption, audit logs, human verification, measurable errors, and no use of voice as proof of identity |

## Suggested technology

Python, React, PostgreSQL, WebRTC and WebSocket are all in the brief's suggested stack, and we use them all. Version 1 of the specification says Node.js is on that list too. Version 2 chose Python for the backend instead, and the team has confirmed this. The brief suggests Whisper or Indic models for speech. We start with Gemini and keep an Indic model as the replacement.

## Design references

The brief links to five screenshots: a transcription tool, a critical-industries monitor, a threat detection view, a security operations alert list and an analytics dashboard. [Interface requirements](../05_MODULE_5_OFFICER_DASHBOARD/UI_UX_REQUIREMENTS.md) shows how we use each one.

## Differences between our sources

| Topic | Difference | What we follow |
|---|---|---|
| Official text | The specification and research paper cite the problem statement. The team brief, researched up to 28 December, had only the titles | The specification, until the original is checked |
| Meaning of PS 7 | The team brief guessed at camera monitoring from the title "Prison Security". The research paper gives a title about voice | Voice. The brief itself says its details are interpretations |
| Backend language | Version 1 of the specification uses Node.js. Version 2 uses Python | Version 2, confirmed by the team |
| Mobile app | Not in the problem statement. Added by the specification | An optional addition, built last |
| Speech model | The brief suggests Whisper or Indic models. We use Gemini | Gemini, confirmed by the team. Be ready to explain this to the judges |
