# Live transcription

*Specification: Section 5. Limits come from Google documentation dated 1 and 2 November 2026. Check them again before the demo.*

| Property | Value |
|---|---|
| Model | `gemini-3.5-transcribe-live`, from `ASR_LIVE_MODEL` |
| Connection | WebSocket, streaming |
| Longest session | 10 minutes |
| Speaker separation | None, so each side has its own session |
| Timestamps | Per utterance |
| Custom vocabulary | Up to 1,000 terms, best near 100. See [Custom vocabulary](../01_MODULE_1_RECORDED_AUDIO/TRANSCRIPTION.md#custom-vocabulary) |
| Kannada (`kn-IN`) | Listed |

## How it works

1. Each side of the call has one `LiveLeg` and one Gemini session.
2. Interim text goes to the dashboard as a grey caption and is never analysed.
3. Final text is saved as a segment and queued for detection.
4. At 9 minutes of audio, the worker closes the session and opens a new one. New frames wait about 2 seconds while the last words arrive, then catch up.
5. If a session fails, the worker reconnects with increasing delays, up to 15 seconds. The gap is marked, and the recording is transcribed again after the call.

## Code

> **Fix two defects before using this code.**
>
> - [G1](../PROJECT_STATUS.md#known-gaps-in-the-specification): if the connection drops while the stream is being ended, `run()` never returns. The worker then holds a finished call open.
> - [G2](../PROJECT_STATUS.md#known-gaps-in-the-specification): the frame being sent when a session fails is lost.
>
> Both were reproduced with a simulated connection. The changeover at 9 minutes does not lose frames by itself.

```python
BYTES_PER_MS = 32            # 16 kHz x 16 bit x mono
ROLLOVER_MS = 9 * 60_000     # leave before the 10 minute session limit


class LiveLeg:
    """Transcribes one side of a call, so the speaker is known from the wire."""

    def __init__(self, client: genai.Client, model: str, vocab: list[str],
                 on_interim: Callable[[str], None],
                 on_final: Callable[[str, int, int], None],
                 on_gap: Callable[[int, str], None], drain_s: float = 2.0) -> None:
        self.client, self.model, self.drain_s = client, model, drain_s
        self.on_interim, self.on_final, self.on_gap = on_interim, on_final, on_gap
        self.config = types.LiveConnectConfig(
            response_modalities=[types.Modality.TEXT],
            input_audio_transcription=types.AudioTranscriptionConfig(
                language_codes=[], custom_vocabulary=vocab))
        self.frames: asyncio.Queue[tuple[int, bytes] | None] = asyncio.Queue(600)
        self.clock_ms = 0        # audio received: counts samples, not wall time
        self.sent_ms = 0         # audio sent to Gemini
        self.last_final_ms = 0

    def push(self, pcm: bytes) -> None:
        """Add 100 ms of audio. Never blocks the call, even if Gemini is down."""
        start, self.clock_ms = self.clock_ms, self.clock_ms + len(pcm) // BYTES_PER_MS
        try:
            self.frames.put_nowait((start, pcm))
        except asyncio.QueueFull:                 # over 60 s behind
            self.on_gap(start, "buffer full")

    async def finish(self) -> None:
        await self.frames.put(None)

    async def run(self) -> None:
        delay, more = 0.5, True
        while more:
            before = self.sent_ms
            try:
                more = await self._one_session()
                delay = 0.5
            except Exception as e:                # reconnect; frames keep queueing
                self.on_gap(self.sent_ms, type(e).__name__)
                delay = 0.5 if self.sent_ms > before else min(delay * 2, 15)
                await asyncio.sleep(delay)

    async def _one_session(self) -> bool:
        async with self.client.aio.live.connect(model=self.model, config=self.config) as s:
            receiver = asyncio.create_task(self._receive(s))
            opened: int | None = None
            try:
                while (item := await self.frames.get()) is not None:
                    if receiver.done():
                        receiver.result()         # raises the connection error
                    start, pcm = item
                    opened = start if opened is None else opened
                    await s.send_realtime_input(audio=types.Blob(
                        data=pcm, mime_type="audio/pcm;rate=16000"))
                    self.sent_ms = start + len(pcm) // BYTES_PER_MS
                    if self.sent_ms - opened >= ROLLOVER_MS:
                        break
                await s.send_realtime_input(audio_stream_end=True)
                await asyncio.wait({receiver}, timeout=self.drain_s)   # last words
                return item is not None
            finally:
                receiver.cancel()

    async def _receive(self, s: AsyncSession) -> None:
        while True:                               # receive() ends after each turn
            async for m in s.receive():
                c = m.server_content
                if c and c.interim_input_transcription and c.interim_input_transcription.text:
                    self.on_interim(c.interim_input_transcription.text)
                if c and c.input_transcription and c.input_transcription.text:
                    self.on_final(c.input_transcription.text, self.last_final_ms, self.sent_ms)
                    self.last_final_ms = self.sent_ms
            await asyncio.sleep(0)
```

## Easy to get wrong

- **`session.receive()` stops after each turn.** It must run inside a loop, or captions stop after the first turn.
- **Times are approximate.** The live model gives no word times. A segment starts where the previous one ended, so it may include silence. The dashboard plays from 5 seconds before the flagged words.
- **Exact times come later,** when the recorded-file model runs on the saved audio. See [G11](../PROJECT_STATUS.md#known-gaps-in-the-specification) for what that does to existing segments and alerts.

## Health

**Proposed** rules for the `system.health` event:

| State | Condition |
|---|---|
| `ok` | Every live side has an open session and is less than 5 seconds behind |
| `degraded` | Any side is reconnecting or more than 5 seconds behind |
| `down` | No session can be opened |
