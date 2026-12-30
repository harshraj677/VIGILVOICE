# How the voice sounds

Module 3 listens to the sound of each line and names the emotion it hears: **anger, fear, distress, sadness, disgust,
happiness, surprise, or calm or neutral**. An officer sees it on the call page, at each finding, at its alert and in the transcript.

**It is a guess, never proof, and it changes nothing.** The severity of a finding, its alert and the overall risk come from
the words alone. A planned threat is often said calmly, and an angry voice is not a threat by itself. What it is good for:

- **At a finding:** does the voice fit the words? "Fits" supports the finding. "Calm" does not weaken it.
- **Where the words raised nothing:** a strained voice there is a place to listen.

## Switch it on

```
python3 -m venv /tmp/emotion && /tmp/emotion/bin/pip install torch torchaudio funasr onnx onnxruntime onnxscript
/tmp/emotion/bin/python tools/make_emotion_model.py      # from backend/, once for each computer, about 2 GB
```

Set `EMOTION_ENABLED=true` and run `python -m vigilvoice.worker emotion` beside the other workers.
`deploy/integration/full.py` does both by itself when the model is there. The model is 0.6 GB, in `var/`, not in Git.

**No audio leaves the computer** and no Gemini quota is used. On an Apple M2 with 4 threads it hears about 9 seconds of
speech in one second. It starts when the transcript is finished, so a live call is heard after it has ended, each side by itself.

## How it decides

1. The line is cut from the recording. Under 0.8 seconds, or too quiet: not judged.
2. **emotion2vec+ large** listens. As published it is good at English and poor at Kannada and Hindi, so all lines that are not
   English go through a small calibration (`vigilvoice/emotion_calibration.npz`) fitted to Kannada and Hindi speech.
3. One emotion is named only when the model is sure. A voice that is clearly strained, without one kind that leads, is **distress**.
   Calm is named only when the published and the calibrated scores agree. Anything else is "could not be told".

"Calm or neutral" is one answer: the model cannot tell them apart. The limits are in `vigilvoice/emotion.py`.

## How often it is right (30 December 2026)

Each speaker was measured by a calibration that never heard that speaker. "Phone": 300-3400 Hz, 8 kHz, mu-law.

| Speech | Clips | An answer is given | The answer is right | "Strained" is right | Strained voices found |
|---|---|---|---|---|---|
| English, acted, clean | 480 | 97% | 94% | 97% | 96% |
| English, acted, phone | 480 | 92% | 90% | 96% | 89% |
| Urdu, real talk shows, clean | 400 | 47% | 88% | 88% | 70% |
| Urdu, real talk shows, phone | 400 | 36% | 90% | 90% | 44% |
| Hindi, acted, clean | 1008 | 49% | 71% | 77% | 59% |
| Hindi, acted, phone | 1008 | 38% | 70% | 80% | 44% |
| Kannada, acted, clean | 468 | 54% | 64% | 88% | 41% |
| Kannada, acted, phone | 468 | 42% | 64% | 89% | 31% |

"Strained" is anger, fear, distress, sadness or disgust. "Right" for distress means that the voice was strained.

Read it with care:

- **In Kannada, strained or not is far more reliable than which emotion.** One named emotion is right in 57% (clean) and 55%
  (phone) of the Kannada clips, and 67% and 62% in Hindi. Guessing among six or seven gives 14 to 17%.
- **Many strained voices are missed**: over half on a phone line outside English. Silence here is not an all-clear.
- **A strained voice is called calm** in 18% (clean) and 9% (phone) of the Kannada clips, and 3% or less elsewhere.
- Kannada, Hindi and English are actors, who show more than people do. **It was not measured on prison calls.** That needs
  recordings the department may use, labelled by people who speak the language.
- The limits were chosen while looking at these same results, so expect a little less on new speech. The English clips are a
  well-known set, and the published model may have been trained on them.
- Age, illness, accent, crying children and a bad line all change a voice. Two people who talk at once are heard as one in an upload.

Measure again: `tools/fit_emotion_calibration.py`.

## Sources and licences

| What | Used for | Licence |
|---|---|---|
| emotion2vec+ large, Ziyang Ma and others | The model | FunASR Model License: keep the name and the source |
| Kannada emotional speech, Zenodo 6345107 | Calibration and measuring | CC BY 4.0 |
| Hindi emotional speech, Kaggle `vishlb` | Calibration and measuring | ODbL; its contents belong to their authors. **Check this before any use beyond the hackathon** |
| URDU-Dataset | Measuring only | For research |
| RAVDESS | Measuring only | CC BY-NC-SA 4.0 |

No clip of these is in the repository.

## Storage, access and privacy

Migration `0019` adds one table, `voice_emotions`: a row for each transcript, with an answer and its numbers for each line. **It
needs a second reviewer.** It has no words and no sound. An officer reads the rows of their own prison; the API cannot write.
A private call can have no row: the database refuses it. A finished row cannot be changed. It goes when its transcript goes;
deleting only the audio leaves it. Going back to `0018` drops the table, and what was heard can be made again from the recordings.

Judging emotion from a voice is sensitive, and some laws restrict it. The department must decide whether it may be used, and tell
officers its limits. It must never be the reason for a punishment or a decision about a person.

## When something is wrong

The page says so and the findings stay. In `voice_emotions.error_code`: `original_missing` or `original_hash_mismatch` (the
recording), `unreadable_audio`, `no_tool` (ffmpeg) and `no_recording_key` (both wait and lose no attempt), `error_…` (tried
three times). The admin page shows "Voice emotion worker".
