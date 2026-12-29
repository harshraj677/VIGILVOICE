# Recorded audio API

*Specification: Section 8. All endpoints are listed in [REST API contracts](../06_SHARED_BACKEND/REST_API_CONTRACTS.md).*

The specification gives the paths, purposes and roles. The request and response bodies here are **proposed**. Once built, `/openapi.json` is the contract.

## Upload a recording

`POST /v1/recordings`, as `multipart/form-data`, with an `Idempotency-Key` header holding a UUID. Make one key for each upload the officer means to make, and send the same key on every retry.

| Field | Required | Notes |
|---|---|---|
| `file` | Yes | See [Audio upload](AUDIO_UPLOAD.md) |
| `authorityRef` | Yes | The order that permits analysis |
| `notLegalCall` | Yes | Must be `true` |
| `recordedAt` | No | When the call took place |
| `confirmSeparate` | No | `true` when the officer confirms that already uploaded audio is a separate call. Audited |

```json
{ "callId": "6f0c...", "status": "queued" }
```

| Status | When |
|---|---|
| 202 | Accepted, or the same upload retried |
| 409 | The key was used for a different upload, or the audio is already uploaded (`existingCallId`) |
| 413 | Over 500 MB |
| 415 | Not a supported audio type |
| 422 | Key, authority or declaration missing |

## Get a transcript

Built. Monitors and supervisors, their own prison only. Request and response bodies are in [transcript storage](../../backend/docs/TRANSCRIPT_STORAGE_DESIGN.md#4-api-contracts).

| Endpoint | Returns |
|---|---|
| `GET /v1/recordings/:id/transcript/status` | Progress. No content |
| `GET /v1/recordings/:id/transcript` | The current transcript, or `?version=` |
| `GET /v1/recordings/:id/transcript/segments` | Timed segments, with `limit`, `cursor`, `fromMs`, `toMs` |

These replace the specification's `GET /v1/calls/:id/segments`.

## Get audio

`GET /v1/calls/:id/audio` returns a link that works for 5 minutes. The player asks for a new one when it expires. Write an audit entry for each request.

## Search

`GET /v1/search?q=`

```json
{ "results": [ { "callId": "6f0c...", "segmentId": "812", "startMs": 192000, "text": "..." } ] }
```

Search matches whole words. Kannada words are not reduced to a root, so one form of a word misses the others. Offer prefix search, and consider a trigram index if officers find it too strict.

Every endpoint returns 404 for a call in another prison, exactly as if it did not exist.
