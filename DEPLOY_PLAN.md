# SignDesk deployment plan

## Recommended: Render free web service through January 5, 2027

Deploy SignDesk to a Render free web service so the hosted demo remains available through the end of judging on January 5, 2027. Do not deploy a second Fly.io Sprite as the primary host: the existing Fly $1 no-card credit expires January 3, 2027. Do not add a card or purchase anything.

According to [Render's free service documentation](https://render.com/docs/free), free web services sleep after 15 minutes without inbound traffic and wake on the next request, usually after about a minute. The free tier includes 750 instance hours per month. Without a payment method, Render suspends services if free usage is exceeded. The filesystem is ephemeral, so restarts clear conversations and reset an in-memory usage counter; keep that in mind because the public demo consumes the team's remaining free API credits.

1. Create or use a Render account for Wood Between Studio. Stop if signup requires a card, phone number, or payment.
2. Connect the public repository `https://github.com/woodbetweenstudio/signdesk-iris5`.
3. Create a Blueprint from the repository's `render.yaml`, or create a Docker web service and select the **Free** plan.
4. Set `SIGN_SPEAK_API_KEY` in Render's environment settings without committing it. Set `SIGNDESK_MODE=live` and `SIGNDESK_SECURE_COOKIES=1`.
5. Deploy and open the assigned HTTPS URL in a private window. Check `/healthz` for `"mode": "live"`, upload `media/live-avatar-sample.mp4`, and generate a short staff reply.
6. Use that URL as the working prototype and check it periodically through January 5.

No hosting deployment has been performed yet. The Docker configuration has been prepared but not built locally because Docker is unavailable.

## Judge installation fallback

The official rules allow a live link, a test build, or install steps, free and available through judging. With Python 3.11 or later:

```bash
git clone https://github.com/woodbetweenstudio/signdesk-iris5 && cd signdesk-iris5 && python3 app.py --demo
```

Open http://127.0.0.1:8080. This offline command shows simulated responses only. Judges can set their own `SIGN_SPEAK_API_KEY` and run `python3 app.py` for live use. Never put the team's secret key in a repository, submission form, or downloadable test build. Credentials must not be shared under the hackathon rules.

If a live hosted link is unavailable, submitting install steps alone should state this limitation honestly.

## Alternative: Fly.io Sprite until the free credit ends

Optional target: a separate Sprite named `signdesk` in `wood-between-studio`. Do not modify `gift-auditor`. If used before January 3, continue providing the judge installation instructions for the remainder of judging.

## 1. Connect the key locally

The team is registered and the free credit is active. Supply the server secret key (`s8k_sk_...`) from secure storage as `SIGN_SPEAK_API_KEY`, then run:

```bash
python3 check_live.py
```

Add `--video media/live-avatar-sample.mp4 --generate` only if another credit-consuming round-trip test is needed.

## 2. Create the second Sprite and copy the app

Check Fly credit first. Run from the project directory on a machine with the Wood Between Studio Fly SSH access.

```bash
export ORG=wood-between-studio
export SPRITE=signdesk
ssh "$ORG@sprites.dev" sprite list
ssh "$ORG@sprites.dev" sprite create "$SPRITE"

tar -C . \
  --exclude=.git --exclude=__pycache__ --exclude=.pytest_cache --exclude=.venv \
  --exclude=.env --exclude='.env.*' --exclude=data --exclude='*.key' --exclude='*.pem' --exclude=.sign_speak_key \
  -czf /tmp/signdesk.tgz app.py check_live.py signdesk static deploy README.md API_NOTES.md
scp /tmp/signdesk.tgz "$SPRITE--default--$ORG@sprites.dev:/tmp/signdesk.tgz"
ssh "$SPRITE--default--$ORG@sprites.dev" \
  'mkdir -p ~/signdesk ~/data && tar -C ~/signdesk -xzf /tmp/signdesk.tgz && rm /tmp/signdesk.tgz'
```

## 3. Store the key and register the service

Open the Sprite with `ssh signdesk--default--wood-between-studio@sprites.dev`. Inside it:

```bash
python3 --version   # must be 3.11 or newer
umask 077
mkdir -p ~/.config/signdesk
python3 - <<'PY'
import getpass, os
from pathlib import Path
key = getpass.getpass("Sign-Speak server key: ").strip()
if not key.startswith("s8k_sk_") or not all(c.isalnum() or c in "_-" for c in key):
    raise SystemExit("Unexpected key format; nothing saved.")
path = Path.home() / ".config/signdesk/env"
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    f.write("SIGN_SPEAK_API_KEY=" + key + "\nSIGNDESK_MAX_API_CALLS=300\n")
os.chmod(path, 0o600)
print("Saved.")
PY
set -a; source ~/.config/signdesk/env; set +a
cd ~/signdesk && python3 check_live.py
sprite-env service register http --port 8080 --protocol http -- /bin/bash /home/sprite/signdesk/deploy/signdesk.sh
sprite-env service list
curl -fsS http://localhost:8080/healthz
```

Alternatively, register the service from your local machine to set an automatic restart policy:

```bash
ssh "$ORG@sprites.dev" sprite service register "$SPRITE" http --port 8080 --protocol http --restart always -- \
  /bin/bash /home/sprite/signdesk/deploy/signdesk.sh
```

Use only one registration method.

## 4. Publish and verify

```bash
ssh "$ORG@sprites.dev" sprite update "$SPRITE" --public
ssh "$ORG@sprites.dev" sprite get "$SPRITE"
curl -fsS https://ACTUAL-SPRITE-URL/healthz
```

The health response must contain `"ok": true` and `"mode": "live"`. Open the HTTPS URL in a private browser window, record or upload a short consented ASL clip, confirm the translation, and generate a signed reply. Check that the avatar video plays and that ending the session clears the conversation.

The public judge link needs no login. The persistent limit of 300 metered operations protects the free credit. Sign-Speak states that nothing is charged when hackathon credits run out; do not choose a paid plan.

## 5. Keep available through judging

Check the public URL once a day through January 5, 2027 and monitor both free credit balances. After judging, remove only this Sprite if it is no longer needed:

```bash
ssh wood-between-studio@sprites.dev sprite delete signdesk
```

Commands follow the current [Sprites quickstart](https://docs.fly.io/sprites/quickstart).
