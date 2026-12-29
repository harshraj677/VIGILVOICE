# Module 07 final report

*29 December 2026. All code is in `mobile/`, on the branch `feature/module-05-dashboard`, in review: nothing is merged.*

## 1. Status: development complete, integration pending

Both apps are built, and work in a browser against the real backend, LiveKit and Gemini. **The module is
not fully complete**, for three reasons:

1. The backend has no device sign-in. The calling app was tested through a development stand-in.
2. **Neither app has run on Android**, in an emulator or on a phone. The build machine has no Android SDK.
3. T4 and T10 must pass on a device, and that was not possible.

**Decided on 29 December:** the Android build and device tests wait for the teammate's backend updates. No
Android tools are to be installed before that. Until then, demonstrations use the two apps in a browser,
with synthetic data: see [the steps](../../mobile/README.md).

All tests used invented people and synthetic speech. They say nothing about accuracy on real calls,
legal compliance or readiness for use.

## 2. Screens

| App | Screen | State |
|---|---|---|
| Calls | Register device, start (number and PIN), contacts, notice, call, call ended | Tested in a browser |
| Officer | Sign in, alerts with filters, one alert, incidents | Tested in a browser |

The calling app is in Kannada, Hindi and English, and reads the notice aloud. **The wording is a
proposal.** The department must approve it, and native speakers must review the Hindi and Kannada.

## 3. Technology

React Native 0.88, Expo 58, TypeScript and LiveKit, as the module's documents ask. The two apps are
separate builds with separate names, so the calling app contains no officer screens or sign-in.

## 4. Files

Everything is new, in `mobile/`. Its [README](../../mobile/README.md) lists the folders. In this folder,
this report is new, and the handoff and the task list were updated. **No file of Modules 01 to 06, no
migration and no database was changed.** The `feature/mobile-app` branch holds documents only, so there
was no app to continue from.

## 5. What is real and what is not

| Function | Against the real backend |
|---|---|
| Creating a call, monitoring decision, room token, sound both ways, ending | Yes, through the stand-in |
| Recorded notice, monitoring confirmed, transcript, AI alert | Yes, through the stand-in |
| Help request to an officer's screen | Yes, through the stand-in |
| Approved contacts | Yes, read from the backend by the stand-in |
| Officer sign-in, alerts, acknowledgement, incidents, live updates | Yes, directly. Password sign-in only on the merged copy |
| **Device registration, prisoner number and PIN** | **No. Only the stand-in checks them** |
| Demo build | No. Invented data, labelled on every screen |

The stand-in passes requests to the backend as a development officer. The audit log therefore names
that officer, not the prisoner. It listens on one machine only, and the backend refuses it outside
development.

Not built, because the backend offers nothing for it: call history for prisoners, weekly limits, and
the contact's name (the contract has the relation only).

## 6. Test results

| Check | Result |
|---|---|
| Unit and screen tests | 50 passed, 0 failed |
| Types and lint | No problems |
| Web builds and Android JavaScript bundle | Built |
| Android project files | Generated. Permissions checked: microphone, no camera, Bluetooth or storage |
| Installable Android app, emulator, phone | **Not done** |

In a browser at phone size, with a throwaway database:

| Flow | Result |
|---|---|
| Full call: register, sign in, notice, call, mute, help, end, blank start | Passed on this branch and on the merged copy |
| Microphone before the person agrees | Never opened |
| Transcription and AI alert from the call | Both sides transcribed, alert raised |
| Private call to an advocate | Connected. Not monitored, no transcript |
| Microphone refused | Explained. No acknowledgement sent, no room joined |
| App leaves the screen | Microphone released, and it stays off on return |
| Recorded call muted for about 15 seconds | Ended by the backend, as Module 02 is designed |
| Network lost for a moment, then for good | The call went on, then ended |
| Capture worker stopped | Call ended. A new one is refused |
| API stopped | "Monitoring is not confirmed". The end is shown as not confirmed |
| Unknown device, wrong PIN, lockout, another session's call, another person's contact | All refused |
| Small phone and tablet | Usable, no sideways scrolling |

The network test cut only the page's requests. It took up to 20 seconds to notice the loss, before the 20
seconds of trying again. Repeat it on a device with the network really off.

## 7. Findings for the owner of Module 02

*Full list, with evidence and device sign-in: [Open issues](../02_MODULE_2_LIVE_MONITORING/OPEN_ISSUES.md). The
first two below are already fixed on `feature/live-audio` (`2ff507e`), which is not merged. The third is not.*

| Finding | Effect | In the app | Proposed fix |
|---|---|---|---|
| **After the app crashes, the server keeps the call open** while the other person stays | The other person is still recorded, and the prisoner cannot call again. Seen for 45 seconds, until the test stopped it | Cannot be solved in the app. The stand-in ends the old call at the next sign-in | End a call when one side has been gone for 30 seconds |
| Any sound in the second before capture is confirmed stops transcription for the call. An ordinary room is loud enough | Seen in the first full test | **Avoided**: the microphone stays off until the server confirms | Patch 3 in [the proposal](../../backend/proposals/integration/README.md) |
| A quiet call can stop transcription for every call for 10 minutes | Known from Module 06 | Cannot be solved in the app | Patch 5, same place |

## 8. Security

- No key or server secret is in either app. The builds were searched.
- The room token stays in memory, lasts 2 minutes, and allows one room and one microphone.
- After a call or 2 minutes without use, nothing about the person remains. Only the device's own key is
  kept: in the Android Keystore, or in a browser until the tab closes. The Keystore part is untested.
- There is no dial pad, and the backend checks every contact again.
- The app shows monitoring only as the server reports it, and says so when it does not know.
- The officer app shows no words of a call. Banners name only the kind of alert.
- `npm audit` lists findings in packages that Expo and the icon library bring. None is reachable from data
  that the apps receive, as far as we can tell. Check again before a release.

## 9. Known limits

- Lock-task mode is not built. It needs a device enrolled by the department, and without it a person can
  leave the app.
- Android audio routing, the loudspeaker button and the read-aloud voices are untested. Many devices have
  no Kannada voice; then the text is shown only.
- Notifications while the officer app is closed are not built. They need a push service.
- Officer live updates on Android are untested. The backend compares the address they come from with
  `DASHBOARD_ORIGIN`. If it refuses, the app checks every 15 seconds.

## 10. Install and start

See the [README](../../mobile/README.md). In short, from `mobile/`:

```sh
npm ci
npm run build:calling && npm run build:officer
../backend/.venv/bin/python stand-in/test_system.py
```

## 11. To finish the integration

- [ ] Build the device API in the [handoff](BACKEND_HANDOFF.md), then set `EXPO_PUBLIC_API_URL` to the backend
- [ ] Merge password sign-in, so that the officer app needs no development sign-in
- [ ] **Waiting for the backend updates:** build and install on Android, with a LiveKit address that the device can reach
- [ ] Repeat section 6 on the device, with T4 and T10
- [ ] Approve the wording in three languages
- [ ] Delete `mobile/stand-in/`
