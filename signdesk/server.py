from __future__ import annotations

import argparse
import copy
import json
import os
import re
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .catalog import CONTEXTS, URGENT
from .client import APIError, Canceled, Config, RECOGNITION_MODELS, SignSpeakClient
from .mock import MockClient

ROOT = Path(__file__).resolve().parent.parent
STATIC = {"/": ("index.html", "text/html; charset=utf-8"),
          "/index.html": ("index.html", "text/html; charset=utf-8"),
          "/static/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/static/style.css": ("style.css", "text/css; charset=utf-8"),
          "/favicon.svg": ("favicon.svg", "image/svg+xml")}
MAX_MEDIA = 20 * 1024 * 1024
MAX_JSON = 32 * 1024
PENDING = {"queued", "uploading", "processing_file", "in_progress"}
VIDEO_TYPES = {"video/mp4", "video/webm", "video/quicktime"}
AUDIO_TYPES = {"audio/webm", "audio/mp4", "audio/mpeg", "audio/wav", "audio/ogg"}


class AppError(Exception):
    def __init__(self, message, status=400, code="bad_request"):
        super().__init__(message)
        self.message, self.status, self.code = message, status, code


def text_value(value, maximum=1000):
    if not isinstance(value, str) or not value.strip():
        raise AppError("Enter a message first.")
    value = value.strip()
    if len(value) > maximum:
        raise AppError(f"Keep the message to {maximum} characters or fewer.")
    if any(ord(c) < 32 and c not in "\n\t" for c in value):
        raise AppError("The message contains unsupported control characters.")
    return value


def validate_media(data, mime, kind):
    allowed = VIDEO_TYPES if kind == "asl" else AUDIO_TYPES | VIDEO_TYPES
    if mime not in allowed:
        raise AppError("Unsupported media format.", 415)
    if not data:
        raise AppError("The recording is empty.")
    webm = data.startswith(b"\x1a\x45\xdf\xa3")
    mp4 = len(data) >= 12 and data[4:8] in {b"ftyp", b"moov", b"mdat", b"wide", b"free"}
    checks = {
        "video/webm": webm, "audio/webm": webm,
        "video/mp4": mp4, "video/quicktime": mp4, "audio/mp4": mp4,
        "audio/wav": data.startswith(b"RIFF") and data[8:12] == b"WAVE",
        "audio/ogg": data.startswith(b"OggS"),
        "audio/mpeg": data.startswith(b"ID3") or (len(data) > 1 and data[0] == 255 and (data[1] & 224) == 224),
    }
    if not checks.get(mime, False):
        raise AppError("The file contents do not match the selected media format.", 415)


def env_int(name, default, minimum=1):
    value = int(os.environ.get(name, str(default)))
    if value < minimum:
        raise ValueError(f"{name} must be at least {minimum}.")
    return value


class App:
    def __init__(self, config=None, client=None, *, max_calls=None, session_ttl=7200):
        self.config = config or Config.from_env()
        self.client = client or (SignSpeakClient(self.config.api_key) if self.config.mode == "live" else MockClient())
        self.lock = threading.RLock()
        self.sessions = {}
        self.pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="signdesk")
        self.ttl = session_ttl
        self.max_calls = max_calls if max_calls is not None else env_int("SIGNDESK_MAX_API_CALLS", 300)
        self.counter_path = os.environ.get("SIGNDESK_COUNTER_FILE", "") if self.config.mode == "live" else ""
        self.calls = 0
        if self.counter_path and Path(self.counter_path).exists():
            self.calls = int(json.loads(Path(self.counter_path).read_text())["calls"])
        self.avatar_cache = None
        self.avatar_lock = threading.Lock()
        self.speech_busy = set()
        self.stopped = threading.Event()
        self.public_origin = os.environ.get("SIGNDESK_PUBLIC_ORIGIN", "").rstrip("/")
        self.secure_cookie = (os.environ.get("SIGNDESK_SECURE_COOKIES", "").lower() in {"1", "true", "yes"}
                              or os.environ.get("RENDER", "").lower() == "true")
        self.janitor = threading.Thread(target=self._janitor, daemon=True)
        self.janitor.start()

    def _janitor(self):
        while not self.stopped.wait(60):
            self.expire()

    def expire(self):
        now = time.time()
        with self.lock:
            for sid, s in list(self.sessions.items()):
                if now - s["touched"] > self.ttl:
                    self._delete(sid)

    def _delete(self, sid):
        s = self.sessions.pop(sid, None)
        if s:
            s["deleted"] = True
            for event in s["events"].values():
                event.set()
        return s

    def new_session(self, context="clinic"):
        if not isinstance(context, str) or context not in CONTEXTS:
            raise AppError("Choose clinic, school, or front desk.")
        with self.lock:
            self.expire()
            if len(self.sessions) >= 200:
                raise AppError("SignDesk is busy. Please try again later.", 503)
            sid = secrets.token_urlsafe(32)
            s = {"created": time.time(), "touched": time.time(), "context": context,
                 "messages": [], "events": {}, "deleted": False}
            self.sessions[sid] = s
            return sid, s

    def avatars(self):
        with self.avatar_lock:
            if self.avatar_cache is None:
                self.avatar_cache = self.client.avatars()
            return self.avatar_cache

    def charge(self):
        """Reserve one metered operation under the application usage cap."""
        with self.lock:
            if self.calls >= self.max_calls:
                raise AppError("This demo has reached its Sign-Speak usage limit. Typed messages still work.", 429, "usage_limit")
            self.calls += 1
            if self.counter_path:
                p = Path(self.counter_path)
                try:
                    p.parent.mkdir(parents=True, exist_ok=True)
                    tmp = p.with_suffix(".tmp")
                    tmp.write_text(json.dumps({"calls": self.calls}))
                    tmp.replace(p)
                except OSError:
                    self.calls -= 1
                    raise AppError("Could not record API usage; the request was not sent.", 503) from None

    def _ensure_open(self, s):
        if s["deleted"]:
            raise AppError("This conversation has ended. Start a new one.", 410, "session_ended")
        s["touched"] = time.time()

    def _active(self, s):
        return sum(m["status"] in PENDING or m.get("speaking", False) for m in s["messages"])

    def _add(self, s, role, source, text="", **extra):
        if len(s["messages"]) >= 80:
            raise AppError("This conversation is full. Download the log and start a new conversation.", 429)
        m = {
            "id": secrets.token_hex(12), "role": role, "source": source, "text": text,
            "status": "completed", "created_at": datetime.now(timezone.utc).isoformat(),
            "mode": self.config.mode, "confirmed": source in {"typed", "urgent"},
            "urgent": False, "error": None, "has_video": False,
        }
        m.update(extra)
        s["messages"].append(m)
        return m

    def find(self, s, mid):
        for m in s["messages"]:
            if m["id"] == mid:
                return m
        raise AppError("Message not found.", 404)

    def snapshot(self, s):
        with self.lock:
            self._ensure_open(s)
            out = []
            for m in s["messages"]:
                item = {k: copy.deepcopy(v) for k, v in m.items() if not k.startswith("_")}
                out.append(item)
            return {"context": s["context"], "mode": self.config.mode, "messages": out,
                    "created_at": datetime.fromtimestamp(s["created"], timezone.utc).isoformat()}

    def _start(self, s, m, action):
        event = threading.Event()
        m["status"] = "queued"
        m["error"] = None
        s["events"][m["id"]] = event
        self.pool.submit(self._work, s, m, event, action)

    def _check_capacity(self, s, needed=1):
        if self._active(s) >= 2:
            raise AppError("Two messages are already processing. Wait or cancel one.", 429)
        active = sum(self._active(x) for x in self.sessions.values())
        if active >= 12:
            raise AppError("SignDesk is busy. Please try again shortly.", 503)
        if self.calls + needed > self.max_calls:
            raise AppError("This demo has reached its Sign-Speak usage limit. Typed messages still work.", 429, "usage_limit")

    def _work(self, s, m, event, action):
        def progress(status):
            with self.lock:
                if status == "cleanup_warning":
                    m["cleanup_warning"] = True
                elif not event.is_set():
                    m["status"] = status

        def on_job(job_id):
            with self.lock:
                m["remote_id"] = job_id

        try:
            if event.is_set():
                raise Canceled()
            result = action(progress, on_job, event)
            with self.lock:
                if event.is_set():
                    m["status"] = "canceled"
                else:
                    m.update(result)
                    m["status"] = "completed"
        except Canceled:
            with self.lock:
                m["status"] = "canceled"
        except (APIError, AppError) as e:
            with self.lock:
                m["status"] = "canceled" if event.is_set() else "failed"
                if not event.is_set():
                    m["error"] = {"message": e.message, "code": e.code,
                                  "request_id": getattr(e, "request_id", None)}
        except Exception:
            with self.lock:
                m["status"] = "canceled" if event.is_set() else "failed"
                if not event.is_set():
                    m["error"] = {"message": "Something went wrong while processing this message.", "code": "internal_error"}
        finally:
            with self.lock:
                # Remove the event once the worker has finished.
                s["events"].pop(m["id"], None)

    def recognize(self, s, data, mime, kind="asl", model="iris.5.glance", consent=False):
        if not consent:
            raise AppError("Consent is required before sending a recording to Sign-Speak.")
        if kind not in {"asl", "speech"}:
            raise AppError("Unknown recording type.")
        if model not in RECOGNITION_MODELS:
            raise AppError("Unknown recognition model.")
        validate_media(data, mime, kind)
        with self.lock:
            return self._recognize(s, data, mime, kind, model, None)

    def sample(self, s, sample_id):
        if self.config.mode != "demo":
            raise AppError("Sample messages are available only in demo mode.", 409)
        with self.lock:
            self._ensure_open(s)
            sample = next((x for x in CONTEXTS[s["context"]]["samples"] if x["id"] == sample_id), None)
            if not sample:
                raise AppError("Unknown sample.")
            return self._recognize(s, b"", "", "asl", "iris.5.glance", sample["text"])

    def _recognize(self, s, data, mime, kind, model, sample):
        self._ensure_open(s)
        self._check_capacity(s)
        m = self._add(s, "visitor" if kind == "asl" else "staff", kind)
        context = s["context"]
        def action(progress, on_job, event):
            self.charge()
            result = self.client.recognize(data, mime, kind=kind, model=model,
                                           hint=CONTEXTS[context]["hint"], cancel=event,
                                           progress=progress, on_job=on_job, sample=sample)
            if kind == "speech":
                result["draft"] = True
            return result
        self._start(s, m, action)
        return m["id"]

    def _avatar(self, avatar):
        if avatar in (None, ""):
            return None
        if not isinstance(avatar, str):
            raise AppError("Choose a valid avatar.")
        if avatar not in {a["id"] for a in self.avatars()}:
            raise AppError("Choose an available avatar.")
        return avatar

    def _generate(self, s, m, avatar=None):
        m["avatar"] = avatar
        m["draft"] = False
        text = m["text"]
        def action(progress, on_job, event):
            self.charge()
            result = self.client.generate(text, avatar=avatar, cancel=event, progress=progress, on_job=on_job)
            result["sign_completed"] = True
            return result
        self._start(s, m, action)

    def compose(self, s, body):
        role = body.get("role")
        if role not in {"visitor", "staff"}:
            raise AppError("Choose visitor or staff.")
        text = text_value(body.get("text"))
        sign = body.get("sign", role == "staff")
        if not isinstance(sign, bool):
            raise AppError("Invalid signing option.")
        avatar = self._avatar(body.get("avatar")) if sign else None
        with self.lock:
            self._ensure_open(s)
            if sign:
                self._check_capacity(s)
            m = self._add(s, role, "typed", text)
            if sign:
                self._generate(s, m, avatar)
            return m["id"]

    def urgent(self, s, phrase):
        if not isinstance(phrase, str) or phrase not in URGENT:
            raise AppError("Unknown urgent phrase.")
        p = URGENT[phrase]
        with self.lock:
            self._ensure_open(s)
            # Urgent text must remain available even if the API or quota is unavailable.
            if len(s["messages"]) >= 100:
                raise AppError("This conversation has reached its limit. Get help directly from staff.", 429)
            m = {
                "id": secrets.token_hex(12), "role": p["role"], "source": "urgent", "text": p["text"],
                "status": "completed", "created_at": datetime.now(timezone.utc).isoformat(),
                "mode": self.config.mode, "confirmed": True, "urgent": phrase != "repeat",
                "error": None, "has_video": False,
            }
            s["messages"].append(m)
            return m["id"]

    def sign_existing(self, s, mid, body):
        avatar = self._avatar(body.get("avatar"))
        with self.lock:
            self._ensure_open(s)
            m = self.find(s, mid)
            if m["status"] in PENDING or mid in s["events"]:
                raise AppError("The previous request is still finishing. Try signing again in a moment.", 409)
            if m["status"] == "completed" and m.get("generated"):
                raise AppError("This message already has a signing result.", 409)
            text = text_value(body.get("text", m["text"]))
            if m["role"] == "visitor" and m["source"] != "urgent":
                raise AppError("Only staff replies and urgent phrases can be converted to ASL.")
            if m.get("sign_completed"):
                raise AppError("This message already has a signing result.", 409)
            if m["role"] == "staff" and m["source"] == "speech" and not m.get("draft") and not m["text"]:
                raise AppError("There is no transcribed message to send.")
            self._check_capacity(s)
            m["text"] = text
            m["confirmed"] = True
            self._generate(s, m, avatar)
            return mid

    def update(self, s, mid, body):
        with self.lock:
            self._ensure_open(s)
            m = self.find(s, mid)
            if m["status"] != "completed":
                raise AppError("Only completed messages can be confirmed.", 409)
            action = body.get("action", "confirm")
            if action == "understood":
                m["understood"] = True
            elif action == "confirm":
                if m["role"] != "visitor":
                    raise AppError("Only visitor messages can be corrected here.")
                text = text_value(body.get("text", m["text"]), 4000)
                if text != m["text"]:
                    m.setdefault("original_text", m["text"])
                    m["text"] = text
                    m.pop("_audio", None)
                m["confirmed"] = True
            else:
                raise AppError("Unknown message action.")
            return mid

    def cancel(self, s, mid):
        with self.lock:
            self._ensure_open(s)
            m = self.find(s, mid)
            event = s["events"].get(mid)
            if m["status"] not in PENDING or event is None:
                raise AppError("This message is not processing.", 409)
            event.set()
            m["status"] = "canceled"
            return mid

    def speech(self, s, mid):
        with self.lock:
            self._ensure_open(s)
            m = self.find(s, mid)
            if m["role"] != "visitor" or m["status"] != "completed" or not m["confirmed"]:
                raise AppError("Confirm the visitor's message before playing it aloud.", 409)
            if self.config.mode == "demo":
                return None
            if m.get("_audio"):
                return m["_audio"]
            key = m["id"]
            if key in self.speech_busy:
                raise AppError("Audio is already being prepared.", 429)
            self._check_capacity(s)
            self.charge()
            self.speech_busy.add(key)
            m["speaking"] = True
            text = m["text"]
        try:
            audio = self.client.speak(text)
            with self.lock:
                self._ensure_open(s)
                if m["text"] == text:
                    m["_audio"] = audio
                    # Keep memory bounded: retain audio for at most three messages.
                    cached = [x for x in s["messages"] if x.get("_audio")]
                    for old in cached[:-3]:
                        old.pop("_audio", None)
                return audio
        finally:
            with self.lock:
                self.speech_busy.discard(key)
                m.pop("speaking", None)

    def export(self, s, fmt="txt"):
        snap = self.snapshot(s)
        lines = ["SignDesk conversation", "Wood Between Studio",
                 f"Setting: {CONTEXTS[snap['context']]['name']}",
                 f"Mode: {'DEMO - simulated translations and signing' if snap['mode'] == 'demo' else 'Live Sign-Speak API'}", ""]
        for m in snap["messages"]:
            who = "Visitor" if m["role"] == "visitor" else "Staff"
            tags = []
            if m["urgent"]:
                tags.append("URGENT")
            if m.get("draft"):
                tags.append("unsent draft")
            elif m["source"] == "asl" and m["status"] == "completed" and not m["confirmed"]:
                tags.append("not confirmed by visitor")
            if m.get("understood"):
                tags.append("understood")
            if m["status"] != "completed":
                tags.append(m["status"])
            suffix = f" ({', '.join(tags)})" if tags else ""
            lines.append(f"[{m['created_at']}] {who}{suffix}: {m['text'] or '(no text)'}")
        if fmt == "json":
            return json.dumps(snap, indent=2, ensure_ascii=False).encode(), "application/json; charset=utf-8"
        return ("\n".join(lines) + "\n").encode(), "text/plain; charset=utf-8"

    def close(self):
        self.stopped.set()
        with self.lock:
            for sid in list(self.sessions):
                self._delete(sid)
        self.pool.shutdown(wait=True, cancel_futures=False)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, app):
        self.app = app
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    server_version = "SignDesk"
    sys_version = ""
    protocol_version = "HTTP/1.0"

    def setup(self):
        super().setup()
        self.connection.settimeout(30)

    def log_message(self, fmt, *args):
        # Do not record conversation content, cookies, or query strings.
        pass

    def send(self, status, body=b"", ctype="application/json; charset=utf-8", headers=None):
        if not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Permissions-Policy", "camera=(self), microphone=(self), geolocation=()")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                         "media-src 'self' blob: https:; connect-src 'self'; object-src 'none'; "
                         "base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def cookie_header(self, sid, clear=False):
        app = self.server.app
        secure = app.secure_cookie or app.public_origin.startswith("https://")
        value = "" if clear else sid
        return ("sd_session=" + value + "; Path=/; HttpOnly; SameSite=Strict"
                + ("; Max-Age=0" if clear else "")
                + ("; Secure" if secure else ""))

    def sid(self):
        try:
            c = SimpleCookie()
            c.load(self.headers.get("Cookie", ""))
            item = c.get("sd_session")
            return item.value if item else None
        except CookieError:
            return None

    def session(self):
        app = self.server.app
        app.expire()
        sid = self.sid()
        with app.lock:
            s = app.sessions.get(sid)
            if s is None:
                raise AppError("This conversation has ended. Start a new one.", 410, "session_ended")
            return s

    def body(self, maximum):
        if self.headers.get("Transfer-Encoding"):
            raise AppError("Chunked request bodies are not supported.", 411)
        lengths = self.headers.get_all("Content-Length") or []
        if len(lengths) != 1:
            raise AppError("A Content-Length header is required.", 411)
        try:
            n = int(lengths[0])
        except ValueError:
            raise AppError("Invalid Content-Length.") from None
        if n < 0:
            raise AppError("Invalid Content-Length.")
        if n > maximum:
            raise AppError("The request is too large.", 413)
        data = self.rfile.read(n)
        if len(data) != n:
            raise AppError("The request ended before all data arrived.")
        return data

    def mime(self):
        return self.headers.get("Content-Type", "").split(";")[0].strip().lower()

    def json_body(self):
        if self.mime() != "application/json":
            raise AppError("Expected application/json.", 415)
        try:
            value = json.loads(self.body(MAX_JSON))
        except (ValueError, UnicodeDecodeError):
            raise AppError("Invalid JSON.") from None
        if not isinstance(value, dict):
            raise AppError("Expected a JSON object.")
        return value

    def check_write(self):
        if self.headers.get("X-SignDesk") != "1":
            raise AppError("Missing request protection header.", 403)
        origin = self.headers.get("Origin")
        if origin:
            app = self.server.app
            try:
                parsed = urlsplit(origin)
            except ValueError:
                raise AppError("Invalid origin.", 403) from None
            expected = {self.headers.get("Host", "")}
            same = parsed.scheme in {"http", "https"} and parsed.netloc in expected and not parsed.path and not parsed.query
            if not same and origin != app.public_origin:
                raise AppError("Cross-origin request refused.", 403)

    def do_GET(self):
        self.dispatch()

    def do_HEAD(self):
        self.dispatch()

    def do_POST(self):
        self.dispatch()

    def do_DELETE(self):
        self.dispatch()

    def dispatch(self):
        try:
            self.route()
        except AppError as e:
            self.safe_error(e.status, e.message, e.code)
        except APIError as e:
            self.safe_error(502 if e.status >= 500 or e.status in {401, 403} else e.status,
                            e.message, e.code)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            self.safe_error(500, "Internal server error.", "internal_error")

    def safe_error(self, status, message, code):
        try:
            self.send(status, {"error": {"message": message, "code": code}})
        except (BrokenPipeError, ConnectionResetError):
            pass

    def route(self):
        app = self.server.app
        url = urlsplit(self.path)
        path = url.path
        q = parse_qs(url.query)
        method = "GET" if self.command == "HEAD" else self.command

        def arg(name, default=""):
            return q.get(name, [default])[0]

        if method == "GET":
            if path in STATIC:
                name, ctype = STATIC[path]
                return self.send(200, (ROOT / "static" / name).read_bytes(), ctype)
            if path == "/healthz":
                return self.send(200, {"ok": True, "service": "signdesk", "mode": app.config.mode})
            if path == "/api/config":
                return self.send(200, {"mode": app.config.mode, "contexts": CONTEXTS, "urgent": URGENT,
                                       "models": list(RECOGNITION_MODELS), "max_upload_bytes": MAX_MEDIA})
            if path == "/api/avatars":
                self.session()
                return self.send(200, {"data": app.avatars()})
            if path == "/api/session":
                return self.send(200, app.snapshot(self.session()))
            if path == "/api/session/export":
                fmt = arg("format", "txt")
                if fmt not in {"txt", "json"}:
                    raise AppError("Choose txt or json.")
                data, ctype = app.export(self.session(), fmt)
                return self.send(200, data, ctype,
                                 {"Content-Disposition": f'attachment; filename="signdesk-conversation.{fmt}"'})
            match = re.fullmatch(r"/api/messages/([a-f0-9]{24})/video", path)
            if match:
                s = self.session()
                with app.lock:
                    m = app.find(s, match[1])
                    if not m.get("has_video") or m["status"] != "completed":
                        raise AppError("No signing video is available.", 404)
                    remote = m.get("remote_id")
                return self.send(302, b"", headers={"Location": app.client.video_url(remote)})
            raise AppError("Not found.", 404)

        self.check_write()
        if method == "POST" and path == "/api/session":
            body = self.json_body()
            context = body.get("context", "clinic")
            with app.lock:
                old = self.sid()
                # Validate before deleting an existing conversation.
                if not isinstance(context, str) or context not in CONTEXTS:
                    raise AppError("Choose clinic, school, or front desk.")
                if old in app.sessions and not body.get("replace", False):
                    return self.send(200, app.snapshot(app.sessions[old]))
                new_sid, s = app.new_session(context)
                if old:
                    app._delete(old)
                return self.send(201, app.snapshot(s), headers={"Set-Cookie": self.cookie_header(new_sid)})

        s = self.session()
        if method == "DELETE" and path == "/api/session":
            with app.lock:
                app._delete(self.sid())
            return self.send(200, {"deleted": True}, headers={"Set-Cookie": self.cookie_header("", clear=True)})

        if method == "POST":
            mid = None
            if path == "/api/recognize":
                # Check consent before accepting media.
                consent = arg("consent") == "yes"
                if not consent:
                    raise AppError("Consent is required before sending a recording to Sign-Speak.")
                kind = arg("kind", "asl")
                mid = app.recognize(s, self.body(MAX_MEDIA), self.mime(), kind=kind,
                                    model=arg("model", "iris.5.glance"), consent=consent)
            elif path == "/api/context":
                body = self.json_body()
                context = body.get("context")
                if not isinstance(context, str) or context not in CONTEXTS:
                    raise AppError("Choose clinic, school, or front desk.")
                with app.lock:
                    app._ensure_open(s)
                    s["context"] = context
            elif path == "/api/messages":
                mid = app.compose(s, self.json_body())
            elif path == "/api/demo":
                sample = self.json_body().get("sample")
                mid = app.sample(s, sample)
            elif path == "/api/urgent":
                mid = app.urgent(s, self.json_body().get("phrase"))
            else:
                match = re.fullmatch(r"/api/messages/([a-f0-9]{24})/(confirm|cancel|sign|speak|send-text)", path)
                if not match:
                    raise AppError("Not found.", 404)
                mid, action = match.groups()
                body = self.json_body()
                if action == "confirm":
                    app.update(s, mid, body)
                elif action == "cancel":
                    app.cancel(s, mid)
                elif action == "sign":
                    app.sign_existing(s, mid, body)
                elif action == "send-text":
                    with app.lock:
                        app._ensure_open(s)
                        m = app.find(s, mid)
                        if not m.get("draft") or m["status"] != "completed":
                            raise AppError("This message is not a completed speech draft.", 409)
                        m["text"] = text_value(body.get("text", m["text"]))
                        m["draft"] = False
                        m["confirmed"] = True
                elif action == "speak":
                    audio = app.speech(s, mid)
                    if audio is None:
                        return self.send(200, {"demo": True,
                                               "message": "Demo mode: spoken audio is generated only with a live API key."})
                    return self.send(200, audio, "audio/mpeg")
            snap = app.snapshot(s)
            snap["message_id"] = mid
            return self.send(202, snap)
        raise AppError("Not found.", 404)


def main():
    parser = argparse.ArgumentParser(description="Run SignDesk by Wood Between Studio")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8080")))
    parser.add_argument("--demo", action="store_true", help="Force offline demo mode")
    args = parser.parse_args()
    env = dict(os.environ)
    if args.demo:
        env["SIGNDESK_MODE"] = "demo"
    try:
        app = App(Config.from_env(env))
    except ValueError as e:
        parser.error(str(e))
    server = Server((args.host, args.port), app)
    print(f"SignDesk ({app.config.mode}) listening on http://{args.host}:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        app.close()


if __name__ == "__main__":
    main()
