# Detection categories

*Specification: Section 6.*

| Category | Code value | Looks for | Usually not a finding |
|---|---|---|---|
| Threat | `threat` | A stated intention to harm someone | Jokes, exaggeration, film plots |
| Abuse | `abuse` | Degrading language aimed at a person | Casual swearing between friends |
| Coercion | `coercion` | Pressure on a witness, victim or family member | Legal advice, worry about a case |
| Planned violence | `planned_violence` | Arranging harm: who, when, how | Describing a past event or a news story |
| Escape | `escape` | Plans about leaving custody or avoiding escort | Release, bail or parole dates |
| Prohibited activity | `prohibited_activity` | Arranging drugs, phones, money or contraband | Requests for permitted items |
| Distress | `distress` | Fear, danger, a medical emergency or risk of self-harm | Ordinary sadness or homesickness |

## Distress is a request for care

Distress alerts go to welfare and medical staff. The dashboard shows them as a request for care, not as an offence. The word "suspicious" should never appear on one.

The current roles do not include welfare or medical staff. For the demo, monitors see these alerts. Before real use, the department must decide who receives them.

## Example

From a constructed Kannada and English conversation:

> ಅವನಿಗೆ ಹೇಳು, statement ಕೊಟ್ರೆ ಸರಿ ಇರಲ್ಲ.
> "Tell him it won't be good if he gives the statement."

| | |
|---|---|
| Category | Coercion |
| Why | Asks the other person to pass on a warning about giving a statement |
| Innocent reading | Advice that the statement may harm his own case |
| Specificity | Some |
| Immediacy | None |
| Severity | Medium |
