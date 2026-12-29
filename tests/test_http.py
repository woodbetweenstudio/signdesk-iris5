import json
import threading
import time

import pytest

from conftest import AUDIO, KEY, VIDEO, Browser, wait_for
from signdesk.client import Config
from signdesk.mock import MockClient
from signdesk.server import App


def message(browser, response):
    assert response[0] == 202, response
    return browser.settled(response[1]["message_id"])


def upload(browser, kind="asl", data=None, mime=None, consent=True):
    data = data if data is not None else (VIDEO if kind == "asl" else AUDIO)
    mime = mime or ("video/mp4" if kind == "asl" else "audio/wav")
    return browser.call("POST", f"/api/recognize?kind={kind}&consent={'yes' if consent else 'no'}",
                        raw=data, headers={"Content-Type": mime})


@pytest.mark.parametrize("path,ctype", [
    ("/", "text/html"), ("/static/app.js", "text/javascript"),
    ("/static/style.css", "text/css"), ("/favicon.svg", "image/svg+xml"),
    ("/healthz", "application/json"), ("/api/config", "application/json"),
])
def test_public_pages(demo, path, ctype):
    _, b = demo
    status, data, headers = b.call("GET", path)
    assert status == 200
    assert headers["Content-Type"].startswith(ctype)
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert data


@pytest.mark.parametrize("path", ["/../app.py", "/static/../app.py", "/.env", "/signdesk/client.py", "/unknown"])
def test_private_files_not_served(demo, path):
    assert demo[1].call("GET", path)[0] == 404


def test_session_cookie_and_isolation(serve, demo):
    app, a = demo
    b = Browser.__new__(Browser)
    b.port, b.cookie = a.port, None
    status, _, h = b.post("/api/session", {"context": "school"})
    assert status == 201
    assert "HttpOnly" in h["Set-Cookie"] and "SameSite=Strict" in h["Set-Cookie"]
    m = message(a, a.post("/api/messages", {"role": "visitor", "text": "Private message"}))
    assert b.call("GET", "/api/session")[1]["messages"] == []
    assert b.post(f"/api/messages/{m['id']}/confirm")[0] == 404
    assert "Private message" not in b.call("GET", "/api/session/export")[1].decode()


@pytest.mark.parametrize("context", ["clinic", "school", "desk"])
def test_context_samples_and_full_conversation(demo, context):
    _, b = demo
    assert b.post("/api/context", {"context": context})[0] == 202
    m = message(b, b.post("/api/demo", {"sample": "checkin"}))
    cfg = b.call("GET", "/api/config")[1]
    assert m["text"] == cfg["contexts"][context]["samples"][0]["text"]
    assert not m["confirmed"] and m["mode"] == "demo"
    assert b.post(f"/api/messages/{m['id']}/speak")[0] == 409
    corrected = message(b, b.post(f"/api/messages/{m['id']}/confirm", {"text": "Please get an interpreter."}))
    assert corrected["confirmed"] and corrected["original_text"] == m["text"]
    reply = message(b, b.post("/api/messages", {"role": "staff", "text": "I will get an interpreter.",
                                               "avatar": "v2-subject-1"}))
    assert reply["status"] == "completed" and reply["sign_completed"]
    assert not reply["has_video"] and "Demo mode" in reply["demo_note"]
    assert b.post(f"/api/messages/{reply['id']}/confirm", {"action": "understood"})[0] == 202
    assert b.post(f"/api/messages/{reply['id']}/sign")[0] == 409
    txt = b.call("GET", "/api/session/export")[1].decode()
    assert "DEMO" in txt and "Please get an interpreter." in txt and "understood" in txt
    data = b.call("GET", "/api/session/export?format=json")[1]
    assert len(data["messages"]) == 2 and data["context"] == context


def test_existing_session_is_reused_and_replacement_clears(demo):
    app, b = demo
    message(b, b.post("/api/messages", {"role": "visitor", "text": "Hello"}))
    old = b.cookie
    assert len(b.post("/api/session", {"context": "school"})[1]["messages"]) == 1
    assert b.post("/api/session", {"context": "invalid", "replace": True})[0] == 400
    assert len(b.call("GET", "/api/session")[1]["messages"]) == 1
    status, data, _ = b.post("/api/session", {"context": "school", "replace": True})
    assert status == 201 and data["messages"] == [] and b.cookie != old
    assert len(app.sessions) == 1


def test_delete_session(demo):
    app, b = demo
    message(b, upload(b))
    assert b.call("DELETE", "/api/session")[0] == 200
    assert not app.sessions
    assert b.call("GET", "/api/session")[0] == 410


@pytest.mark.parametrize("headers", [
    {"X-SignDesk": ""}, {"Origin": "https://evil.example"},
])
def test_cross_site_writes_rejected(demo, headers):
    assert demo[1].post("/api/messages", {"role": "visitor", "text": "Hello"}, headers=headers)[0] == 403


@pytest.mark.parametrize("body", [
    [], {"role": "visitor", "text": ""}, {"role": "other", "text": "Hi"},
    {"role": "visitor", "text": 42}, {"role": "staff", "text": "x" * 1001},
    {"role": "staff", "text": "Hi", "sign": "yes"},
    {"role": "staff", "text": "Hi", "avatar": "unknown"},
    {"role": "visitor", "text": "bad\x00text"},
])
def test_invalid_messages(demo, body):
    assert demo[1].post("/api/messages", body)[0] == 400


def test_malformed_and_oversized_requests(demo):
    _, b = demo
    assert b.call("POST", "/api/messages", raw=b"{", headers={"Content-Type": "application/json"})[0] == 400
    assert b.call("POST", "/api/messages", raw=b"hi", headers={"Content-Type": "text/plain"})[0] == 415
    assert b.call("POST", "/api/messages", raw=b"", headers={
        "Content-Type": "application/json", "Content-Length": "999999"})[0] == 413


@pytest.mark.parametrize("kwargs,status", [
    ({"consent": False}, 400),
    ({"data": b""}, 400),
    ({"data": b"not a video"}, 415),
    ({"mime": "text/html"}, 415),
    ({"kind": "asl", "data": AUDIO, "mime": "audio/wav"}, 415),
    ({"kind": "unknown"}, 400),
])
def test_invalid_uploads(demo, kwargs, status):
    assert upload(demo[1], **kwargs)[0] == status


@pytest.mark.parametrize("phrase", ["help", "emergency", "interpreter", "repeat", "staff_help", "staff_evacuate"])
def test_urgent_phrases_work_without_api(serve, phrase):
    app, b = serve(max_calls=0)
    m = message(b, b.post("/api/urgent", {"phrase": phrase}))
    assert m["status"] == "completed" and m["text"]
    assert m["urgent"] == (phrase != "repeat")
    assert app.calls == 0
    assert b.post(f"/api/messages/{m['id']}/sign")[0] == 429


def test_urgent_reserve(demo):
    _, b = demo
    for i in range(80):
        assert b.post("/api/messages", {"role": "visitor", "text": f"Message {i}"})[0] == 202
    assert b.post("/api/messages", {"role": "visitor", "text": "Overflow"})[0] == 429
    assert b.post("/api/urgent", {"phrase": "help"})[0] == 202


class HeldMock(MockClient):
    def __init__(self):
        super().__init__(delay=3)
        self.started = threading.Event()

    def _step(self, cancel, progress):
        progress("in_progress")
        self.started.set()
        super()._step(cancel, progress)


def test_cancel_pending_message(serve):
    c = HeldMock()
    _, b = serve(c)
    r = b.post("/api/demo", {"sample": "checkin"})
    assert r[0] == 202
    assert c.started.wait(2)
    mid = r[1]["message_id"]
    assert b.post(f"/api/messages/{mid}/cancel")[0] == 202
    assert b.settled(mid)["status"] == "canceled"
    assert b.post(f"/api/messages/{mid}/cancel")[0] == 409


def test_session_expiry(demo):
    app, b = demo
    with app.lock:
        for s in app.sessions.values():
            s["touched"] = time.time() - app.ttl - 1
    assert b.call("GET", "/api/session")[0] == 410
    assert not app.sessions


def test_text_only_staff_reply(demo):
    app, b = demo
    m = message(b, b.post("/api/messages", {"role": "staff", "text": "Welcome", "sign": False}))
    assert m["status"] == "completed" and app.calls == 0
    signed = message(b, b.post(f"/api/messages/{m['id']}/sign"))
    assert signed["sign_completed"]


def test_live_round_trip(live):
    app, b, u = live
    m = message(b, upload(b))
    assert m["status"] == "completed", m
    assert m["model"].startswith("iris.5.glance")
    assert b.post("/api/demo", {"sample": "checkin"})[0] == 409
    assert b.post(f"/api/messages/{m['id']}/confirm")[0] == 202
    status, audio, headers = b.post(f"/api/messages/{m['id']}/speak")
    assert status == 200 and audio == b"ID3fake-mp3" and headers["Content-Type"] == "audio/mpeg"
    assert b.post(f"/api/messages/{m['id']}/speak")[1] == audio
    assert sum(c["path"] == "/audio/speech" for c in u.calls) == 1

    reply = message(b, b.post("/api/messages", {"role": "staff", "text": "Please wait here.",
                                               "avatar": "v2-subject-1"}))
    assert reply["has_video"] and reply["status"] == "completed"
    status, _, h = b.call("GET", f"/api/messages/{reply['id']}/video")
    assert status == 302 and h["Location"] == u.output_url
    exported = json.dumps(b.call("GET", "/api/session/export?format=json")[1])
    assert KEY not in exported and "_audio" not in exported
    assert all(c["headers"]["Authorization"] == "Bearer " + KEY for c in u.calls)
    assert ("DELETE", "/files/file_1") in [(c["method"], c["path"]) for c in u.calls]


@pytest.mark.parametrize("text_only", [False, True])
def test_staff_dictation_review(live, text_only):
    _, b, u = live
    draft = message(b, upload(b, kind="speech"))
    assert draft["draft"] and draft["role"] == "staff"
    assert not any(c["path"] == "/sign/generations" for c in u.calls)
    endpoint = "send-text" if text_only else "sign"
    sent = message(b, b.post(f"/api/messages/{draft['id']}/{endpoint}", {"text": "Please follow me."}))
    assert not sent["draft"] and sent["text"] == "Please follow me."
    assert sent["has_video"] == (not text_only)


@pytest.mark.parametrize("mode,expected", [
    ("reject", "Bad recording"), ("long", "2 minutes"), ("failed", "Processing failed"),
    ("empty", "No message was recognized"), ("credits", "credits are used up"),
])
def test_live_failures_do_not_fall_back_to_demo(live, mode, expected):
    _, b, u = live
    if mode == "reject":
        u.file_status = "rejected"
    elif mode == "long":
        u.duration = 121
    elif mode == "failed":
        u.job_status = "failed"
    elif mode == "empty":
        u.empty = True
    elif mode == "credits":
        u.errors["/sign/translations"] = [(402, {"error": {"code": "insufficient_credits", "message": "No credit"}}, {})]
    m = message(b, upload(b))
    assert m["status"] == "failed" and expected in m["error"]["message"]
    assert not m["text"]
    assert any(c["method"] == "DELETE" for c in u.calls)
    if mode in {"reject", "long"}:
        assert not any(c["path"] == "/sign/translations" for c in u.calls)


def test_live_cancel(live):
    _, b, u = live
    u.hold = True
    r = upload(b)
    mid = r[1]["message_id"]
    wait_for(lambda: any(c["method"] == "GET" and c["path"] == "/sign/translations/slrtx_1" for c in u.calls))
    assert b.post(f"/api/messages/{mid}/cancel")[0] == 202
    wait_for(lambda: any(c["method"] == "DELETE" for c in u.calls))
    assert any(c["path"].endswith("/cancel") for c in u.calls)
    assert b.settled(mid)["status"] == "canceled"


def test_cleanup_warning(live):
    _, b, u = live
    u.delete_fail = True
    m = message(b, upload(b))
    assert m["status"] == "completed" and m["cleanup_warning"]


def test_persistent_usage_limit(tmp_path, monkeypatch):
    path = tmp_path / "counter.json"
    monkeypatch.setenv("SIGNDESK_COUNTER_FILE", str(path))
    from signdesk.server import AppError
    a = App(Config("live", KEY), MockClient(delay=0), max_calls=1)
    a.charge()
    a.close()
    b = App(Config("live", KEY), MockClient(delay=0), max_calls=1)
    try:
        assert b.calls == 1
        with pytest.raises(AppError):
            b.charge()
    finally:
        b.close()
