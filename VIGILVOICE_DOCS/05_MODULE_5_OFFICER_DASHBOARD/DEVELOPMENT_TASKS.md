# Dashboard tasks

**Done when T9 passes with data.** Screens are built in the stage that needs them.

A tick means built and tested. The [final report](MODULE_05_FINAL_REPORT.md) has the details.

## Stage 1

- [ ] M5-01 Next.js project with static export, served by Nginx with `/v1` on the same domain (partly: built; Nginx not tested)
- [ ] M5-02 Types generated from `/openapi.json`, with the build failing on a mismatch (partly: types are written by hand, because the routes declare no response models)
- [ ] M5-03 Login with one-time code and lockout message (partly: password sign-in and lockout message work once recorded audio is merged; no one-time code)
- [x] M5-04 Layout, menu by role, Kannada font

## Stage 2

- [ ] M5-05 Upload, transcript and player screens, tracked as M1-10 to M1-13 (partly: built; transcripts and playback of recordings need the recorded-audio branch)

## Stage 4

- [x] M5-06 `useEvents` hook and "Reconnecting" indicator
- [x] M5-07 Alert queue with filters, keyboard control and new-alert handling
- [ ] M5-08 Banners and sounds, with an on or off indicator (partly: banners tested; the sound itself was not checked by ear)
- [ ] M5-09 Incident screen, with outcomes disabled until playback (partly: outcomes are disabled until the evidence is opened; the backend does not require playback)

## Stage 5

- [x] M5-10 Live monitoring with captions, gaps and flagged lines

## Stage 6

- [x] M5-11 Home screen with totals, categories and health
- [ ] M5-12 Reports with background export (partly: reports and exports built; exports are made at once, not in the background)
- [ ] M5-13 Administration, refusing to remove the last administrator (partly: lists built; closing accounts needs a database change, and other changes have no backend)
- [ ] M5-14 Empty, loading and error states on every screen (partly: built; not every state on every screen was tested)

## Tests

- [ ] M5-15 T9: every screen in every role (partly: every role tested in the combined copy, see the report)
- [ ] M5-16 Complete a review using only the keyboard
- [ ] M5-17 Compare with the five reference screenshots
- [ ] M5-18 Kannada text checked by a native speaker
