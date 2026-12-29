# Recorded audio requirements

*Specification: Sections 2, 5 and 11.*

| Requirement | Test |
|---|---|
| Upload a recording and get a transcript. The original's hash does not change | T1 |
| Suspicious passages are marked with a time accurate to within 5 seconds | T2, with Module 3 |
| Search finds Kannada and English words and returns the right call and position | T3 |

## Rules

- Accept WAV, MP3, M4A and OGG, up to 500 MB.
- Check the real file type, not the extension.
- Refuse an upload without an authority reference and the "not a legal call" declaration.
- Never alter the original file.
- Show partly transcribed files as partial, never as complete.
- Label every transcript "Machine transcript".
