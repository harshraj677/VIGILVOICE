# Data privacy

*Specification: Sections 3, 10 and 13. This is engineering input and not legal advice.*

## Private legal calls

Calls to an advocate are never recorded, transcribed or analysed. We store only that a private call took place, its time and its length.

This depends on the advocate's number being registered correctly. If a lawyer is listed as an ordinary contact, the call will be recorded. The department needs a process for checking advocates' numbers, and a way to report and destroy a recording made by mistake.

### What decides that a call is private

If it is not certain that a call may be monitored, it is not. `backend/vigilvoice/authorization.py` decides:

| What is on record | Result |
|---|---|
| The contact is not verified | No call |
| The contact is marked privileged | Private call |
| The mark is missing | Private call |
| The relation is empty | Private call |
| The relation says "advocate", "legal aid" or similar, in English, Hindi or Kannada, but there is no mark | Private call |
| The number is a privileged contact of anyone in the prison | Private call |
| Verified, not marked, and nothing of the above | Monitored, if there is an authority |
| Production, and no approved rule for classifying contacts (`CONTACT_POLICY_REF`) | Monitored calls are refused. Private calls work |

The reason goes into the audit log, so that staff can correct the entry. The answer is checked again at each notice
and every 2 seconds during the call. If it has become no, or cannot be found out, the call ends.

**Decisions for the department:**

- The list of words is a proposal. It cannot find a lawyer who is listed as "friend".
- What was recorded before a contact was marked privileged **is kept**, because deleting it could destroy evidence.
  Who may look at it, and who destroys it?
- An order for monitoring is only a text until migration `0013` is approved. Then it can be checked and revoked.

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

**Built:** `python -m vigilvoice.retention` reports what is old enough and why the rest is kept. No period is set in the
code, so today nothing is ever due. It can delete the audio of calls, but only with an approved period and
policy reference, a switch, a list of calls on hold, and two people: a supervisor who proposes and an
administrator who approves. Nothing runs it by itself. It keeps every call that is in an incident or has a
finding that is open, unclear or confirmed. It never touches the audit log.

**Not built:** deleting transcripts, findings and quotes. The database refuses that today, on purpose.

Deletion covers the audio, its key, the transcript and the quotes stored in alerts. Backups need the same rule. See [G10](../PROJECT_STATUS.md#known-gaps-in-the-specification).

## Before any live use

- [ ] A Karnataka rule or order that expressly allows recording and automated analysis
- [ ] Approved notice wording for prisoners and for the people they call
- [ ] A process for registering and checking advocates' numbers
- [ ] Approval to use a cloud service for this data, and in which region
- [ ] The certificate process for electronic records, if recordings may go to court
- [ ] A way for prisoners and families to complain and get an answer
