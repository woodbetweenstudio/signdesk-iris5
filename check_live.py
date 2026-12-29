"""Check live Sign-Speak configuration. Read-only unless a video or generation is requested."""
import argparse
import mimetypes
import os
import sys
import threading
import time
from pathlib import Path

from signdesk.client import APIError, Config, GENERATION_MODEL, SignSpeakClient, TRANSCRIPTION_MODEL
from signdesk.server import AppError, MAX_MEDIA, validate_media


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", type=Path, help="Consented ASL video for a credit-consuming recognition test")
    parser.add_argument("--generate", action="store_true", help="Generate a short signed reply (uses credits)")
    args = parser.parse_args()
    try:
        config = Config.from_env(dict(os.environ, SIGNDESK_MODE="live"))
        c = SignSpeakClient(config.api_key)
        ids = {m.get("id") for m in c.models().get("data", []) if isinstance(m, dict) and m.get("id")}
        print("Models:", ", ".join(sorted(ids)))
        print("Avatars:", ", ".join(a["id"] for a in c.avatars()))
        usage = c.usage(start_time=int(time.time()) - 7 * 24 * 60 * 60)
        rows = usage.get("data") or []
        credits = sum(float(row.get("credits") or 0) for row in rows)
        seconds = sum(float(row.get("input_seconds") or 0) for row in rows)
        print(f"Usage endpoint: OK (last 7 days: {seconds:g} input seconds, {credits:g} credits used)")
        quota = (usage.get("quota") or {}).get("input_seconds") or {}
        if quota:
            print(f"Rolling 30-day input quota: {quota.get('used_seconds')} / {quota.get('limit_seconds')} seconds")
        missing = [m for m in ("iris.5.glance", GENERATION_MODEL, TRANSCRIPTION_MODEL) if m not in ids]
        if missing:
            print("Expected models not listed:", ", ".join(missing), file=sys.stderr)
            return 1
        if args.video:
            if args.video.stat().st_size > MAX_MEDIA:
                raise ValueError("Video exceeds 20 MB.")
            data = args.video.read_bytes()
            mime = mimetypes.guess_type(args.video.name)[0] or ""
            validate_media(data, mime, "asl")
            result = c.recognize(data, mime, cancel=threading.Event(),
                                 progress=lambda status: print("Recognition:", status),
                                 on_job=lambda job: print("Sign-Speak job:", job))
            print("Translation:", result["text"])
        if args.generate:
            jobs = []
            c.generate("Welcome. How can I help you today?", cancel=threading.Event(),
                       progress=lambda status: print("Generation:", status), on_job=jobs.append)
            c.video_url(jobs[0])
            print("Signing video ready. Sign-Speak job:", jobs[0])
        print("Live check passed.")
        return 0
    except APIError as e:
        print(f"Sign-Speak error ({e.code}): {e.message}", file=sys.stderr)
    except AppError as e:
        print(e.message, file=sys.stderr)
    except (ValueError, OSError) as e:
        print(str(e), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
