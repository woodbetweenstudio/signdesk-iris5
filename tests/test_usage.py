from datetime import datetime, timedelta, timezone

import pytest

from check_live import main
from conftest import KEY


def test_usage_defaults_to_seven_days_unix(upstream, monkeypatch):
    monkeypatch.setattr("signdesk.client.time.time", lambda: 1798500000)
    assert upstream.client.usage()["object"] == "usage_report"
    assert upstream.calls[-1]["path"] == f"/usage?start_time={1798500000 - 7 * 86400}"


def test_usage_converts_aware_datetime(upstream):
    start = datetime(2026, 12, 29, tzinfo=timezone.utc)
    upstream.client.usage(start, start + timedelta(hours=1))
    stamp = int(start.timestamp())
    assert upstream.calls[-1]["path"] == f"/usage?start_time={stamp}&end_time={stamp + 3600}"


@pytest.mark.parametrize("value", ["2026-12-29T00:00:00Z", datetime(2026, 12, 29), True])
def test_usage_rejects_invalid_timestamp(upstream, value):
    with pytest.raises(ValueError):
        upstream.client.usage(value)
    assert upstream.calls == []


def test_check_live_readonly(upstream, monkeypatch, capsys):
    monkeypatch.setenv("SIGN_SPEAK_API_KEY", KEY)
    monkeypatch.setattr("sys.argv", ["check_live.py"])
    assert main() == 0
    out = capsys.readouterr().out
    assert "Usage endpoint: OK" in out and "Live check passed." in out
    assert KEY not in out
    assert all(c["method"] == "GET" for c in upstream.calls)
