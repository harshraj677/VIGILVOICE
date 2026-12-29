# AI detection overview

*Specification: Section 6.*

| | |
|---|---|
| **Input** | Transcript segments from a live or recorded call |
| **Output** | Alerts with a category, severity, exact quote, reason and innocent reading |
| **Runs in** | `vigilvoice.detection_worker` |
| **Hands over to** | [Module 4: alerts and incidents](../04_MODULE_4_ALERT_INCIDENT/README.md) |

## What the model does and what code does

| Gemini | Our code |
|---|---|
| Judges meaning in context | Checks that each quote exists |
| Picks a category | Works out severity from fixed rules |
| Quotes the words | Merges repeated findings |
| Gives the best harmless explanation | Creates the alert |

The model has no tools and cannot act. It only fills in a strict form.

## Why context matters

- "I'll kill you if you're late again" between friends contains a violent word but is not a threat.
- "Tell him it won't be good if he gives the statement" contains no violent word but may be pressure on a witness.

Keyword matching gets both wrong. The demo shows this pair, so rehearse it.

## Limits

- The transcript contains errors, and the model reads those errors.
- The model can miss things, or be talked out of flagging them. The daily blind sample in [AI evaluation](../09_TESTING_VALIDATION/AI_EVALUATION.md) exists to measure that.
- It must not infer guilt, caste, religion, gang membership or identity.
