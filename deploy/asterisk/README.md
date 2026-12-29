# Test telephone exchange (Asterisk)

Option 2, Phase 1. A small exchange on your own computer, so that an Android phone with a SIP app can
make and receive **test calls**. Asterisk 22.9 (long-term support) runs in Docker, separate from
`deploy/compose.yaml`.

**It is not connected to VIGILVOICE yet.** Calls here are not recorded, transcribed, analysed or shown on
the dashboard, and they do not pass the call gate. There is no trunk, so no outside number can be called.

| Number | What it is |
|---|---|
| `1001` | The Android phone |
| `1002` | A second phone or a SIP app on a computer |
| `600` | Echo: you hear yourself. Enough to test with one phone |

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

## If it does not work

| Problem | Try |
|---|---|
| The container does not start | `docker logs vigilvoice-pbx-asterisk-1`. Usually a password with other characters, or an old `PBX_ADDRESS` |
| The phone does not register, and no event appears | The phone cannot reach the computer: same network? correct address? Windows network type (step 2)? Try TCP. If the phone that shares the hotspot cannot connect, share it from another phone |
| `ChallengeResponseFailed` | Wrong password in the app |
| `InvalidAccountID` | Wrong username in the app |
| The call connects without sound | Allow the microphone, turn media encryption, STUN and ICE off, and check that G.711 (PCMU or PCMA) is on |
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
