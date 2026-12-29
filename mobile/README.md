# VIGILVOICE mobile

Two separate React Native (Expo, TypeScript) apps from one codebase:

- **VIGILVOICE Calls**: lets a prisoner call an approved contact from a fixed device of the department.
- **VIGILVOICE Officer**: shows alerts and incidents to monitors and supervisors.

**Use invented people and acted speech only.** The backend has no device sign-in yet, so the calling
app is tested against a [stand-in](stand-in/device_api.py) that works only on the same machine. State and
test results: [Module 07 report](../VIGILVOICE_DOCS/07_MOBILE_APPLICATION/MODULE_07_FINAL_REPORT.md).

## Try it in a browser

Needs Node.js 22 or newer, the [backend set up](../TEAM_SETUP.md) and its Docker services running.

```sh
cd mobile
npm ci
npm run build:calling
npm run build:officer
../backend/.venv/bin/python stand-in/test_system.py
```

It prints the addresses, device code, prisoner number and PIN. It uses a temporary database and leaves
yours alone. Ctrl+C stops it and deletes that database.

1. Open **Officer app** and sign in as `TEST-MON`.
2. Open **Calling app**, enter the device code, then the number and PIN.
3. Choose Mother, listen to the notice and press Call. Allow the microphone.
4. Open **Other side**, read the notice and join. Use headphones, or the two pages will echo.
5. **Speak only when both pages say that you can.** The apps keep the microphone off until then.
6. Press "I need help now". The officer app shows it at once.

On one computer, keep the calling page visible: hiding it switches its microphone off, and a recorded
call then ends after about 15 seconds.

Without any backend: `npm run build:demo`, then serve `dist/demo-web`. Every screen says that it is a
demonstration, and no call is made.

## Android

**Not yet run on Android.** The code is bundled for Android, but no installable app was built here,
because this machine has no Android SDK. LiveKit needs native code, so **Expo Go cannot run this app**.

With Android Studio, an SDK and JDK 17:

```sh
EXPO_PUBLIC_APP=calling EXPO_PUBLIC_API_URL=http://10.0.2.2:8100 npx expo run:android
```

| Device | `EXPO_PUBLIC_API_URL` | Start the test system with |
|---|---|---|
| Emulator | `http://10.0.2.2:8100` | `--room-url ws://10.0.2.2:7880` |
| Phone by USB, after `adb reverse tcp:8100 tcp:8100` and `tcp:7880` | `http://localhost:8100` | Nothing more |

**Sound may not connect on either.** LiveKit in `deploy/compose.yaml` tells clients to send sound to
`127.0.0.1`, which on a phone or emulator is the device itself. Sound needs a LiveKit server with an
address that the device can reach, and `wss://`. That is a change for the owner of `deploy/`. Do not
open the development ports to a network to get around it.

For the officer app use `EXPO_PUBLIC_APP=officer` and the backend's own address.

## Settings

See [.env.example](.env.example). All of them are built into the app, so none may be a secret. A
production build refuses demo data and any address without `https://`.

## Checks

```sh
npm run typecheck && npm run lint && npm test
npm run bundle:android
```

## Where things are

| Folder | Content |
|---|---|
| `src/api` | The device API: the real client and, separately, the demo data |
| `src/calling/call.ts` | The rules of a call, without screens |
| `src/media` | LiveKit, the microphone and what differs on Android |
| `src/officer` | The officer app. It is not part of the calling app's build |
| `stand-in` | Development only: the missing device API, the other side of the call, the test system |
