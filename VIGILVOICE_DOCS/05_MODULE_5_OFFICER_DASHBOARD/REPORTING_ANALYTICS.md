# Reports and analytics

*Specification: Sections 9, 10 and 11.*

## Dashboard totals

| Total | Proposed definition |
|---|---|
| Recordings analysed | Calls finished today, in this prison |
| Live calls now | Monitored calls in progress |
| Flagged today | Alerts raised today |
| Awaiting review | Alerts not yet closed |

The home screen also shows flags by category, the share of reviewed flags that were confirmed, and the blind sample result. Use Indian Standard Time for "today", and write the time zone in exports.

## Reports

| Option | Values |
|---|---|
| Filters | Date range, category, prison |
| Formats | PDF or CSV |
| Large exports | Prepared by a worker, then offered for download |
| Roles | Supervisor. Auditor without names, see [G18](../PROJECT_STATUS.md#known-gaps-in-the-specification) |

Every export writes an audit entry. In CSV files, put a quote mark before any remark that starts with `=`, `+`, `-` or `@`, or a spreadsheet may run it as a formula.

**Built, 29 December:** date range, counts by day, week or month, CSV, and print or PDF through the browser. Every export and print is audited. **Not built:** the category filter and exports prepared by a worker.

## Showing accuracy honestly

- **False alarm rate:** false alarms divided by all reviewed alerts, by category and week. Decide whether "unclear" counts as reviewed, and say so on the screen.
- **Missed calls:** misses found in the blind sample, always with the sample size and uncertainty. "1 missed in 210 checked" is honest. "99.5% accurate" is not.
- **Little data:** show counts instead of percentages when there are few reviews.

[AI evaluation](../09_TESTING_VALIDATION/AI_EVALUATION.md) explains the measurements.

## Do not report

Do not rank prisoners or contacts by number of flags. An unverified flag says nothing reliable about a person.
