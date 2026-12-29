import threading

import pytest

from conftest import KEY, VIDEO, wait_for
from signdesk.client import APIError, Canceled, Config, safe_media_url, segment


@pytest.mark.parametrize("env,mode", [
    ({}, "demo"),
    ({"SIGN_SPEAK_API_KEY": KEY}, "live"),
    ({"SIGN_SPEAK_API_KEY": KEY, "SIGNDESK_MODE": "demo"}, "demo"),
    ({"SIGN_SPEAK_API_KEY": KEY, "SIGNDESK_MODE": "live"}, "live"),
])
def test_config(env, mode):
    c = Config.from_env(env)
    assert c.mode == mode
    if mode == "demo":
        assert c.api_key == ""


@pytest.mark.parametrize("env", [
    {"SIGNDESK_MODE": "live"}, {"SIGNDESK_MODE": "invalid"},
    {"SIGN_SPEAK_API_KEY": "s8k_pk_public"}, {"SIGN_SPEAK_API_KEY": "s8k_admin_admin"},
    {"SIGN_SPEAK_API_KEY": "s8k_sk_"}, {"SIGN_SPEAK_API_KEY": "s8k_sk_bad\nkey"},
])
def test_bad_config(env):
    with pytest.raises(ValueError):
        Config.from_env(env)


def recognize(c, **kw):
    return c.recognize(VIDEO, "video/mp4", cancel=threading.Event(), progress=lambda _: None, **kw)


def test_upload_order_and_translation_contract(upstream):
    result = recognize(upstream.client, model="iris.5.view", hint="Clinic visit")
    assert result["text"] == "Hello, I am here to check in."
    upload = upstream.calls[0]
    raw = upload["body"]
    assert raw.index(b'name="purpose"') < raw.index(b'name="file"')
    assert b"\r\n\r\ninput\r\n" in raw and VIDEO in raw
    job = next(c for c in upstream.calls if c["method"] == "POST" and c["path"] == "/sign/translations")
    assert job["body"] == {"model": "iris.5.view", "input": {"file_id": "file_1"},
                           "response_format": "json", "hint": "Clinic visit"}
    assert job["headers"]["Idempotency-Key"]


def test_retry_uses_same_idempotency_key(upstream):
    err = (503, {"error": {"code": "overloaded", "message": "Busy"}}, {"Retry-After": "0"})
    upstream.errors["/sign/translations"] = [err, err]
    assert recognize(upstream.client)["text"]
    jobs = [c for c in upstream.calls if c["path"] == "/sign/translations"]
    assert len(jobs) == 3
    assert len({c["headers"]["Idempotency-Key"] for c in jobs}) == 1


@pytest.mark.parametrize("status,code,attempts", [
    (401, "invalid_api_key", 1), (402, "insufficient_credits", 1),
    (429, "quota_exceeded", 1), (400, "invalid_parameter", 1),
    (429, "rate_limited", 3), (500, "internal_error", 3),
])
def test_error_handling(upstream, status, code, attempts):
    upstream.errors["/models"] = [
        (status, {"error": {"code": code, "message": "Problem " + KEY}, "request_id": "req_1"}, {})
        for _ in range(attempts)
    ]
    with pytest.raises(APIError) as e:
        upstream.client.models()
    assert e.value.code == code
    assert KEY not in e.value.message
    assert e.value.request_id == "req_1"
    assert len(upstream.calls) == attempts


def test_non_idempotent_speech_not_retried(upstream):
    upstream.errors["/audio/speech"] = [(503, {"error": {"code": "overloaded", "message": "Busy"}}, {})]
    with pytest.raises(APIError):
        upstream.client.speak("Hello")
    assert len(upstream.calls) == 1


def test_long_retry_after_returns_error(upstream):
    upstream.errors["/models"] = [(429, {"error": {"code": "rate_limited", "message": "Wait"}}, {"Retry-After": "60"})]
    with pytest.raises(APIError):
        upstream.client.models()
    assert len(upstream.calls) == 1


def test_redirect_not_followed(upstream):
    upstream.errors["/models"] = [(302, {}, {"Location": "https://example.com/steal"})]
    with pytest.raises(APIError):
        upstream.client.models()
    assert len(upstream.calls) == 1


def test_generation_defaults_and_timeout(upstream):
    c = upstream.client
    ids = []
    result = c.generate("Hello", cancel=threading.Event(), progress=lambda _: None, on_job=ids.append)
    assert result["has_video"] and ids == ["slggen_1"]
    body = next(c["body"] for c in upstream.calls if c["path"] == "/sign/generations")
    assert body == {"model": "slg.3.md", "input": {"text": "Hello"}, "size": "720p"}
    upstream.hold = True
    c.job_timeout = 0
    with pytest.raises(APIError) as e:
        c.generate("Hello again", cancel=threading.Event(), progress=lambda _: None)
    assert e.value.code == "timeout"
    assert any(c["path"].endswith("/cancel") for c in upstream.calls)


def test_canceled_before_job_creation(upstream):
    event = threading.Event()
    event.set()
    with pytest.raises(Canceled):
        upstream.client.generate("Hello", cancel=event, progress=lambda _: None)
    assert not upstream.calls


@pytest.mark.parametrize("url", [None, "http://example.com/a", "javascript:alert(1)",
                                 "https://user:pass@example.com/a", "https://example.com:9999/a"])
def test_unsafe_media_urls(url):
    with pytest.raises(APIError):
        safe_media_url(url)


@pytest.mark.parametrize("value", [None, "../files", "a/b", "", "a?b=c"])
def test_invalid_resource_ids(value):
    with pytest.raises(APIError):
        segment(value)
