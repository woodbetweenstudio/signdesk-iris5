# Sign-Speak API notes

Verified December 29, 2026 against the live [hackathon page](https://www.sign-speak.com/hackathon), [official rules](https://www.sign-speak.com/hackathon/rules), [API documentation](https://docs.sign-speak.com/), and [OpenAPI contract](https://docs.sign-speak.com/openapi.json). The OpenAPI document identifies itself as version `1.0.0-draft`; recheck it when the key arrives. Both directions were verified with live API calls through SignDesk on December 29, 2026; see below.

## Authentication

Base URL: `https://api.sign-speak.com/v1`

`Authorization: Bearer $SIGN_SPEAK_API_KEY`

- Server secret keys: `s8k_sk_...`, used by SignDesk.
- Publishable keys: `s8k_pk_...`, for browsers and apps; cannot call `/usage`.
- Admin keys: `s8k_admin_...`, for `/admin/*` only.
- Real-time client secrets: `s8k_cs_...`, valid for one session.
- `X-API-Key: <key>` is also supported. Older unversioned API keys do not work under `/v1`.
- Each key can access only the files and jobs it created.

The hackathon requires meaningful use of the Sign-Speak API and encourages IRIS 5. It does not mandate a particular endpoint.

## Endpoints wired into SignDesk

| Method and path under `/v1` | Purpose | Request and result |
| --- | --- | --- |
| `POST /files` | Upload a webcam recording, video clip, or staff audio | Multipart with `purpose=input` **before** `file`. Returns a file with `id` and `status`. |
| `GET /files/{file_id}` | Wait until the upload is ready | Poll `processing`, `ready`, or `rejected`. Returns `duration_sec`. |
| `DELETE /files/{file_id}` | Remove the uploaded input after processing | Called in a final cleanup step. Sign-Speak may retain deleted bytes for up to 14 days. |
| `POST /sign/translations` | ASL recognition | `{"model":"iris.5.glance","input":{"file_id":"file_..."},"response_format":"json","hint":"..."}`. Returns 202. |
| `GET /sign/translations/{translation_id}` | Retrieve English translation | Completed result includes `text`, `segments`, `confidence`, `model`, and `usage`. |
| `POST /audio/transcriptions` | Optional staff dictation | `{"model":"asr.1","input":{"file_id":"file_..."},"language":"en","response_format":"json"}`. Returns 202. |
| `GET /audio/transcriptions/{transcription_id}` | Retrieve staff dictation | Completed result includes `text` and `segments`. |
| `POST /sign/generations` | Generate a signing avatar | `{"model":"slg.3.md","input":{"text":"Hello, how are you?"},"size":"720p"}`. Optional `avatar`; v2 avatars support `background:"solid"` and `background_color`. Returns 202. |
| `GET /sign/generations/{generation_id}` | Retrieve avatar video | Completed `output.url` is a short-lived HTTPS download URL. SignDesk fetches the resource again for each playback. |
| `POST /sign/translations/{translation_id}/cancel` | Cancel ASL recognition | No body. A finished job returns 409 `not_cancelable`. |
| `POST /audio/transcriptions/{transcription_id}/cancel` | Cancel dictation | Same cancellation behavior. |
| `POST /sign/generations/{generation_id}/cancel` | Cancel avatar generation | Same cancellation behavior. |
| `POST /audio/speech` | Optional spoken version of a confirmed visitor message | `{"input":"Hello there","voice":"default-female","language":"en"}`. Synchronous MP3 response. |
| `GET /avatars` | Populate avatar picker | `data[]` contains `id` and `name`. |
| `GET /models` | Read-only preflight check | `check_live.py` verifies that the required models are available. |
| `GET /usage?start_time={unix_seconds}` | Read-only usage check | Secret keys only; used by `check_live.py`. Required `start_time` is Unix seconds; SignDesk defaults to 7 days ago. The live API rejects ISO-8601 values. Optional `end_time`, `bucket`, and `group_by` are supported. |

Recognition models: `iris.5.glimpse` (fastest), `iris.5.glance` (default), `iris.5.view`, and `iris.5.gaze`. The confidence score is relative, not a probability that the text is correct, so SignDesk asks the visitor to confirm every ASL translation.

## Job handling

- Job states: `queued`, `in_progress`, `completed`, `failed`, `canceled`.
- Translation, transcription, and generation creation requests accept `Idempotency-Key`. SignDesk generates one UUID per job and reuses it for retries.
- Errors have `error.code`, `error.message`, and `request_id`. Failed jobs also carry an `error` object.
- Rate limits and temporary server errors are retried up to three attempts total, respecting `Retry-After`. Non-idempotent uploads and speech requests are not automatically retried after network or server errors.
- Live failures are shown to the user. They never turn into simulated results.

## Documented features not used

Sign-Speak also documents real-time WebRTC recognition (`POST /realtime/client_secrets`, `POST /realtime/calls`, `PATCH /realtime/calls/{call_id}`, `DELETE /realtime/calls/{call_id}`), text translation (`POST /text/translations`, which does **not** generate sign language), optional SRT/VTT caption output, feedback, and webhooks. SignDesk uses short recorded turns because they work across browsers without maintaining a real-time connection. It is therefore near-real-time, turn-based communication, not streaming recognition.

The hackathon page also mentions signcaption.ai as an optional captioning tool for the demo video.

## Other input options

Translation also accepts `{"url":"https://..."}` or base64 `{"data":"...","mime_type":"video/mp4"}`. SignDesk uses file uploads so that recordings do not need public URLs and can be deleted afterward.

Sources: [authentication](https://docs.sign-speak.com/authentication), [quickstart](https://docs.sign-speak.com/quickstart), [inputs](https://docs.sign-speak.com/guides/inputs), [jobs](https://docs.sign-speak.com/guides/jobs), [speech](https://docs.sign-speak.com/guides/speech), [errors](https://docs.sign-speak.com/guides/errors), [idempotency](https://docs.sign-speak.com/guides/idempotency).

## Live verification — December 29, 2026

- `GET /models`, `GET /avatars`, and `GET /usage?start_time=...` returned successfully.
- `GET /usage` requires `start_time` as Unix seconds. An ISO-8601 timestamp returned HTTP 400 `invalid_parameter`. The usage response reports credits consumed and input-second quota, but not the remaining credit balance.
- `slg.3.md` generated a 3.975-second, 628×512 H.264 MP4 in 9.54 seconds, saved as `media/live-avatar-sample.mp4`. The download response used `binary/octet-stream`; the resource metadata identified the file as `video/mp4`.
- Uploading that video and translating it with `iris.5.glance` returned exactly the original sentence in 18.58 seconds, with a relative confidence score of 0.963. The uploaded input file was deleted afterward.
- A second live generation and recognition were performed while recording the demo video.
