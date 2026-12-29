# Live transcription with Gemini (Module 2, Stage 8)

*29 December 2026. Research first, then the design built from it.*

## 1. What Google documents

Read on 29 December 2026 from Google's own pages, and from the code of the
`google-genai` SDK 3.12.0. Nothing below has been confirmed by a real call.

| Question | Documented answer | Source |
|---|---|---|
| Model for streaming | `gemini-transcribe-live-1`, stable, released 10 December 2026, no shutdown date. It replaces `gemini-3.5-transcribe-live` | [model page](https://aistudio.google.com/docs/models/gemini-transcribe-live-1), [deprecations](https://aistudio.google.com/docs/deprecations) |
| Model for files | `gemini-transcribe-1`, stable, same date. Has no Live API | [model page](https://aistudio.google.com/docs/models/gemini-transcribe-1) |
| Audio for streaming | Raw 16-bit PCM, little-endian, mono, 16 kHz or 8 kHz, MIME `audio/pcm;rate=16000`. Chunks of 100 ms recommended | [live guide](https://aistudio.google.com/docs/live-api/live-transcribe) |
| Real-time streaming | Yes. Interim text in `server_content.interim_input_transcription`, final text in `server_content.input_transcription`, when the speaker pauses or the turn ends | live guide |
| Chunked requests | Not a documented use of either model. The file model takes whole files, up to 8 hours | file model page |
| Hindi, English, Kannada | Listed: `hi-IN`, `en-IN` (also `en-US`, `en-GB`), `kn-IN`. Automatic detection and code-switching across 88 languages. `language_codes` gives hints; empty means automatic | both model pages, SDK |
| Timestamps | **Live: none documented.** The guide says transcripts come "without timestamp offsets", and word timestamps or speaker separation return `400 INVALID_ARGUMENT`. The file model gives word times | live guide, model pages |
| Modes | `VERBATIM` (default) or `SMART`. In `SMART` the final text is the whole session so far, cleaned and rewritten | live guide, SDK |
| Session limits | Up to 10 minutes per session: "reconnect to start a new session". 32,768 input tokens. Audio is about 25 tokens a second | live model page |
| Rate limits | Live model, tokens a minute: free 50,000, tier 1 200,000, tier 2 1,000,000, tier 3 2,000,000. Requests a minute and a day "not set". No limit on sessions at once is stated. Limits apply to the project, not the key | [rate limits](https://aistudio.google.com/docs/rate-limits) |
| Price | Paid tier about $0.0064 a minute of audio, by Google's estimate. Free tier free | live model page |
| **Data use** | **Free tier: "used to improve our products". Paid tier: not.** No region is stated | both model pages |
| Errors | `429 RESOURCE_EXHAUSTED` for spend-based limits, with "wait and retry". Nothing on an invalid key | rate limits page |
| SDK | `pip install google-genai`; `client.aio.live.connect(model, config)`, `send_realtime_input(audio=Blob)`, `send_realtime_input(audio_stream_end=True)`, `session.receive()` | live guide |

Found in the SDK, not on the pages: `setup_complete.session_id`, the
`start_offset` and `end_offset` fields on a transcription, a `go_away` message
with `time_left`, and session resumption. **Whether this model uses any of them
is unknown until a real call.** Errors on the connection arrive as the close
code and reason, which the SDK raises as `APIError`. Two SDK details that
matter: `session.receive()` **ends after each turn**, so the reader has to call
it again in a loop, or every turn would look like a dropped connection; and
audio goes as URL-safe base64 in JSON.

### Consequences for VIGILVOICE

1. **Streaming exists, so the code streams.** The worker reads each side in
   250 ms chunks and sends them to Google in 100 ms pieces, over one connection
   per side, not as separate requests. Whether text really comes back within a
   second or two has not been measured, because no real call has been made.
2. **Times are estimated by us** unless the model turns out to send offsets. A
   final line has no time, so its span is worked out from the audio we sent: from
   the first sound after the previous line to the last sound before this one
   arrived. This can include a pause or the start of the next sentence. Each
   line records whether its time came from Google or from us.
3. **A session is replaced before 10 minutes**, so a 30 minute call uses at least
   three per side.
4. **Free-tier keys are allowed for synthetic or acted audio only.** The project
   rule already forbids real calls in the cloud.
5. `VERBATIM` is used: a transcript for evidence must not be rewritten.

## 1a. Real calls to Google (29 December 2026)

Run with `tests/test_gemini_real.py` against `gemini-transcribe-live-1`, with
**synthetic speech only**: English from a Windows voice, Hindi and Kannada from
`gemini-3.8-flash-tts` (`tools/make_speech_gemini.py`). Each clip was streamed at
the speed it was spoken, in 20 ms frames, through the same `SidePipeline` and
`GeminiLiveTranscriber` the worker uses. One run of each; these are not
statistics, and synthetic speech is far easier than a phone line.

| Test | Result |
|---|---|
| English, 11.3 s | Similarity 0.985 with the script. Only change: "ten" written as "10". 2 final lines, 31 interim updates. Language reported `en` |
| Hindi, 9.7 s | Similarity 0.967. Numbers as digits ("10:00"), and chandrabindu (ँ) written as anusvara (ं). 1 line, 24 interim. Language `hi` |
| Kannada, 9.5 s | Similarity 0.976. Only change: "ಹತ್ತು" as "10". 1 line, 22 interim. Language `kn` |
| Two sides at once (English and Hindi) | Each side got only its own words, in its own session |
| Session rollover (22.7 s, sessions limited to 11 s) | 2 sessions, 11.44 s and 11.22 s of audio: together exactly the audio, so nothing sent twice and nothing lost. 4 lines in order |
| Invalid key | Google closed the connection with code 1007 and a message naming the API key. Classified `auth:1007`: that side stopped, no retry |
| Timeout, rate limit, recovery after failure | **Not tested against Google**: they cannot be caused on demand. Tested with the fake server only |

**Latency measured**, from the moment the last audio of a line was handed to the
pipeline to the moment its final line arrived: 0.26 to 1.13 seconds across 9
lines (English 0.26, 0.98; Hindi 0.42, 0.57; Kannada 0.49; rollover 0.27, 1.03,
1.03, 1.13). First interim text arrived 1.05 to 1.81 seconds after the audio
began. This was one machine on one home connection.

What Google actually sent:

- **No session ID** (`setupComplete` had none), so `provider_session_id` stays empty.
- **No time offsets**, as documented. Every line is `timing = estimated`.
- **Token counts look low**: 94 input tokens reported for 11.3 s of audio, where
  Google's rate is about 25 a second. The worker probably keeps only the last
  turn's count. Spending is limited by audio time, which is counted by us, not by tokens.
- Final lines come at pauses: a 9.5 s sentence came as one line, so a long
  sentence holds its final text until the speaker stops. Interim text fills the wait.

## 2. Design

```text
LiveKit track (one per side) -> SidePipeline -> GeminiLiveStream -> Gemini Live API
                                     |                |
                                     | gaps           | one row per session: transcription_streams
                                     v                v
                        live_events, transcript_segments (PostgreSQL)
```

### Gates, checked where the audio leaves

The worker already joins only a monitored call whose notice was given on both
sides. Before a session is opened, PostgreSQL itself checks again, in the same
transaction that records the session: the call is monitored, the live session is
`active`, both notices are recorded, the worker is in the room and the call has
not failed. A trigger on `transcription_streams` refuses the row otherwise. The
check is repeated each time more audio budget is reserved, about once a minute.

### No duplicate audio, no silent loss

- Each piece of audio is sent once to a session, in order; a session refuses
  anything earlier than what it already has.
- Audio sent since the last final line is kept, up to 15 seconds. If the session
  fails, it is sent again to the next session. Lines are stored only when Google
  returns them, so a line is never stored twice.
- Anything older that could not be sent again becomes a `transcript.gap`.
- A session that accepts audio with sound in it but returns nothing for 20
  seconds is treated as failed, not as silence.
- Each final line is stored with its session and its number within it, under a
  unique key, so repeating a write cannot add it twice.

"Sound" means louder than about -50 dBFS. **This is a heuristic**, used only to
decide what to send again and when a silent provider is suspicious. It never
decides that speech was absent: a failure is always a gap.

### Failures and cost

| Failure | What happens |
|---|---|
| Invalid key, refused permission, bad request | That side stops. A gap to the end of the call. No new session is tried by this worker for 10 minutes |
| Rate limit | No new session by this worker for 30 seconds. Audio meanwhile becomes a `rate_limited` gap. Then it tries again |
| Timeout, dropped connection, stalled session | Up to 3 attempts for that audio, then a gap. After 3 lost chunks in a row the side waits 15 seconds, then 30, 60 and so on up to 5 minutes, before trying again. A success resets the wait |
| Too many sessions for one side | After 50, that side stops for the rest of the call |

Until one session has opened, a worker opens them one at a time, so a bad key
or a limit is found with one request and not with one per side of every call.
| Daily budget spent | No session opens. A `budget_exhausted` gap |

Audio sent is counted per session in the database, against a daily limit for
live calls, reserved a minute ahead before it is sent. Sending again after a
failure counts. A transcription failure does not end the call: audio is still
being captured, and the gaps say where the words are missing.

### Known weaknesses

- An estimated span can be too wide: if Google never answers some audio and a
  later line comes back, the line's span can cover the unanswered audio. A gap is
  recorded only for audio that was lost or never answered by the end.
- Session resumption is not used. A new session starts with the unanswered audio
  sent again, which is billed again.
- A line Google returns after the session is closed, when the call ends, is lost.
  The worker waits up to 5 seconds for it.

### What is stored

- `transcription_streams`: one row per provider session. The provider's session
  ID when it gives one, the model, status, the call time it began at, audio sent,
  audio reserved, final lines, token counts and the error code.
- `transcript_segments` gains `timing` (`provider` or `estimated`), the session
  and the line number in it.
- Interim text stays in `live_partials`, separate from final lines, as before.

Without `GEMINI_API_KEY` and `GEMINI_LIVE_ENABLED=true` the worker uses no
provider and marks gaps, as before. The fake transcribers are in the tests only.
