# LiveKit and WebRTC

*Specification: Sections 3, 4 and 10. LiveKit telephony details come from general engineering knowledge. Check the current documentation when installing.*

LiveKit is the media server. We host it ourselves. It joins the prisoner's device, using WebRTC, and the outside party's ordinary phone line, using a SIP trunk. It gives us one audio track per side.

This page covers the server. For the app, see [LiveKit in the app](../07_MOBILE_APPLICATION/LIVEKIT_INTEGRATION.md).

## Room for each call

| Participant | Connects by | May publish | May listen |
|---|---|---|---|
| Prisoner device | WebRTC, with a room token | Yes | Yes |
| Outside party | SIP trunk | Yes | Yes |
| Audio worker | LiveKit Python SDK | No | Yes, monitored calls only |

**Proposed:** name the room after the call ID, give the prisoner and outside party fixed identities (`inmate` and `outside`), and take the channel from the identity. Never work it out from the order in which people join.

## Room tokens

- Issued by the server for one call and one room
- Valid for 2 minutes to join
- Never include the LiveKit secret or the Gemini key

## Order of events

1. The gate approves the call and creates the `calls` row.
2. The server creates the room and gives the device a token.
3. The device shows and speaks the notice, then sends `notice-ack`.
4. The server dials the outside party and plays them the notice when they answer. They can hang up.
5. When both notices have finished, set `notice_played_at`.
6. Only now may the audio worker subscribe and record.

**Private calls:** do not send the audio worker to the room at all. A worker that was never invited cannot record by mistake.

## Encryption

WebRTC audio uses DTLS-SRTP. The phone line beyond the SIP trunk is an ordinary telephone call and is not encrypted by us.

## Browser version

For stage 5, a browser page joins the same room with the same kind of token. It can stand in for the app permanently if time runs short.
