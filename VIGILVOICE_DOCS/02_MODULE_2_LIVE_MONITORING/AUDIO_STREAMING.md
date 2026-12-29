# Audio streaming

*Specification: Section 5.*

The audio worker turns each LiveKit track into small frames and hands them to a transcriber.

| Property | Value |
|---|---|
| Format | 16-bit PCM, 16 kHz, mono |
| Frame | 100 ms, which is 3,200 bytes |
| Buffer | 600 frames, or 60 seconds, per side |

```python
async def pump(track: rtc.Track, leg: LiveLeg) -> None:
    """Feed one LiveKit track into its leg as 16 kHz mono frames of 100 ms."""
    stream = rtc.AudioStream(track, sample_rate=16_000, num_channels=1, frame_size_ms=100)
    try:
        async for event in stream:
            leg.push(bytes(event.frame.data))
    finally:
        await stream.aclose()
        await leg.finish()
```

`LiveLeg` is described in [Live transcription](LIVE_TRANSCRIPTION.md).

## The audio clock

Times come from counting samples, not from the wall clock. `clock_ms` is how much audio has arrived, and `sent_ms` is how much has gone to Gemini. Timestamps therefore match the recording even when the network is slow.

This only works if missing audio is accounted for. If LiveKit delivers nothing for two seconds, the count falls two seconds behind the call. **Proposed:** compare the count with the frame timestamps, and fill missing time with silence in both the recording and the transcriber.

## When Gemini falls behind

- `push()` never waits, so transcription cannot delay the call.
- Frames queue for up to 60 seconds. After that, new frames are dropped from transcription and reported with `on_gap`.
- The recording keeps everything. The missing part is transcribed after the call.

## Recording

- Record from the tracks, never from the transcriber's queue, which can drop frames.
- Keep each side on its own channel, so the recorded-file model also knows who is speaking.
- Store SHA-256 when the call ends.
- Stop new recordings at 95% disk use, with an alert.
