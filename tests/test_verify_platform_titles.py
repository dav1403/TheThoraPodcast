"""Spotify branch of scripts/verify_platform_titles.py with simulated responses
(no network, no sleeping, no credentials)."""
import importlib
import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
v = importlib.import_module("verify_platform_titles")


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def ok(obj):
    return Resp(json.dumps(obj).encode())


def http_err(code, headers=None, body=b"{}"):
    return urllib.error.HTTPError("http://x", code, "err", headers or {}, io.BytesIO(body))


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(v, "_sleep", lambda s: None)
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "cid-secret-value")
    monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "csecret-value")


def script(monkeypatch, steps):
    """steps: list of objects/exceptions returned by successive urlopen calls."""
    calls = []

    def fake(req, timeout=0):
        calls.append(req)
        s = steps.pop(0)
        if isinstance(s, Exception):
            raise s
        return s

    monkeypatch.setattr(v, "_urlopen", fake)
    return calls


def entry(vid, title, pub, dur=1800):
    return {"video_id": vid, "title": title, "published": pub, "duration_secs": dur}


def sp_item(name, date, dur_ms=1800000):
    return {"name": name, "release_date": date, "duration_ms": dur_ms}


def test_show_id_parsing():
    assert v.spotify_show_id({"platforms": {"spotify": "https://open.spotify.com/show/73oeuWnUdL47um1Xkem2uH?si=x"}}) == "73oeuWnUdL47um1Xkem2uH"
    assert v.spotify_show_id({"platforms": {}}) is None


def test_token_ok_and_secret_not_in_token_call_url(monkeypatch):
    calls = script(monkeypatch, [ok({"access_token": "tok"})])
    assert v.spotify_token() == "tok"
    assert "cid-secret-value" not in calls[0].full_url


def test_token_rejected_is_auth_error(monkeypatch):
    script(monkeypatch, [http_err(400, body=b'{"error":"invalid_client"}')])
    with pytest.raises(v.SpotifyAuthError) as ei:
        v.spotify_token()
    assert "invalid_client" in str(ei.value) and "secret" not in str(ei.value)


def test_429_honours_retry_after_then_succeeds(monkeypatch):
    slept = []
    monkeypatch.setattr(v, "_sleep", slept.append)
    script(monkeypatch, [http_err(429, {"Retry-After": "7"}), ok({"access_token": "t"})])
    assert v.spotify_token() == "t"
    assert slept == [8]


def test_429_too_long_raises(monkeypatch):
    script(monkeypatch, [http_err(429, {"Retry-After": "9999"})])
    with pytest.raises(urllib.error.HTTPError):
        v.spotify_token()


def test_fetch_episodes_paginates_and_skips_null(monkeypatch):
    calls = script(monkeypatch, [
        ok({"items": [sp_item("A", "2026-08-24"), None], "next": "https://api.spotify.com/v1/next"}),
        ok({"items": [sp_item("B", "2026-08-23")], "next": None}),
    ])
    eps = v.fetch_spotify_episodes("SHOW", "tok")
    assert [e["title"] for e in eps] == ["A", "B"]
    assert calls[0].get_header("Authorization") == "Bearer tok"
    assert "market=US" in calls[0].full_url


def _channel(tmp_path, monkeypatch, entries):
    (tmp_path / "s.entries.json").write_text(json.dumps(entries), encoding="utf-8")
    monkeypatch.setattr(v, "FEEDS_DIR", tmp_path)
    return {"slug": "s", "platforms": {"spotify": "https://open.spotify.com/show/SHOW"}}


def test_channel_match_and_mismatch(monkeypatch, tmp_path):
    ch = _channel(tmp_path, monkeypatch, [
        entry("v1", "Likoutei Moharan 12", "2026-08-10T18:00:00+00:00"),
        entry("v2", "Nouveau titre", "2026-08-11T18:00:00+00:00"),
        entry("v3", "17 août 2026", "2026-08-12T18:00:00+00:00"),  # date placeholder: ignored
    ])
    script(monkeypatch, [ok({"items": [
        sp_item("Likoutei Moharan 12", "2026-08-10"),
        sp_item("Ancien titre", "2026-08-11"),
        sp_item("whatever", "2026-08-12"),
        sp_item("Orphan", "2025-01-01"),
    ], "next": None})])
    mm, st, warn = v.check_channel_spotify(ch, "tok")
    assert warn is None
    assert st == {"compared": 2, "unjoined": 1}
    assert len(mm) == 1 and mm[0]["guid"] == "v2" and mm[0]["platform_title"] == "Ancien titre"


def test_channel_ambiguous_join_is_not_guessed(monkeypatch, tmp_path):
    ch = _channel(tmp_path, monkeypatch, [
        entry("a", "T1", "2026-08-10T10:00:00+00:00"),
        entry("b", "T2", "2026-08-10T12:00:00+00:00"),
    ])
    script(monkeypatch, [ok({"items": [sp_item("Other", "2026-08-10")], "next": None})])
    mm, st, warn = v.check_channel_spotify(ch, "tok")
    assert mm == [] and st["unjoined"] == 1 and st["compared"] == 0


@pytest.mark.parametrize("exc,expect", [
    (http_err(404), "not found"),
    (http_err(429, {"Retry-After": "9999"}), "429"),
    (http_err(500), "HTTP 500"),
    (urllib.error.URLError("boom"), "network error"),
])
def test_channel_failures_are_warnings_not_green(monkeypatch, tmp_path, exc, expect):
    ch = _channel(tmp_path, monkeypatch, [entry("a", "T", "2026-08-10T10:00:00+00:00")])
    script(monkeypatch, [exc])
    mm, st, warn = v.check_channel_spotify(ch, "tok")
    assert mm == [] and warn and expect in warn


def test_channel_empty_show_is_warning(monkeypatch, tmp_path):
    ch = _channel(tmp_path, monkeypatch, [entry("a", "T", "2026-08-10T10:00:00+00:00")])
    script(monkeypatch, [ok({"items": [], "next": None})])
    _, _, warn = v.check_channel_spotify(ch, "tok")
    assert warn and "no episodes" in warn


def test_same_day_episodes_not_cross_matched(monkeypatch, tmp_path):
    ch = _channel(tmp_path, monkeypatch, [
        entry("a", "#5 - Premier", "2026-08-10T10:00:00+00:00", 1800),
        entry("b", "#6 - Second", "2026-08-10T12:00:00+00:00", 1805),
    ])
    script(monkeypatch, [ok({"items": [
        sp_item("#6 - Second", "2026-08-10", 1805000),
        sp_item("#5 - Premier", "2026-08-10", 1800000),
    ], "next": None})])
    mm, st, warn = v.check_channel_spotify(ch, "tok")
    assert mm == [] and st["compared"] == 2


def test_duration_far_off_is_not_joined(monkeypatch, tmp_path):
    ch = _channel(tmp_path, monkeypatch, [entry("a", "X", "2026-08-10T10:00:00+00:00", 1800)])
    script(monkeypatch, [ok({"items": [sp_item("Y", "2026-08-10", 1830000)], "next": None})])
    mm, st, _ = v.check_channel_spotify(ch, "tok")
    assert mm == [] and st["unjoined"] == 1
