# Reports in English and Kannada

*30 December 2026.* An officer can read a call's intelligence report and an AI alert in English or in Kannada
(ಕನ್ನಡ). English is the default. The choice is beside "What happened in the conversation" in a report, and above an alert. It
counts for the whole report and is kept in the browser for each officer.

**Nobody who speaks Kannada has checked any of this yet.** The fixed wording was written by a machine and
the rest is translated by a model. Before use outside a demonstration, a person who speaks both languages must
read `backend/vigilvoice/kannada.py`, `dashboard/src/lib/i18n.ts` and a set of real translations.

## How it works

The analysis runs once and writes English, as before. Kannada is a second layer on top of it:

| Text | Kannada from | Model needed |
|---|---|---|
| Headings, categories, severities, statuses, answers | `dashboard/src/lib/i18n.ts` | No |
| Severity reasons, standard notes and checks, the overall risk | `vigilvoice/kannada.py`, by the exact English sentence | No |
| Summary, explanation, innocent reading, uncertainty, checks that the AI wrote | `translation.py`, kept in `report_translations` | Once |
| Quotes that are not mostly in Kannada letters | The same, from the **original words** with the lines around them | Once |

- **Nothing is analysed again.** No prompt, severity rule, finding, quote, time, alert or decision is touched. The
  report endpoint gives the same answer in both languages.
- **A translation belongs to exact words.** It is kept by a hash of them (for a quote, also of its line). If a finding
  gets another explanation, the old translation no longer fits and is not shown.
- **Quotes are never replaced.** The original words stay on top, with their language, time and marks. English and Kannada
  meanings stand below and say that a machine made them.
- **On paper the summary is in the chosen language only**, and in Kannada it says that it is an AI-generated translation.
  Every other text of a Kannada report is printed with the English it was made from. "Show the English original too"
  adds the English everywhere, on the screen and on paper.
- **"Analyse again" makes a new summary, and it gets a new translation.** The page follows the analysis to its end, shows
  the new English at once and asks for its Kannada if Kannada is chosen. The old Kannada is not shown again.

## Asking for one

1. The page asks `GET …/report/translation?language=kn`. If something was never translated, it sends one `POST`.
2. The API notes the time in `report_translations`. It cannot write a translation.
3. The detection worker, in a lane of its own, puts everything that is missing in one request (more only above
   `TRANSLATION_MAX_CHARS`), checks each answer and keeps the good ones.
4. The page shows the English original, marked "being translated", until then.

Threat detection comes first: this lane waits while an analysis is due, stops while detection is paused, and has
its own daily limit inside that of detection. Its failures never pause detection. **Google counts requests by
model**, so with the same model a translation uses the same allowance of the day. `TRANSLATION_MODEL` can name another.

## Checking a translation

| Check | Refused when |
|---|---|
| Script | Fewer than 60% of the letters are Kannada, not counting words repeated from the original |
| Numbers | A number of the original is missing |
| Negation | The original denies something ("not", "never", "नहीं") and the Kannada has no form that does |
| Doubt | The original says "may", "possibly", "unclear" and the Kannada has no such word |
| Form | Empty, missing, given twice, or far too long |

One that is refused is asked for once more, with the reason. If it fails again it is left out. These checks find signs
of a mistake; **they do not prove that a translation is right.** They cannot see a wrong word, a threat made
milder or stronger in other ways, or which part of a sentence is denied. A few Kannada words that only look like a denial can pass.

## When there is no translation

The page never shows English as if it were Kannada. The original is shown with "ಅನುವಾದ ಲಭ್ಯವಿಲ್ಲ (Translation
unavailable)" beside it, and the top of the page says why, with "Try again".

| State | Meaning |
|---|---|
| `ready` | Everything has its Kannada |
| `missing` | Something was never asked for, or the last failure is more than an hour old |
| `waiting` | Asked for, not finished |
| `partial`, `unavailable` | Tried; some or all of the AI's texts have none. `reason`: `limit_spent`, `rate_limited:…`, `auth:…`, `detection_paused:…`, `transient:…`, or `null` when our checks refused it |

## Storage

Migration `0015` adds one table, `report_translations`: a row for each call and language. **It needs a second
reviewer.** The API reads its own prison's rows and may only set `requested_at`; the worker writes the rest and
cannot create or delete a row; a private call can have none. Going back to `0014` drops the table, which loses
translations only. Requests, results and readings are audited without any text.

**After taking this version:** back up, then `python -m alembic upgrade head`, or the API and the workers do not start.

## Settings

| Setting | Default (PROPOSED) | |
|---|---|---|
| `TRANSLATION_ENABLED` | `true` | Has no effect without detection |
| `TRANSLATION_MODEL` | empty | The same model as detection |
| `TRANSLATION_DAILY_REQUESTS` | 60 | In 24 hours, all prisons |
| `TRANSLATION_TIMEOUT_S` | 60 | |
| `TRANSLATION_MAX_CHARS` | 12000 | Of the originals, in one request |
| `TRANSLATION_MAX_ATTEMPTS` | 3 | After a timeout or a server error |

## Tests

| File | Real | Fake |
|---|---|---|
| `test_translation.py` | PostgreSQL, the API, the worker's lane, every fixed sentence, the checks, migration 0015 | The models |
| `test_e2e_kannada.py` | Also the built dashboard and Chrome: switching both ways, two recordings, "Analyse again", evidence and times, fonts, three widths, paper and PDF, alerts, failures | The models |
| `test_translation_real.py` | Gemini, 1 or 2 requests, only with `VIGILVOICE_REAL_GEMINI=1` | Nothing |
| `dashboard/tests/i18n.test.ts` | Every fixed phrase and label | |

## Limitations

- **No translation by the real model has been seen yet.** Its allowance was spent on 30 December 2026, so nothing is
  known about how good it is, how long it takes or how often our checks refuse it.
- No Kannada speaker has checked the fixed wording, the prompt or the checks.
- Still in English: the menu, the home page, the banners, live monitoring, the audio player, messages about errors, and the
  buttons and forms with which an officer decides. What officers wrote is never translated.
- The alert queue shows a translation only if the report or the alert was opened in Kannada before.
- The choice of language is kept in the browser, not in the account.
- Kannada written in Latin letters is translated into Kannada letters like any other language.
