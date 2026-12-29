# Audio processing

*Specification: Sections 3, 5 and 10.*

All work uses a copy. The original stays as it was uploaded, with its SHA-256 recorded.

## Convert

```sh
ffmpeg -i in -ar 16000 -ac 1 out.wav
```

- If the file has two channels with one side on each, split them instead of mixing them. Each side can then be transcribed separately, as in a live call.
- Two channels do not always mean two sides. Ordinary stereo has the same speech on both, so check before splitting.
- Run ffmpeg with `asyncio.create_subprocess_exec` so it does not block the worker.
- Run it in an isolated container, because uploaded files are not trusted.

## Split long files

1. Cut files longer than 25 minutes at a silence, with 5 seconds of overlap. The model's limit is 30 minutes when speakers or word times are requested.
2. Transcribe each part.
3. Add the part's start offset to its timestamps.
4. Remove words repeated in the overlap.

Speaker labels are not guaranteed to match between parts. "Speaker 1" in part one may be "Speaker 2" in part two. **Proposed:** match labels using the overlap, and ask the officer when it is unclear.

## Storage

Each recording has its own encryption key. Deleting the key destroys the recording. See [Security](../08_SECURITY_PRIVACY/SECURITY.md).

New recordings stop when the disk is 95% full, with a warning from 80%.
