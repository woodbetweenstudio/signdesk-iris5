"""Server-side client for the documented Sign-Speak v1 API."""
from __future__ import annotations

import json
import os
import random
import re
from datetime import datetime
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass

BASE_URL = "https://api.sign-speak.com/v1"
RECOGNITION_MODELS = ("iris.5.glimpse", "iris.5.glance", "iris.5.view", "iris.5.gaze")
GENERATION_MODEL = "slg.3.md"
TRANSCRIPTION_MODEL = "asr.1"
JOB_PATHS = {
    "asl": "/sign/translations",
    "speech": "/audio/transcriptions",
    "sign": "/sign/generations",
}
TERMINAL = {"completed", "failed", "canceled"}


class APIError(Exception):
    def __init__(self, message, code="api_error", status=502, request_id=None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status
        self.request_id = request_id


class Canceled(Exception):
    pass


@dataclass
class Config:
    mode: str
    api_key: str = ""

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        key = env.get("SIGN_SPEAK_API_KEY", "").strip()
        mode = env.get("SIGNDESK_MODE", "auto").strip().lower()
        if mode not in {"auto", "demo", "live"}:
            raise ValueError("SIGNDESK_MODE must be auto, demo, or live.")
        if mode == "auto":
            mode = "live" if key else "demo"
        if mode == "live":
            if not key:
                raise ValueError("Live mode requires SIGN_SPEAK_API_KEY.")
            if not key.startswith("s8k_sk_") or len(key) <= len("s8k_sk_"):
                raise ValueError("Live mode requires a Sign-Speak server secret key (s8k_sk_...).")
            if any(c.isspace() or not (33 <= ord(c) <= 126) for c in key):
                raise ValueError("SIGN_SPEAK_API_KEY contains invalid characters.")
        return cls(mode=mode, api_key=key if mode == "live" else "")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def segment(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", value):
        raise APIError("Sign-Speak returned or received an invalid resource identifier.", "invalid_response")
    return value


def safe_media_url(value):
    if not isinstance(value, str):
        raise APIError("Sign-Speak did not return a media URL.", "invalid_response")
    try:
        p = urllib.parse.urlsplit(value)
        valid = p.scheme == "https" and p.hostname and not p.username and not p.password and p.port in (None, 443)
    except ValueError:
        valid = False
    if not valid:
        raise APIError("Sign-Speak returned an invalid media URL.", "invalid_response")
    return value


class SignSpeakClient:
    mode = "live"

    def __init__(self, api_key, *, timeout=30, job_timeout=120, poll_interval=1.0, sleep=None):
        self._key = api_key
        self.timeout = timeout
        self.job_timeout = job_timeout
        self.poll_interval = poll_interval
        self.opener = urllib.request.build_opener(NoRedirect())
        self._sleep = sleep

    def _redact(self, value):
        text = str(value)
        if self._key:
            text = text.replace(self._key, "[redacted]")
        return text[:600]

    def request(self, method, path, body=None, *, raw=None, content_type=None,
                idempotent=False, binary=False, cancel=None, check_cancel=True):
        headers = {"Authorization": f"Bearer {self._key}", "User-Agent": "SignDesk/1.0 WoodBetweenStudio"}
        headers["Accept"] = "audio/mpeg" if binary else "application/json"
        data = raw
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            content_type = "application/json"
        if content_type:
            headers["Content-Type"] = content_type
        if idempotent:
            headers["Idempotency-Key"] = str(uuid.uuid4())

        retry_safe = method in {"GET", "DELETE"} or idempotent
        for attempt in range(3):
            if check_cancel and cancel is not None and cancel.is_set():
                raise Canceled()
            req = urllib.request.Request(BASE_URL + path, data=data, headers=headers, method=method)
            retry_after = None
            try:
                with self.opener.open(req, timeout=self.timeout) as resp:
                    payload = resp.read(20 * 1024 * 1024 + 1)
                    if len(payload) > 20 * 1024 * 1024:
                        raise APIError("Sign-Speak response was too large.", "invalid_response")
                    if binary:
                        ctype = resp.headers.get("Content-Type", "").split(";")[0].strip().lower()
                        if ctype not in {"audio/mpeg", "audio/mp3", "application/octet-stream"} or not payload:
                            raise APIError("Sign-Speak did not return MP3 audio.", "invalid_response")
                        return payload
                    if not payload:
                        return {}
                    try:
                        result = json.loads(payload)
                    except (ValueError, UnicodeDecodeError):
                        raise APIError("Sign-Speak returned invalid JSON.", "invalid_response") from None
                    if not isinstance(result, dict):
                        raise APIError("Sign-Speak returned an unexpected response.", "invalid_response")
                    return result
            except urllib.error.HTTPError as e:
                code = "http_error"
                message = f"Sign-Speak returned HTTP {e.code}."
                request_id = e.headers.get("request-id") if e.headers else None
                try:
                    detail = json.loads(e.read(65536))
                    if isinstance(detail, dict):
                        err = detail.get("error") or {}
                        if isinstance(err, dict):
                            code = self._redact(err.get("code") or code)
                            message = self._redact(err.get("message") or message)
                        request_id = detail.get("request_id") or request_id
                except (ValueError, UnicodeDecodeError, OSError):
                    pass
                finally:
                    e.close()
                if e.headers:
                    retry_after = e.headers.get("Retry-After")
                if e.code == 401:
                    message = "Sign-Speak rejected the API key. Check the server configuration."
                elif e.code == 402 and code == "insufficient_credits":
                    message = "Sign-Speak API credits are used up. You can continue with typed messages."
                retriable = e.code in {500, 503} or (e.code == 429 and code == "rate_limited")
                if e.code == 429 and code == "rate_limited" and not retry_safe and method == "POST":
                    # A rate-limited request was rejected before processing.
                    retriable = True
                    allowed = True
                else:
                    allowed = retry_safe
                error = APIError(message, code, e.code, self._redact(request_id) if request_id else None)
                if not (retriable and allowed) or attempt == 2:
                    raise error from None
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
                error = APIError("Could not reach Sign-Speak. Please try again.", "network_error", 502)
                if not retry_safe or attempt == 2:
                    raise error from None

            delay = 0.5 * (2 ** attempt) + random.random() * 0.1
            if retry_after:
                try:
                    requested = float(retry_after)
                except ValueError:
                    requested = delay
                if requested > 10:
                    raise error
                delay = max(delay, requested)
            if cancel is not None and check_cancel:
                if cancel.wait(delay):
                    raise Canceled()
            elif self._sleep:
                self._sleep(delay)
            else:
                time.sleep(delay)
        raise APIError("Sign-Speak request failed.")

    def models(self):
        return self.request("GET", "/models")

    def avatars(self):
        data = self.request("GET", "/avatars").get("data")
        if not isinstance(data, list):
            raise APIError("Sign-Speak returned an invalid avatar list.", "invalid_response")
        return [{"id": a["id"], "name": str(a.get("name") or a["id"])}
                for a in data if isinstance(a, dict) and isinstance(a.get("id"), str)]

    def usage(self, start_time=None, end_time=None):
        # The live API requires Unix timestamps in seconds and rejects ISO-8601 strings.
        if start_time is None:
            start_time = int(time.time()) - 7 * 24 * 60 * 60

        def unix(value):
            if isinstance(value, datetime):
                if value.tzinfo is None:
                    raise ValueError("Usage timestamps must include a time zone.")
                return int(value.timestamp())
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError("Usage timestamps must be Unix seconds or aware datetimes.")
            return int(value)

        params = {"start_time": unix(start_time)}
        if end_time is not None:
            params["end_time"] = unix(end_time)
        return self.request("GET", "/usage?" + urllib.parse.urlencode(params))

    def upload(self, data, mime, cancel=None):
        boundary = "----SignDesk" + uuid.uuid4().hex
        ext = {
            "video/mp4": "mp4", "video/webm": "webm", "video/quicktime": "mov",
            "audio/webm": "webm", "audio/mp4": "m4a", "audio/mpeg": "mp3",
            "audio/wav": "wav", "audio/ogg": "ogg",
        }.get(mime, "bin")
        # The API requires the purpose part before the file part.
        head = (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"purpose\"\r\n\r\ninput\r\n"
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"recording.{ext}\"\r\n"
            f"Content-Type: {mime}\r\n\r\n"
        ).encode()
        body = head + data + f"\r\n--{boundary}--\r\n".encode()
        return self.request("POST", "/files", raw=body,
                            content_type=f"multipart/form-data; boundary={boundary}", cancel=cancel)

    def _wait(self, cancel):
        if cancel is not None:
            if cancel.wait(self.poll_interval):
                raise Canceled()
        else:
            time.sleep(self.poll_interval)

    def cancel_remote(self, kind, job_id):
        try:
            self.request("POST", f"{JOB_PATHS[kind]}/{segment(job_id)}/cancel", check_cancel=False)
        except APIError as e:
            if e.code != "not_cancelable" and e.status != 404:
                raise

    def delete_file(self, file_id):
        try:
            self.request("DELETE", f"/files/{segment(file_id)}", check_cancel=False)
        except APIError as e:
            if e.status != 404:
                raise

    def _run_job(self, kind, body, cancel, progress, on_job=None):
        if cancel.is_set():
            raise Canceled()
        path = JOB_PATHS[kind]
        job = self.request("POST", path, body, idempotent=True, cancel=cancel)
        job_id = segment(job.get("id"))
        if on_job:
            on_job(job_id)
        terminal = False
        deadline = time.monotonic() + self.job_timeout
        delay = self.poll_interval
        try:
            while True:
                status = job.get("status")
                if cancel.is_set():
                    raise Canceled()
                if status == "completed":
                    terminal = True
                    return job
                if status == "failed":
                    terminal = True
                    err = job.get("error") or {}
                    if not isinstance(err, dict):
                        err = {}
                    raise APIError(self._redact(err.get("message") or "Sign-Speak could not process this message."),
                                   self._redact(err.get("code") or "processing_failed"))
                if status == "canceled":
                    terminal = True
                    raise Canceled()
                if status not in {"queued", "in_progress"}:
                    raise APIError("Sign-Speak returned an unknown job status.", "invalid_response")
                progress(status)
                if time.monotonic() >= deadline:
                    raise APIError("Sign-Speak took too long to respond. Try a shorter message.", "timeout", 504)
                if cancel.wait(delay):
                    raise Canceled()
                job = self.request("GET", f"{path}/{job_id}", cancel=cancel)
                delay = min(delay * 1.3, max(self.poll_interval, 3.0)) if self.poll_interval else 0
        except Exception:
            if not terminal and job.get("status") not in TERMINAL:
                try:
                    self.cancel_remote(kind, job_id)
                except APIError:
                    pass
            raise

    def recognize(self, data, mime, *, kind="asl", model="iris.5.glance", hint="",
                  cancel, progress, on_job=None, sample=None):
        progress("uploading")
        uploaded = self.upload(data, mime, cancel=cancel)
        file_id = segment(uploaded.get("id"))
        cleanup_warning = False
        try:
            deadline = time.monotonic() + self.job_timeout
            f = uploaded
            while True:
                if cancel.is_set():
                    raise Canceled()
                status = f.get("status")
                if status == "ready":
                    break
                if status == "rejected":
                    err = f.get("error") or {}
                    msg = err.get("message") if isinstance(err, dict) else None
                    raise APIError(self._redact(msg or "Sign-Speak rejected this recording."), "unsupported_media", 422)
                if status != "processing":
                    raise APIError("Sign-Speak returned an unknown file status.", "invalid_response")
                progress("processing_file")
                if time.monotonic() >= deadline:
                    raise APIError("Sign-Speak took too long to process the upload.", "timeout", 504)
                duration = f.get("duration_sec")
                if isinstance(duration, (int, float)) and duration > 120:
                    raise APIError("Use a recording of 2 minutes or less.", "media_too_long", 422)
                self._wait(cancel)
                f = self.request("GET", f"/files/{file_id}", cancel=cancel)
            duration = f.get("duration_sec")
            if isinstance(duration, (int, float)) and duration > 120:
                raise APIError("Use a recording of 2 minutes or less.", "media_too_long", 422)
            body = {"input": {"file_id": file_id}, "response_format": "json"}
            if kind == "asl":
                body["model"] = model
            else:
                body["model"] = TRANSCRIPTION_MODEL
                body["language"] = "en"
            if hint:
                body["hint"] = hint
            result = self._run_job(kind, body, cancel, progress, on_job)
            text = result.get("text")
            if not isinstance(text, str) or not text.strip():
                raise APIError("No message was recognized. Try again with your face and hands in frame, or type your message.",
                               "empty_result", 422)
            return {
                "text": text.strip(),
                "segments": result.get("segments") or [],
                "confidence": result.get("confidence"),
                "model": result.get("model"),
                "usage": result.get("usage"),
            }
        finally:
            try:
                self.delete_file(file_id)
            except APIError:
                progress("cleanup_warning")

    def generate(self, text, *, avatar=None, cancel, progress, on_job=None):
        body = {"model": GENERATION_MODEL, "input": {"text": text}, "size": "720p"}
        if avatar:
            body["avatar"] = avatar
            if avatar in {"v2-subject-1", "v2-subject-2", "v2-subject-3"}:
                body["background"] = "solid"
                body["background_color"] = "#EDF3EE"
        result = self._run_job("sign", body, cancel, progress, on_job)
        output = result.get("output")
        if not isinstance(output, dict):
            raise APIError("Sign-Speak completed the job without a signing video.", "invalid_response")
        safe_media_url(output.get("url"))
        return {
            "segments": result.get("segments") or [],
            "model": result.get("model"),
            "usage": result.get("usage"),
            "has_video": True,
        }

    def video_url(self, job_id):
        result = self.request("GET", f"/sign/generations/{segment(job_id)}")
        output = result.get("output")
        if not isinstance(output, dict):
            raise APIError("This signing video is no longer available.", "not_found", 404)
        return safe_media_url(output.get("url"))

    def speak(self, text, cancel=None):
        return self.request("POST", "/audio/speech",
                            {"input": text, "voice": "default-female", "language": "en"},
                            binary=True, cancel=cancel)
