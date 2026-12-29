import http.client
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from signdesk import client as client_module
from signdesk.client import Config, SignSpeakClient
from signdesk.mock import MockClient
from signdesk.server import App, Server, PENDING

VIDEO = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32
AUDIO = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 32
KEY = "s8k_sk_test_only_not_a_real_key"


def wait_for(fn, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = fn()
        if value:
            return value
        time.sleep(0.01)
    raise AssertionError("Timed out waiting for condition")


class Browser:
    def __init__(self, server):
        self.port = server.server_port
        self.cookie = None

    def call(self, method, path, body=None, *, raw=None, headers=None):
        h = {}
        if self.cookie:
            h["Cookie"] = self.cookie
        if method != "GET":
            h["X-SignDesk"] = "1"
        data = raw
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        h.update(headers or {})
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request(method, path, body=data, headers=h)
        r = conn.getresponse()
        payload = r.read()
        response_headers = dict(r.getheaders())
        if "Set-Cookie" in response_headers:
            self.cookie = response_headers["Set-Cookie"].split(";")[0]
        conn.close()
        if payload and "application/json" in response_headers.get("Content-Type", ""):
            payload = json.loads(payload)
        return r.status, payload, response_headers

    def post(self, path, body=None, **kw):
        return self.call("POST", path, {} if body is None and "raw" not in kw else body, **kw)

    def settled(self, mid=None):
        def check():
            status, data, _ = self.call("GET", "/api/session")
            assert status == 200, data
            ms = data["messages"]
            if mid:
                return next((m for m in ms if m["id"] == mid and m["status"] not in PENDING), None)
            if all(m["status"] not in PENDING for m in ms):
                return data
            return None
        return wait_for(check)


@pytest.fixture
def serve(monkeypatch):
    monkeypatch.delenv("SIGNDESK_COUNTER_FILE", raising=False)
    monkeypatch.delenv("SIGNDESK_PUBLIC_ORIGIN", raising=False)
    monkeypatch.delenv("SIGNDESK_SECURE_COOKIES", raising=False)
    opened = []

    def start(client=None, config=None, **kwargs):
        app = App(config or Config("demo"), client or MockClient(delay=0), **kwargs)
        server = Server(("127.0.0.1", 0), app)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        thread.start()
        opened.append((server, thread, app))
        browser = Browser(server)
        assert browser.post("/api/session", {"context": "clinic"})[0] == 201
        return app, browser

    yield start
    for server, thread, app in opened:
        for s in list(app.sessions.values()):
            for event in list(s["events"].values()):
                event.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        app.close()


@pytest.fixture
def demo(serve):
    return serve()


class Upstream:
    def __init__(self):
        self.calls = []
        self.errors = {}
        self.file_status = "ready"
        self.duration = 5
        self.job_status = "completed"
        self.hold = False
        self.empty = False
        self.output_url = "https://media.example.com/signed.mp4?signature=test"
        self.delete_fail = False
        self.lock = threading.Lock()

    def respond(self, method, path, body):
        if method == "GET" and (path == "/usage" or path.startswith("/usage?")):
            from urllib.parse import parse_qs, urlsplit
            query = parse_qs(urlsplit(path).query)
            start = (query.get("start_time") or [""])[0]
            if not start.isdigit():
                return 400, {"error": {"code": "invalid_parameter", "param": "start_time",
                                      "message": "start_time must be a Unix timestamp in seconds."}}, {}
            return 200, {"object": "usage_report", "data": [],
                         "quota": {"period": "rolling_30d", "input_seconds": {"limit_seconds": 36000.0, "used_seconds": 0.0}}}, {}
        with self.lock:
            if path in self.errors and self.errors[path]:
                queued = self.errors[path].pop(0)
                return queued
        if method == "POST" and path == "/files":
            return 201, {"id": "file_1", "status": "processing"}, {}
        if method == "GET" and path == "/files/file_1":
            return 200, {"id": "file_1", "status": self.file_status, "duration_sec": self.duration,
                         "error": {"message": "Bad recording"} if self.file_status == "rejected" else None}, {}
        if method == "DELETE" and path == "/files/file_1":
            if self.delete_fail:
                return 403, {"error": {"code": "forbidden", "message": "Cannot delete"}}, {}
            return 200, {}, {}
        if method == "GET" and path == "/avatars":
            return 200, {"data": [{"id": "v2-subject-1", "name": "Avatar 1"},
                                  {"id": "default-female", "name": "Default"}]}, {}
        if method == "GET" and path == "/models":
            return 200, {"data": [{"id": "iris.5.glance"}, {"id": "slg.3.md"}, {"id": "asr.1"}]}, {}
        if method == "GET" and path == "/usage":
            return 200, {"data": []}, {}
        if method == "POST" and path == "/audio/speech":
            return 200, b"ID3fake-mp3", {}
        routes = {
            "/sign/translations": ("slrtx_1", "iris.5.glance-test"),
            "/audio/transcriptions": ("asrtx_1", "asr.1"),
            "/sign/generations": ("slggen_1", "slg.3.md"),
        }
        for base, (jid, model) in routes.items():
            if method == "POST" and path == base:
                return 202, {"id": jid, "status": "queued", "model": model}, {}
            if method == "POST" and path == base + "/" + jid + "/cancel":
                return 200, {"id": jid, "status": "canceled"}, {}
            if method == "GET" and path == base + "/" + jid:
                status = "in_progress" if self.hold else self.job_status
                result = {"id": jid, "status": status, "model": model}
                if status == "completed":
                    if base == "/sign/generations":
                        result["output"] = {"file_id": "file_out", "url": self.output_url, "expires_at": 9999999999}
                    else:
                        result.update(text="" if self.empty else "Hello, I am here to check in.",
                                      confidence=0.82, segments=[{"id": "seg_1", "start": 0, "end": 2, "text": "Hello"}])
                    result["usage"] = {"input_seconds": 5}
                elif status == "failed":
                    result["error"] = {"code": "processing_failed", "message": "Processing failed"}
                return 200, result, {}
        return 404, {"error": {"code": "not_found", "message": "Unknown route"}}, {}


@pytest.fixture
def upstream(monkeypatch):
    state = Upstream()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def handle_request(self):
            n = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(n)
            ctype = self.headers.get("Content-Type", "")
            body = json.loads(raw) if ctype == "application/json" else raw
            path = self.path.removeprefix("/v1")
            state.calls.append({"method": self.command, "path": path, "body": body,
                                "headers": dict(self.headers)})
            code, result, extra = state.respond(self.command, path, body)
            binary = isinstance(result, bytes)
            payload = result if binary else json.dumps(result).encode()
            self.send_response(code)
            self.send_header("Content-Type", "audio/mpeg" if binary else "application/json")
            self.send_header("Content-Length", str(len(payload)))
            for k, v in extra.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(payload)

        do_GET = do_POST = do_DELETE = handle_request

    server = ThreadingHTTPServer(("127.0.0.1", 0), H)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
    thread.start()
    monkeypatch.setattr(client_module, "BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
    state.client = SignSpeakClient(KEY, poll_interval=.01, job_timeout=2, sleep=lambda _: None)
    yield state
    server.shutdown()
    server.server_close()
    thread.join(timeout=2)


@pytest.fixture
def live(serve, upstream):
    app, browser = serve(upstream.client, Config("live", KEY))
    return app, browser, upstream
