# Test telephone exchange (Asterisk)

Option 2, Phases 1 and 2. A small exchange on your own computer, so that an Android phone with a SIP app can
make and receive **test calls**. Asterisk 22.9 (long-term support) runs in Docker, separate from
`deploy/compose.yaml`.

**Only `700` is connected to VIGILVOICE** ([below](#phones-in-a-vigilvoice-live-call-phase-2)). Calls to the
other numbers are not recorded, transcribed, analysed or shown on the dashboard, and they do not pass the call
gate. There is no trunk, so no outside number can be called.

| Number | What it is |
|---|---|
| `1001` | The Android phone |
| `1002` | A second phone or a SIP app on a computer |
| `600` | Echo: you hear yourself. Enough to test with one phone |
| `700` | Joins the VIGILVOICE live call that the bridge was started for: `1001` as the inmate, `1002` as the outside party |

**Phase 1 status, 29 December 2026**

| Completed | Pending |
|---|---|
| Asterisk in Docker, two test extensions and an echo number | Calls between `1001` and `1002` on two real devices, both ways |
| Registration and calls between software SIP phones on one computer, with sound both ways (UDP and TCP) | Two people hearing each other in one call |
| Registration and call events | |
| One Android phone: registration, a call to `600`, a call from the exchange, echo heard | |

**Android test, 29 December 2026**, one phone on a private hotspot. The person testing confirmed each result;
the exchange's log shows the same registration and calls:

| Test | Result |
|---|---|
| Registration as `1001` | Passed: the phone was reachable |
| Outgoing call to `600` | Passed: answered, and the tester heard the echo. G.711; 6,794 sound packets each way when checked, none lost |
| Incoming call started by the exchange | Passed: rang, was answered after 5 seconds, and the tester heard the echo |
| Calls between `1001` and `1002` on two devices | **Not performed** |

## 1. Start it

From the repository's main folder, in PowerShell, with Docker Desktop running:

```powershell
Copy-Item deploy\asterisk\.env.example deploy\asterisk\.env
python -c "import secrets; print(secrets.token_hex(12))"      # run three times, once for each password
notepad deploy\asterisk\.env
docker compose --env-file deploy/asterisk/.env -f deploy/asterisk/compose.yaml up -d --build --wait
```

It ends with `Healthy`. Run the last command again after any change to `.env` or `config/`.

With `PBX_ADDRESS=127.0.0.1` only this computer can reach the exchange. For a phone, go to step 2.

## 2. Let the phone reach it

1. Put the phone and the computer on the **same private network**: turn on the phone's hotspot, with a
   password, and connect the computer to it. A home router also works.
   Do not use campus, office or public Wi-Fi: SIP and sound are **not encrypted** here, others could reach
   the exchange, and such networks often stop devices from reaching each other.
2. Find the computer's address:

   ```powershell
   (Get-NetIPAddress -InterfaceAlias Wi-Fi -AddressFamily IPv4).IPAddress
   ```

3. Put it in `deploy/asterisk/.env` as `PBX_ADDRESS` and run the `docker compose ... up` command again.
4. Leave the network's type in Windows as **Public**, the usual choice for a new network. Docker Desktop's
   firewall rule may cover only that type; this shows which:

   ```powershell
   Get-NetConnectionProfile | Select-Object Name, NetworkCategory
   Get-NetFirewallRule -DisplayName "Docker Desktop Backend" | Select-Object Profile, Action
   ```

The address changes when you change network. If it is out of date, the container does not start.

## 3. Set up the Android phone

Install Linphone from the Play Store. Do not create a Linphone account: on the first screen choose the
third-party SIP account option, and accept the notice if there is one. Other SIP apps work in the same way.
The names of the fields differ a little between versions:

| Field | Value |
|---|---|
| Username (and authentication ID, if asked) | `1001` |
| Password | `SIP_PASSWORD_1001` from `.env` |
| Domain or server | the `PBX_ADDRESS` value |
| Transport | UDP, or TCP if UDP does not register |
| Media encryption, STUN, ICE, outbound proxy | off or empty |

Allow the microphone and notifications. A second phone or a SIP app on a computer uses `1002` and
`SIP_PASSWORD_1002` in the same way, on the same network.

## 4. Test

Watch events in one window. Leave it open:

```powershell
python deploy\asterisk\events.py
```

| Test | Do this | Expect |
|---|---|---|
| Registration | Sign in on the phone | `ContactStatus AOR=1001 ContactStatus=Reachable`; the app says it is registered |
| Make a call | Dial `600` on the phone and speak | You hear yourself; `Newchannel ... Exten=600` |
| Receive a call | Run the command below and answer | The phone rings, then you hear yourself |
| Phone to phone, both ways | With `1002` signed in on a second device, dial `1002` from `1001`, then `1001` from `1002` | `DialEnd ... DialStatus=ANSWER`, `BridgeNumChannels=2`, both sides hear each other |
| End | Hang up | `Hangup ... Normal Clearing` |

```powershell
docker exec vigilvoice-pbx-asterisk-1 asterisk -rx "channel originate PJSIP/1001 extension 600@internal"
docker exec vigilvoice-pbx-asterisk-1 asterisk -rx "pjsip show contacts"      # who is registered
```

Call only people on your team who have agreed to the test.

The automated test, from `backend/`, starts its own exchange with two small SIP phones and removes it
afterwards. It needs the image from step 1:

```powershell
.\.venv\Scripts\python -m pytest tests/test_sip_pbx.py
```

## Phones in a VIGILVOICE live call (Phase 2)

```text
phone -- RTP --> Asterisk -- AudioSocket --> vigilvoice.sip_bridge -- LiveKit room --> live worker (unchanged)
```

A phone that dials `700` takes its side in one live call, as a browser does on the page `/call`. The call gate,
the notice, the recording and the ending of a call are the ones that already exist
([design and limits](../../backend/docs/LIVE_MONITORING.md#phones-on-the-test-exchange)).

```text
SIP phone -> Asterisk -> relay.py -> AudioSocket -> sip_bridge.py -> LiveKit room -> live worker -> recording, status
 1001/1002   700         (in Asterisk's container)  one per call     inmate/outside  (unchanged)
```

**Tested with software phones and synthetic tones** (`backend/tests/test_sip_bridge.py`) **and synthetic speech** ([demo](#start-it-all-without-a-phone)),
**and in part with one Android phone** (below). **Not tested with a human voice or with two real devices.**

**Android test, 30 December 2026**, one phone with Linphone as `1001`, a synthetic tone as the outside party, and
a separate test database and LiveKit. Nothing was recorded, and transcription and detection were off:

| Test | Result |
|---|---|
| Joining a live call through `700` | Passed: joined as `inmate`, with its own LiveKit track |
| Silence before capture | Passed: the tester heard nothing |
| **Sound to the phone (LiveKit to Android)** | **Passed: the tester heard the synthetic tone.** G.711, about 50 sound packets a second each way, none lost during the test |
| Sound from the phone (Android to LiveKit) | **Inconclusive**: the call dropped before the tester was due to speak (below) |
| Capture and recording by the live worker | **Not performed** |

No notice was saved, so the worker never joined. To let the sound through, a test-only participant took the
worker's name in the room for 15 seconds. It could not receive or store sound. So this does not test the worker.

**Microphone level test, 30 December 2026: inconclusive.** A test-only program was to measure the loudness of the
phone's track in LiveKit for 20 seconds, 5 quiet and then 15 speaking, without storing sound. The call dropped
after about 5 seconds, so only the quiet part was measured:

| Measured | Result |
|---|---|
| Quiet seconds 1 to 4 | RMS -100.0 to -82.5 dBFS, highest peak -67.4 dBFS: almost silent |
| Speaking seconds | None measured |
| Sound frames of 20 ms measured in LiveKit | 284 of 1,000 |
| Packets from the phone to Asterisk, first 11 seconds | 126 received, about 550 expected; 0 counted as lost |
| Packets received and lost in LiveKit | Not measured: the call ended before the counters were read |

**Calls to `700` that dropped: fixed.** Asterisk ended this call and the two before it after 18, 36 and 53
seconds, with `Poll timed out while waiting for data` from the bridge. Asterisk 22 ends a call if the rest of a
sound message arrives more than 5 ms after its beginning. `relay.py`, beside Asterisk in the container, now waits
for the rest and hands over whole messages. A test that cuts messages on purpose loses the call without the relay
and keeps it with it (`test_a_message_cut_on_the_way_does_not_end_the_call`). **Not tried again with the Android
phone.** An exchange that was started before this change needs the last command of step 1 again.

### Start it all without a phone

Two software phones hold a call with synthetic voices, and the existing live worker captures it. The program starts
its own exchange, LiveKit, database, API, worker and dashboard, and removes them at the end with what they stored.
Its ports are on this computer only, so **no real phone can reach it and no real voice can be recorded**.
Transcription and detection are off. It needs Windows, Docker Desktop, Node.js and the
[backend's setup](../../backend/README.md#first-time-setup).

```powershell
cd dashboard; npm ci; npm run build; cd ..\backend     # the build is needed once
.\.venv\Scripts\python tools\sip_demo\demo.py          # --check runs and checks every step by itself instead
```

1. Open the address it prints, `http://localhost:3020`, and sign in with the staff number and password beside it.
2. Type `call`. Both phones dial `700`. In **Live monitoring**, open the call: it is not monitored yet.
3. Press **Record notice** for both sides. The call becomes **Monitored** and the voices speak. The transcript shows
   gaps, because no transcription is configured.
4. Type `hangup`, then `redial`: the phone comes back to the same call. Type `mute`: after about 6 seconds the call
   is shown as not monitored. Type `unmute` within 15 seconds, or the call ends.
5. Press **End call**. Both phones are hung up.
6. For a failure: `call`, `notice`, then `crash`. The live worker is killed, and the call ends with the reason.
7. Type `quit`.

### What was tested, 30 December 2026

With software phones, synthetic sound, and the live worker as it is started in use (`tests/test_sip_bridge.py`,
`tests/test_sip_pbx.py`, `demo.py --check`):

| Requirement | Result |
|---|---|
| The worker receives and consumes the right track | Passed: its recording has the inmate's pitch on the inmate's side only, and the outside party's on the other |
| Call, side and SIP Call-ID match | Passed: every track in the database belongs to the right SIP call |
| Two live calls at once stay apart | Passed: 4 pitches, none found in the wrong call or side. The second call came from a test publisher, not from the exchange |
| Nothing before both notices | Passed: no capture, and neither side hears the other |
| Hanging up, dialling again, lost sound, the officer ending the call | Passed |
| The bridge dies | Passed: both phones are hung up, and the call ends with `no_audio` |
| The live worker dies | Passed: the call ends with `worker_lost`, and both phones are hung up |
| **The microphone of an Android phone** | **Pending** (inconclusive, above) |
| **Two real phones** | **Pending** |

### With real phones

You need the exchange from step 1 (run its last command again after updating), and the API and live worker
running in development mode ([backend README](../../backend/README.md)). **If the worker has a transcription key,
it sends the sound to that provider**, as in any monitored call: use acted speech only, or leave the key out.

1. Start a call and note its ID, as in the backend README, but **without** the line that records the notices:

   ```powershell
   $h = @{ "x-dev-officer" = "TEST-001" }
   $api = "http://127.0.0.1:8000/v1/live-sessions"
   (Invoke-RestMethod "http://127.0.0.1:8000/v1/live/contacts" -Headers $h).contacts    # the two IDs
   $body = @{ inmateId = "INMATE_ID"; contactId = "CONTACT_ID"; authorityRef = "TEST-ORDER-1" } | ConvertTo-Json
   $id = (Invoke-RestMethod $api -Method Post -Headers $h -ContentType application/json -Body $body).sessionId
   $id
   ```

2. In another window, from `backend/`, start the bridge for that call and leave it open:

   ```powershell
   .\.venv\Scripts\python -m vigilvoice.sip_bridge --officer TEST-001 --session SESSION_ID
   ```

   If the API runs without `DEV_AUTH`, add `--password-file FILE` with that officer's password, or the bridge stops
   with `401`. For an API on another port, add `--api http://127.0.0.1:PORT`.

3. Dial `700` on `1001` and on `1002`. The bridge prints `joined` with the call, the side and the SIP Call-ID.
   With one phone, let the other side be a tone:
   `python -m vigilvoice.dev_publish --officer TEST-001 --session SESSION_ID --side outside --seconds 60`.
4. Tell both people that the call is recorded, then record that they were told. Until then they hear silence:

   ```powershell
   "inmate","outside" | ForEach-Object { Invoke-RestMethod "$api/$id/notice" -Method Post -Headers $h -ContentType application/json -Body (@{ side = $_ } | ConvertTo-Json) }
   ```

5. They now hear each other. `(Invoke-RestMethod "$api/$id" -Headers $h).monitoring` says `monitored`.
6. End it: `Invoke-RestMethod "$api/$id/end" -Method Post -Headers $h`. Both phones are hung up. The recording:
   `curl.exe -o call.wav "http://127.0.0.1:8000/v1/recordings/$id/audio" -H "x-dev-officer: TEST-001"`.

### Two calls at once, with transcription and detection

`1003` (inmate) and `1004` (outside) are a second pair of phones. Set `SIP_PASSWORD_1003` and `SIP_PASSWORD_1004` in
`deploy/asterisk/.env`, and run the last command of step 1 again.

**With a key, the workers send the sound to Google or Sarvam. Use synthetic or acted speech only.**

1. In `backend/.env`, choose the provider ([all settings](../../backend/docs/AI_PROVIDERS.md)). For Gemini:

   ```text
   GEMINI_API_KEY=<your key>
   GEMINI_LIVE_ENABLED=true
   DETECTION_ENABLED=true
   LIVE_MAX_CALLS=1                      # with a worker for each call, one that dies ends one call
   CODE_WORDS_FILE=var/code-words.json   # optional: {"blue soap": "a mobile phone"}
   ```

2. From `backend/`, each in its own window:

   ```powershell
   .\.venv\Scripts\python -m vigilvoice.serve
   .\.venv\Scripts\python -m vigilvoice.worker live         # once for each call
   .\.venv\Scripts\python -m vigilvoice.worker live
   .\.venv\Scripts\python -m vigilvoice.worker detection
   .\.venv\Scripts\python -m vigilvoice.sip_bridge --officer TEST-001 --line 1001=INMATE_A --line 1003=INMATE_B
   ```

3. Start a call for each inmate, on the dashboard or as above, and dial `700` on all four phones. Each phone joins
   the call that its line's inmate has open, and is hung up if there is none. The bridge stays on for later calls.
4. Record the notices of each call. Sound flows up to 3 seconds after a call is shown as monitored; until then neither
   the other phone nor the recording gets it. Lines and alerts then appear on each call's page.

To check all of this with software phones and without a key, against local stand-ins for Google and Sarvam:
`.\.venv\Scripts\python -m pytest tests\test_sip_ai.py`.

## Two calls on the officer dashboard

Two calls at once, from four software phones to an officer's decision:

```text
4 phones -> Asterisk -> sip_bridge -> LiveKit -> 2 live workers -> lines -> detection worker -> alerts -> dashboard -> officer
```

The program starts its own copy of everything and removes it at the end, with what was stored. All ports are on this
computer only. It needs no key, no `.env` and no real phone, but the same things installed as
[the demo above](#start-it-all-without-a-phone). The first start also builds the exchange's image.

**The AI is a local stand-in.** The phones send tones, and local programs in the place of Google's models know a
sentence for each tone. Every page says so. It shows that calls, lines, alerts and decisions stay together, **not how
well Gemini or Sarvam hears or judges**.

```powershell
cd dashboard; npm ci; npm run build; cd ..\backend     # the build is needed once
.\.venv\Scripts\python tools\sip_demo\dashboard_demo.py
```

1. Open `http://localhost:3020` and sign in with the staff number and password that the program prints.
2. Type `call`. In **Live monitoring** there are two calls, `DEMO-A` and `DEMO-B`, each with its own contact, call ID,
   start and running time. Neither is monitored yet.
3. Type `notice`, or press **Record notice** for each side of each call. Both become **Monitored**.
4. Type `speak`. Each call shows its own lines, under **Prisoner** and **Outside party**. A few seconds later the
   alerts appear: planned violence in call A; distress and a code word in call B.
5. Open an alert. Press **Acknowledge and take it**, start the review, open the evidence and record a decision with a reason. Every step is in
   its **History** and in the audit log. The other alerts do not change, and nothing else follows from the decision.
6. Type `hangup a`. Only call A shows **Disconnected**. `redial a` brings the phone back; otherwise the call ends
   with its reason. Call B goes on.
7. Press **End call** on call B. Only its two phones are hung up.
8. For a failure: `end a` if call A is still open, and once it has ended `call a`, `notice a`, then `crash`. The live workers are killed, and the call is shown as **Failed**.
9. Type `quit`.

`dashboard_demo.py --check` does the same in a real Chrome or Edge and checks each step, in about 90 seconds.
`--shots FOLDER` also saves pictures of the screens. [Results](../../PROJECT_STATUS.md#option-2-phase-4-the-officer-dashboard).

## If it does not work

| Problem | Try |
|---|---|
| The container does not start | `docker logs vigilvoice-pbx-asterisk-1`. Usually a password with other characters, or an old `PBX_ADDRESS` |
| The phone does not register, and no event appears | The phone cannot reach the computer: same network? correct address? Windows network type (step 2)? Try TCP. If the phone that shares the hotspot cannot connect, share it from another phone |
| `ChallengeResponseFailed` | Wrong password in the app |
| `InvalidAccountID` | Wrong username in the app |
| The call connects without sound | Allow the microphone, turn media encryption, STUN and ICE off, and check that G.711 (PCMU or PCMA) is on |
| `700` hangs up at once | Is the bridge running, for a call that is still open? Its window says why. Is port 9092 free (`AUDIO_PORT`)? |
| To see every SIP message | `docker exec vigilvoice-pbx-asterisk-1 asterisk -rx "pjsip set logger on"`, then `docker logs -f vigilvoice-pbx-asterisk-1` |

## Stop it

```powershell
docker compose --env-file deploy/asterisk/.env -f deploy/asterisk/compose.yaml down
```

## Limits

- For tests on a private network only. No TLS or SRTP.
- Docker Desktop hides the phones' addresses, so Asterisk cannot block a single attacker by address.
- Alpine's package is 22.9.0; Asterisk has released newer 22.x versions. Update before any wider use.
- Registrations are held in memory. After a restart a phone is reachable once it registers again, within
  5 minutes; signing in again on the phone is quicker.
