# The dashboard in English, Kannada and Hindi

*30 December 2026.* An officer can use the whole dashboard in English, Kannada (ಕನ್ನಡ) or Hindi (हिन्दी): every page,
button, form, message and the AI's reports. English is the default. The choice is in the top bar and on the sign-in page, and
again beside "What happened in the conversation" in a report. It is one choice for everything, kept in the browser for each officer.

**Nobody who speaks Kannada or Hindi has checked any of this yet.** The fixed wording was written by a machine and
the rest is translated by a model. Before use outside a demonstration, a person who speaks the language must
read `dashboard/src/lib/phrases.ts`, `backend/vigilvoice/web/call-words.js`, `kannada.py` or `hindi.py`, and a set of real translations.

## The screens

- Every phrase is in `dashboard/src/lib/phrases.ts`: English, Kannada, Hindi. The English in a component is the key:
  `t("Open alert")`. **A phrase that is missing from the table stops the build.**
- Whole sentences are translated, with `{values}` in them, because each language has its own order of words. `tn` chooses
  between one and many, `T` puts a link or bold text into a phrase, `l` translates a label that comes from a code.
- `"Open|account"` is the second meaning of "Open". English shows only what stands before the `|`.
- **Messages of the backend stay English in the API** and are translated on the page (`say`, `Said`). One that is not in
  the table is shown in English with "The service answered in English:". A test reads the backend's source and
  fails when a message has no translation.
- **The call page** (`/call`, `backend/vigilvoice/web/`) has the same three languages, with its words in `call-words.js`. It
  starts in the language of the browser; a choice is kept in the address, because this page stores nothing on a device. The
  notice that a call is recorded, and the buttons to join and to end, always stand in all three languages.
- Digits stay 0-9 and times are India time in every language.

**To add a language:** `Lang` and `LANGS` in `i18n.ts`, a third text for each phrase (also in `call-words.js`), a font in `layout.tsx`; `Language`, `SCRIPT`,
`ASKED` and the checks in `translation.py`; a file like `hindi.py` in `wording.py`; a migration for the `language` check.

## The AI's reports

The analysis runs once and writes English, as before. A translation is a second layer on top of it:

| Text | Translation from | Model needed |
|---|---|---|
| Headings, categories, severities, statuses, answers | `dashboard/src/lib/phrases.ts` | No |
| Severity reasons, standard notes and checks, the overall risk | `vigilvoice/kannada.py` and `hindi.py`, by the exact English sentence (`wording.py`) | No |
| Summary, explanation, innocent reading, uncertainty, checks that the AI wrote | `translation.py`, kept in `report_translations` | Once |
| Quotes that were not said in the officer's language, or are in other letters | The same, from the **original words** with the lines around them | Once |

- **Nothing is analysed again.** No prompt, severity rule, finding, quote, time, alert or decision is touched. The
  report endpoint gives the same answer in every language.
- **A translation belongs to exact words.** It is kept by a hash of them (for a quote, also of its line). If a finding
  gets another explanation, the old translation no longer fits and is not shown.
- **Quotes are never replaced.** The original words stay on top, with their language, time and marks. The English and the
  officer's language stand below and say that a machine made them.
- **On paper the summary is in the chosen language only**, and in another language it says that it is an AI-generated translation.
  Every other text of such a report is printed with the English it was made from. "Show the English original too"
  adds the English everywhere, on the screen and on paper.
- **"Analyse again" makes a new summary, and it gets a new translation.** The page follows the analysis to its end, shows
  the new English at once and asks for its translation if another language is chosen. The old one is not shown again.

## Asking for one

1. The page asks `GET …/report/translation?language=kn` (or `hi`). If something was never translated, it sends one `POST`.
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
| Script | Fewer than 60% of the letters are Kannada (Devanagari for Hindi), not counting words repeated from the original |
| Numbers | A number of the original is missing |
| Negation | The original denies something ("not", "never", "नहीं") and the translation has no form that does |
| Doubt | The original says "may", "possibly", "unclear" and the translation has no such word |
| Form | Empty, missing, given twice, or far too long |

One that is refused is asked for once more, with the reason. If it fails again it is left out. These checks find signs
of a mistake; **they do not prove that a translation is right.** They cannot see a wrong word, a threat made
milder or stronger in other ways, or which part of a sentence is denied. A few words that only look like a denial can pass.

## When there is no translation

The page never shows English as if it were a translation. The original is shown with "Translation unavailable", in the
officer's language, beside it, and the top of the page says why, with "Try again".

| State | Meaning |
|---|---|
| `ready` | Everything has its translation |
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
| `test_e2e_languages.py` | Every page, the dialogs of an alert and the sign-in page in Kannada and in Hindi, for a supervisor and an auditor: no English left, nothing wider than the screen at three widths, the choice is kept | The model |
| `test_e2e_kannada.py` | Also the built dashboard and Chrome: switching both ways, two recordings, "Analyse again", evidence and times, fonts, three widths, paper and PDF, alerts, failures | The models |
| `test_translation_real.py` | Gemini, 2 to 4 requests, only with `VIGILVOICE_REAL_GEMINI=1` | Nothing |
| `test_call_page.py`, `test_browser_call.py` | The call page: every text in both languages, the same words as the dashboard, a change of language during a call | |
| `dashboard/tests/i18n.test.ts` | Every phrase in both languages: letters, placeholders, denials, doubts; every message of the backend | |

## Limitations

- **No translation by the real model has been seen yet.** Its allowance was spent on 30 December 2026, so nothing is
  known about how good it is, how long it takes or how often our checks refuse it.
- No speaker of Kannada or Hindi has checked the fixed wording, the prompt or the checks.
- Never translated: the words of a call in the transcript, what officers wrote, names, codes in the audit log, and the CSV
  files. The date fields follow the language of the browser.
- **Lists and banners ask for the translations they lack, by themselves** (`dashboard/src/lib/list-words.ts`): once for each
  call and language, a few calls at a time. Until one has come the English is shown, marked "Being translated"; when none
  can be made, "Translation unavailable". Each call in a list can so spend one request of the daily allowance, and after
  the allowance is used up new alerts stay in English until the next day. `GET /v1/alerts` itself still asks for nothing.
- Each language of a report needs its own request, from the same daily allowance.
- The choice of language is kept in the browser, not in the account.
- Kannada or Hindi written in Latin letters is translated into its own letters like any other language.
