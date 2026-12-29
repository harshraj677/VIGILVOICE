# Data privacy

*Specification: Sections 3, 10 and 13. This is engineering input and not legal advice.*

## Private legal calls

Calls to an advocate are never recorded, transcribed or analysed. We store only that a private call took place, its time and its length.

This depends on the advocate's number being registered correctly. If a lawyer is listed as an ordinary contact, the call will be recorded. The department needs a process for checking advocates' numbers, and a way to report and destroy a recording made by mistake.

## What we collect

| Data | Why | Sent to Gemini |
|---|---|---|
| Call audio and transcript | Screening | Yes |
| Inmate name and number | Linking calls to a person | No |
| Contact's phone number and relation | Approving calls | No |
| Officer actions | Accountability | No |

Callers may say names and other personal details aloud. Those are in the audio and will be sent.

The people prisoners call have not been accused of anything, but their voices are recorded too. They hear the notice and can hang up.

## Retention

Proposed by the specification, for counsel to confirm.

| Data | Period |
|---|---|
| Calls with no flag | 90 days |
| Calls with a false alarm | 90 days after closing |
| Confirmed incidents | Until the case and any appeal are over |
| Audit and access logs | At least 1 year, longer if the department requires |
| Private legal calls | No content is ever stored |

No period is given for calls whose alert was closed as "unclear". Ask counsel.

The DPDP Rules, 2025 require certain data and logs to be kept for at least one year, from May 2027. Counsel should confirm whether 90 days is allowed or an exemption applies.

Deletion covers the audio, its key, the transcript and the quotes stored in alerts. Backups need the same rule. See [G10](../PROJECT_STATUS.md#known-gaps-in-the-specification).

## Before any live use

- [ ] A Karnataka rule or order that expressly allows recording and automated analysis
- [ ] Approved notice wording for prisoners and for the people they call
- [ ] A process for registering and checking advocates' numbers
- [ ] Approval to use a cloud service for this data, and in which region
- [ ] The certificate process for electronic records, if recordings may go to court
- [ ] A way for prisoners and families to complain and get an answer
