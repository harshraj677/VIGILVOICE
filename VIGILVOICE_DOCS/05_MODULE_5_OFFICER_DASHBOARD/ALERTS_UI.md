# Alert queue screen

*Specification: Sections 7 and 9.*

## The queue

| Column | Notes |
|---|---|
| Severity | Word and colour |
| Category | One of seven |
| Call | Call number, and "live" or the time in the call |
| Waiting | Time since the alert was raised |
| State and owner | Who has it |

Sort by severity, then by longest waiting. Filter by severity, category and state. Do not show inmate names.

`J` and `K` move through the queue. **Proposed:** `Enter` opens an alert.

## New alerts

| Severity | Presentation |
|---|---|
| Critical | Full-width banner with sound |
| High | Banner with sound |
| Medium | Appears at the top of the queue |
| Review | Appears in the queue |

New rows must not move the row the officer is about to click. **Proposed:** hold new medium and review rows behind a "3 new alerts" button while the pointer or keyboard focus is in the queue.

## Cases to handle

| Case | What to show |
|---|---|
| Another officer took it (409) | "Officer 114 has taken this alert", and update the row |
| Past its time limit | "Overdue", in words |
| No alerts | "No alerts waiting", with the transcription status beside it |
| Connection lost | "Reconnecting". Then load the queue again, as well as the missed events |
