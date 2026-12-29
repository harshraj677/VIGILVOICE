# Severity levels

*Specification: Section 6.*

The model describes a finding. Fixed rules decide its severity.

| Condition, first match wins | Severity |
|---|---|
| Immediate (`now`), and distress, planned violence or escape | Critical |
| Highly specific, any category except abuse | High |
| Any other distress | High |
| Somewhat specific, or expected now or within days | Medium |
| Everything else | Review |

```python
def severity(f: Finding) -> Severity:
    """Fixed rules, never a model's own confidence score."""
    if f.immediacy == "now" and f.category in ("distress", "planned_violence", "escape"):
        return "critical"
    if f.specificity == "high" and f.category != "abuse":
        return "high"
    if f.category == "distress":
        return "high"
    if f.specificity == "some" or f.immediacy != "none":
        return "medium"
    return "review"
```

## The two inputs

| Input | Values | Meaning |
|---|---|---|
| `specificity` | `none`, `some`, `high` | Does it name a person, place, time or means? |
| `immediacy` | `none`, `days`, `now` | How soon is it expected? |

## Every result

Produced by running the function above. Each cell lists the severity for no time frame, days and now.

| Category | Specificity none | Specificity some | Specificity high |
|---|---|---|---|
| Distress | High, high, critical | High, high, critical | High, high, critical |
| Planned violence, escape | Review, medium, critical | Medium, medium, critical | High, high, critical |
| Threat, coercion, prohibited activity | Review, medium, medium | Medium, medium, medium | High, high, high |
| Abuse | Review, medium, medium | Medium, medium, medium | **Review**, medium, medium |

Two results to raise with prison operations:

- Highly specific abuse with no time frame ranks below somewhat specific abuse. See [G19](../PROJECT_STATUS.md#known-gaps-in-the-specification).
- An immediate threat that names nobody is only medium, and a highly specific immediate threat is high, never critical.

## Changing the rules

The department should agree this table before launch. Any change to it is a logged change to the system. Update the function, this page and the tests together.

[Alert management](../04_MODULE_4_ALERT_INCIDENT/ALERT_MANAGEMENT.md) defines what each severity means for response times.
