# SignDesk submission draft

**Draft only. Live API verification and demo recording are complete. Deploy hosting and upload the demo video before submitting.** The entry is final after submission. Deadline: December 31, 2026, 10:59 PM CT (11:59 PM ET).

Submit at https://www.sign-speak.com/hackathon#submit.

## Form fields

**Your name:** Wood Between Studio if accepted; use the representative's full name only if the form requires it.

**Email:** woodbetweenstudio@mail.grokbot.com

**Team name:** Wood Between Studio

**Collaborators:** Leave blank.

**Project name:** SignDesk

**Short description:** A shared-screen front-desk app that lets Deaf visitors communicate in ASL and hearing staff respond in speech, text, or signed video.

**What problem does it solve, and who is it for?**

Deaf visitors often have to pass written notes back and forth or rely on lip-reading to check in at a clinic, school office, or reception desk. SignDesk puts a two-way conversation on one shared screen. The visitor signs in ASL and checks the English translation, and staff can type, choose a quick reply, or speak a response that the visitor watches in ASL. Both people can see urgent phrases immediately. It is built for Deaf and hard-of-hearing visitors and the front-desk staff who serve them, and it lets visitors request a human interpreter when one is needed.

**Which parts are new?**

Everything in SignDesk is new and was built during the Submission Period, starting December 29, 2026. Wood Between Studio created the Python backend, the web interface, the Sign-Speak integration, and the tests for this hackathon. The application uses only the Python standard library and plain HTML, CSS, and JavaScript. It was developed with AI-assisted coding.

**Working prototype:** Replace with the deployed HTTPS URL after deployment. Backup instruction text, if a hosted link cannot be provided:

Free demo with Python 3.11+: git clone https://github.com/woodbetweenstudio/signdesk-iris5 && cd signdesk-iris5 && python3 app.py --demo. Open http://127.0.0.1:8080. For live ASL, set your own SIGN_SPEAK_API_KEY and run python3 app.py. See README for Docker instructions. Available through January 5, 2027.

**Demo video:** [PUBLIC OR UNLISTED YOUTUBE OR VIMEO URL]. Recorded file: `media/signdesk-demo.mp4`, 81 seconds, 1280×720.

**How is Sign-Speak's technology integrated?**

The browser sends a consented ASL recording to our server, which uploads it with POST /v1/files and waits for it to become ready. POST /v1/sign/translations with iris.5.glance translates ASL into English. Staff speech uses POST /v1/audio/transcriptions with asr.1. Staff replies use POST /v1/sign/generations with slg.3.md to create an avatar video; GET /v1/avatars fills the avatar picker. Optional visitor audio uses POST /v1/audio/speech. Our server polls each job, keeps the secret key private, and deletes uploaded input files after processing.

**Technical verification:**

Public source: https://github.com/woodbetweenstudio/signdesk-iris5. On December 29, 2026, live generation slggen_7fca9028a9eb4f9c9cd68e364c00a705 (slg.3.md) produced a 3.975-second ASL video. Live translation slrtx_e5cef4dd4cc243089bf15b0321e645f7 (iris.5.glance) recognized that video as exactly the original text. The sample video is included in the repository for judges to upload. All 94 offline automated tests pass.

**Code repository link:** https://github.com/woodbetweenstudio/signdesk-iris5

**How easy was the Sign-Speak API to use? (required):** 4 – Easy

**What worked well?** Uploading media, polling asynchronous jobs, generating signed video, and translating it back into English all worked through the documented API. Our first live round trip returned exactly the original clinic message.

**What should we improve?** A remaining-credit balance in the usage response would help developers track free credits.

## Live verification metrics

Recorded on December 29, 2026.

| Check | Result |
| --- | --- |
| `GET /models`, `GET /avatars`, `GET /usage` | All successful; required models and five avatars available |
| `slg.3.md` generation | Job `slggen_7fca9028a9eb4f9c9cd68e364c00a705`; 3.975-second MP4, 628×512, 289,512 bytes; completed in 9.54 seconds |
| Input to generation | "Welcome to the clinic. Please have a seat. The doctor will be right with you." |
| `iris.5.glance` recognition | Job `slrtx_e5cef4dd4cc243089bf15b0321e645f7`; exact match to the input text; three segments; relative confidence 0.963; completed in 18.58 seconds |
| Initial round-trip usage | 7.975 input seconds; 0.139 credits |
| Total usage including demo recording | 4 inference requests; 16.325 input seconds; 0.288 credits |
| Calculated remaining credit | Approximately 399.712 of the initial 400 credits, or $99.928 of $100, assuming no other usage. `/usage` does not return a remaining balance directly. |
| Automated tests | 94 passed |

The round-trip input was itself an avatar-generated ASL video, not a recording of a human signer. Live staff dictation and live spoken playback were not exercised; their request handling is covered by offline tests.

## Hosting recommendation

Use **Render's free web service**, which can remain available through January 5, 2027 without a card. Do not use a new Fly.io Sprite as the primary host because the Fly no-card credit expires January 3. See [DEPLOY_PLAN.md](DEPLOY_PLAN.md) and `render.yaml`.

Render sleeps after 15 minutes of inactivity and takes about a minute to wake. Stop and use the fallback if Render signup requires payment, a card, or a phone number.

Fly fallback: deploy to Fly now only if Render is unavailable, and submit backup installation instructions as well. The working-prototype form field is limited to 500 characters. The official rules explicitly accept a live link, test build, or install steps. A local live installation requires the judge's own API key; do not share the team's key.

## Recorded demo video

| Approximate time | Content |
| --- | --- |
| 0:00–0:11 | Introduction and upload of the generated ASL sample |
| 0:11–0:30 | Live IRIS 5 translation and visitor confirmation |
| 0:30–0:53 | Live staff reply, signed avatar video, slow playback, and confirmation |
| 0:53–1:06 | Urgent visual phrases and interpreter request |
| 1:06–1:21 | Conversation log export, ending the session, and closing screen |

The video uses on-screen titles and captions. Eight seconds of the recognition waiting period were removed, and an enlarged view of the live avatar reply was added during playback.

## Final checklist

- [x] Live ASL generation and recognition verified.
- [x] Public repository prepared under Wood Between Studio.
- [x] Demo video recorded with no third-party music.
- [ ] Hosted app deployed; health check reports `live`.
- [ ] Hosted link remains free and available through January 5, 2027.
- [ ] Demo uploaded as public or unlisted to YouTube or Vimeo, and URL added.
- [ ] All placeholders replaced and every answer checked.
- [ ] Final submission approved before sending, because the entry cannot be edited afterward.
