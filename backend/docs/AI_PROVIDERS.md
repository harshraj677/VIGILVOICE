# AI providers: Gemini and Sarvam

VIGILVOICE can use two AI companies. **Gemini is the default.** Sarvam AI is an addition for Hindi,
Kannada, English and mixed speech. Both go through the same checks, limits, tables and alerts.

Contracts were read on docs.sarvam.ai and tried with synthetic data on 29 December 2026.

| Task | Gemini | Sarvam |
|---|---|---|
| Live speech | `gemini-transcribe-live-1` (`gemini_live.py`) | `saaras:v4`, Realtime API (`sarvam_live.py`) |
| Recorded files | `gemini-transcribe-1` (`gemini_file.py`) | `saaras:v4`, Batch API (`sarvam.py`) |
| Threat detection | `gemini-3.5-flash-lite` (`detection.py`) | `sarvam-105b`, Chat Completions v2 (`sarvam.py`) |

The choice is made in one place, `vigilvoice/providers.py`.

## Set up

In `backend/.env`, then restart the workers:

```text
AI_PROVIDER=SARVAM            # GEMINI (default) or SARVAM, for everything
TRANSCRIPTION_PROVIDER=       # empty: AI_PROVIDER. Live and recorded speech
DETECTION_PROVIDER=           # empty: AI_PROVIDER
AI_FALLBACK_PROVIDER=         # empty: nobody else is asked
SARVAM_API_KEY=<your key from dashboard.sarvam.ai>
SARVAM_STT_MODEL=saaras:v4
SARVAM_LLM_MODEL=sarvam-105b
DETECTION_ENABLED=true        # needed for detection with either provider
```

`python -m vigilvoice.check` says which provider does what, and what is missing. It never prints a key.

Common choices:

- **Sarvam hears, Gemini judges:** `TRANSCRIPTION_PROVIDER=SARVAM`, `DETECTION_PROVIDER=GEMINI`.
- **Compare on one call:** change `DETECTION_PROVIDER`, restart, then run
  `python -m vigilvoice.reanalyse CALL_ID`. Findings already there are kept.

`SARVAM_LIVE_ENABLED` and `SARVAM_FILE_ENABLED` (both true) switch off one part. `SARVAM_STT_MODE` is
`verbatim`: the words as spoken, for evidence. `codemix` writes English words in Latin letters.

## Fallback

Off unless `AI_FALLBACK_PROVIDER` is set, because **it sends calls to a second company**. Both must be
approved for the data first.

| Task | The other provider is asked |
|---|---|
| Live | When a session cannot open because of the key, balance or rate, or fails to open twice in a row. Each new session tries the first provider again. Audio not yet answered is sent again, as after any broken session |
| Recorded | At once when the first refuses the key or balance; otherwise from the third attempt at a part |
| Detection | On the job's next attempt after a failure or an invalid reply. A miscopied quote goes back to the same model |

Every request counts toward the same attempt and daily limits, whoever answers. A refusal by our own
rules (not monitored, budget spent) is final and is never tried elsewhere. The provider that did the work
is stored; a transcript made by both is named `sarvam+google`.

## How Sarvam is used

- **Sign-in:** header `api-subscription-key`, sent only to `api.sarvam.ai`.
- **Live:** `wss://api.sarvam.ai/speech-to-text-realtime/ws`, one session per side, so speakers are told
  apart by channel. 100 ms pieces of 16 kHz PCM. Word times come from Sarvam and are turned into call times.
  `SARVAM_STREAM_TYPE` is `fast` (default), `balanced` or `simulated`. A session that begins with another
  sound format is refused. The language is asked for as `auto` and shown with interim and final words.
- **Check it with your key:** `python -m tools.sarvam_check` streams the synthetic speech in `var/test-speech`
  and judges six invented lines with the real service. Real calls are not used.
- **Recorded:** `https://api.sarvam.ai/speech-to-text/job/v1` (create, upload, start, poll, download), with word
  times and speaker labels. The direct endpoint takes 30 s at most and has no speakers. The file waits in
  Sarvam's storage for the job. The original and its SHA-256 stay here, unchanged.
- **Detection:** `https://api.sarvam.ai/v2/chat/completions`. The JSON schema is in the prompt, **not** in
  `response_format`: with a strict schema the model used no reasoning tokens and returned nothing for a threat
  with a pistol. Every reply is still validated with the same Pydantic schema, and every quote must occur in
  the line it cites. Prompt version `v2-s1`: Gemini's v2 text plus a note on blackmail, violence with a
  demand, coordination and shared jokes.
- **Categories are unchanged.** Blackmail is `coercion`. Suspicious coordination is `planned_violence`, `escape`
  or `prohibited_activity`.

## Prices used for planning

From Sarvam's price page, 29 December 2026, without GST. Check them before relying on them.

| Use | Price |
|---|---|
| Speech, live or batch | ₹0.49 a minute; ₹0.59 with speaker labels (used for recordings) |
| `sarvam-105b` | ₹10 per million tokens in, ₹25 out (introductory price, to the end of 2026) |

- A monitored live call has two sides, so it costs about ₹0.98 a minute.
- One detection request used about 2,000 tokens in and 3,100 out, most of it reasoning: about ₹0.10. A long live
  call makes many requests. `DETECTION_DAILY_REQUESTS` and the daily audio limits apply.
- Limits, pay as you go: 60 model requests, 150 speech requests and 20 batch requests a minute.

## Measured on 29 December 2026

**Synthetic speech and invented text only. These are not real-world accuracy figures.**

| Test | Result |
|---|---|
| Live, English / Hindi / Kannada (one clip each) | Similarity to the script 1.00 / 1.00 / 0.99; last line 0.3 to 1.2 s after the words |
| Live, English then Hindi in one call, sessions replaced every 8 s | 0.99, nothing lost or repeated |
| Recorded, English / Hindi / Kannada | 1.00 / 1.00 / 1.00 |
| 49 labelled conversations, last run | 49 as labelled, 0 of 17 harmless flagged |
| The same set while the prompt was being written | 46 and 45 of 49: a joke and a cake knife flagged, one reply that broke the schema, two threats filed as coercion, one mixed-language weapon missed |
| Acted Hindi threat, recording to alert | One high alert, open, awaiting an officer |

The prompt note was adjusted after looking at some of these cases, so 49 of 49 flatters it.

## Known limitations

- **`sarvam-105b` is not consistent.** One mixed Hindi and Kannada threat with a machete came back empty in 2 of
  10 repeats of the test. Gemini was not repeated on it in the same way. No model's silence proves a call harmless.
- It is slower than Gemini: usually 5 to 20 s for a request, up to 30 s seen.
- A few of the roughly 200 replies seen broke the schema. The worker asks again, within the attempt limit.
- Live lines longer than about 10 s are cut by Sarvam, sometimes in the middle of a sentence.
- Batch names one language for a whole file. Each word's language is worked out from its script, so Kannada in
  Latin letters counts as English.
- Speaker labels are guesses, and start again for each part of a long recording.
- Not tested: human speakers, telephone sound, noise, strong accents, long live calls.
- Sarvam's terms on storing and using the data were **not** reviewed. Use synthetic or acted data until they are.

## Tests

```powershell
.\.venv\Scripts\python -m pytest tests\test_sarvam.py tests\test_sarvam_live.py      # fake Sarvam, no cost
$env:VIGILVOICE_REAL_SARVAM = "1"; .\.venv\Scripts\python -m pytest tests\test_sarvam_real.py -s   # real, a few rupees
```

The real tests also need `var/test-speech/` recordings (en, hi, kn, and `threat_hi.wav` for the last one).

## Migration 0014

Rights only: the worker role may correct `provider` and `model_name` on `transcripts`, `provider` on
`detections`, and `provider`, `model_name` and `prompt_version` on `detection_jobs`. Without it, a fallback
would be stored under the wrong name, or fail. **Apply it before running this version.** Rows do not change.
