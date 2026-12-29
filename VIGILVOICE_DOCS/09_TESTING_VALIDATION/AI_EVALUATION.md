# AI evaluation

*Specification: Section 11.*

The problem statement asks for measurable false positives and negatives. We measure four things.

| Measure | How |
|---|---|
| False alarms | False alarms divided by all reviewed alerts, by category and week |
| Missed calls | Each day, put a random sample of unflagged calls into the queue without marking them. The default is 20 a day |
| Transcription | Type out 30 minutes of audio per language and compare it with the machine transcript |
| Officer attention | Insert known test alerts at a low rate, and tell staff that this happens |

Blind samples and test alerts need somewhere to be stored first. See [G9](../PROJECT_STATUS.md#known-gaps-in-the-specification).

## The scripted test set

20 calls, 10 of them harmless but heated. For each, write down the expected category and time **before** running detection.

Include:

- all seven categories
- Kannada, English and mixed versions of one script
- violent words with a harmless meaning
- a real concern with no violent words
- someone telling the system to ignore its instructions
- quiet, noisy and overlapping speech

Report results per call: found, missed, false alarm, or wrong category. Keep some calls out of prompt development, or the results will look better than they are.

## Reporting the results

Judges may ask for an accuracy figure. Report results on our own test calls, with the number of calls, and nothing broader.

> "On 20 acted calls, it raised alerts on 9 of the 10 it should have, and on 2 of the 10 harmless ones."

Those numbers are an example, not a result.

Always show uncertainty. Finding no misses in 300 calls only means the miss rate is probably under 1%.

For Kannada, also report the character error rate. Kannada joins endings to words, so one wrong ending counts as a whole wrong word.

## Record of runs

| Date | Prompt | Model | Calls | Found | Missed | False alarms | Notes |
|---|---|---|---|---|---|---|---|
| | | | | | | | No runs yet |
