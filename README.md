# SignDesk

**Two-way ASL and English conversations at the front desk.** Built by Wood Between Studio for the Sign-Speak IRIS 5 Hackathon.

SignDesk is a shared-screen web app for clinic front desks, school offices, and general reception desks. A Deaf visitor records ASL with a webcam or uploads a video. Sign-Speak IRIS 5 translates it into English, and the visitor confirms or corrects the translation. Staff type a reply, choose a template, or dictate a reply. Sign-Speak turns that reply into a signing avatar video, displayed alongside large written text.

## Features

- Clinic, school office, and front desk templates.
- Webcam recording without audio, video upload, and typed alternatives.
- Visitor confirmation and correction of recognized ASL.
- Staff dictation with review before sending.
- Selectable signing avatars and slower video playback.
- Optional spoken playback of confirmed visitor messages.
- Instant visual urgent phrases that work even when the API is unavailable.
- Downloadable text and JSON conversation logs; ending a session clears its local messages.
- Larger text, high contrast, keyboard navigation, and a responsive layout.

This is a prototype for everyday front-desk communication. It does not replace a qualified interpreter for medical or legal decisions. Urgent phrases only alert people looking at the same screen and do not contact emergency services. SignDesk is designed for one shared screen; it does not pair separate devices.

## Run

Requires Python 3.11 or later. The application uses only the Python standard library.

Offline demo:

```bash
python3 app.py --demo --port 8080
```

Open http://127.0.0.1:8080. Demo mode displays a permanent banner and simulated responses. It does not translate recordings or generate signing videos.

Live mode, with the key supplied through a secure environment:

```bash
# Set SIGN_SPEAK_API_KEY to the server secret key without committing it or printing it.
export SIGNDESK_MODE=live
python3 check_live.py
python3 app.py --port 8080
```

Without a mode setting, SignDesk starts in live mode if `SIGN_SPEAK_API_KEY` exists and in demo mode otherwise. `SIGNDESK_MODE=live` fails at startup if the key is missing or is not a server secret key. `SIGNDESK_MODE=demo` always stays offline. The app does not automatically read `.env` files. Browser camera access requires HTTPS or localhost.

`check_live.py` only reads models, avatars, and usage by default. Add `--video /path/to/consented.mp4` to test recognition, and `--generate` to test avatar generation. Those two options consume API credits.

## Run in one command

From a clone of https://github.com/woodbetweenstudio/signdesk-iris5:

```bash
python3 app.py --demo
```

Then open http://127.0.0.1:8080. For live translation, set `SIGN_SPEAK_API_KEY` to your own Sign-Speak server key and run `python3 app.py`. Upload `media/live-avatar-sample.mp4`, a generated ASL clip, to try recognition.

Docker:

```bash
docker build -t signdesk . && docker run --rm -p 8080:8080 -e SIGNDESK_MODE=demo signdesk
```

For live Docker use, replace `-e SIGNDESK_MODE=demo` with `-e SIGN_SPEAK_API_KEY -e SIGNDESK_MODE=live` after setting the variable in your environment.

## Tests

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

Tests run offline against demo mode and a local simulated Sign-Speak HTTP server.

## Limits and privacy

SignDesk accepts video and audio uploads up to 20 MB. Browser recordings stop after 30 seconds; uploaded media may be up to 2 minutes according to the duration reported by Sign-Speak. Each conversation holds up to 80 regular messages, with a small reserve for urgent phrases.

`SIGNDESK_MAX_API_CALLS` defaults to 300 metered operations per server lifetime. Set `SIGNDESK_COUNTER_FILE` to persist this counter across restarts.

Conversations are isolated by an HttpOnly, SameSite cookie and held only in server memory. They expire after two hours of inactivity or when the user ends the session. Restarting the server also clears them. Uploaded input files are deleted from Sign-Speak after processing; the interface warns if deletion fails. Sign-Speak's retention and content terms still apply to data sent to it. Do not submit sensitive personal or medical information.

## More information

- [API_NOTES.md](API_NOTES.md): verified Sign-Speak endpoints and authentication.
- [DEPLOY_PLAN.md](DEPLOY_PLAN.md): deployment to a Fly.io Sprite.
- [SUBMISSION_DRAFT.md](SUBMISSION_DRAFT.md): submission answers and demo script.
