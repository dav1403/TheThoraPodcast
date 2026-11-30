"""scripts/onboarding_notify.py — completion test + issue handling (API mocked)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import onboarding_notify as on  # noqa: E402


def _write(root, channels, state, entries):
    (root / "feeds").mkdir()
    (root / "channels.json").write_text(json.dumps(channels), encoding="utf-8")
    (root / "backfill_state.json").write_text(json.dumps(state), encoding="utf-8")
    for slug, n in entries.items():
        (root / "feeds" / f"{slug}.entries.json").write_text(
            json.dumps([{"video_id": f"v{i}"} for i in range(n)]), encoding="utf-8")


def test_complete_channels(tmp_path):
    _write(tmp_path,
           [{"slug": "done"}, {"slug": "pending"}, {"slug": "never-scanned"},
            {"slug": "no-feed"}, {"slug": "rss-one", "source": "rss"},
            {"slug": "disabled", "enabled": False}, {"slug": "has-failed"}, {"slug": "gap"}],
           {"done": {"todo": [], "last_scan": "2026-11-28T00:00:00", "yt_video_count": 48},
            "pending": {"todo": ["x"], "last_scan": "2026-11-28T00:00:00"},
            "no-feed": {"todo": [], "last_scan": "2026-11-28T00:00:00"},
            "disabled": {"todo": [], "last_scan": "2026-11-28T00:00:00"},
            "has-failed": {"todo": [], "last_scan": "2026-11-28T00:00:00", "failed": ["z"]},
            "gap": {"todo": [], "last_scan": "2026-11-28T00:00:00", "yt_video_count": 9}},
           {"done": 48, "pending": 10, "never-scanned": 10, "rss-one": 7, "disabled": 3,
            "has-failed": 5, "gap": 6})
    assert on.complete_channels(tmp_path) == {
        "done": {"episodes": 48, "youtube": 48},
        "rss-one": {"episodes": 7, "youtube": None},
    }


def test_notify_comments_and_closes_only_complete(monkeypatch):
    calls = []
    issues = [
        {"number": 1, "body": "x\n<!-- onboarding-slug: done -->\n<!-- requested-by: someone -->"},
        {"number": 2, "body": "<!-- onboarding-slug: pending -->"},
        {"number": 3, "body": "no marker"},
    ]

    def fake_gh(method, path, body=None):
        calls.append((method, path, body))
        return issues if method == "GET" else {}

    monkeypatch.setattr(on, "_gh", fake_gh)
    rc = on.main(["notify", "--complete", json.dumps({"done": {"episodes": 48, "youtube": 50}})])
    assert rc == 0
    writes = [c for c in calls if c[0] != "GET"]
    assert [(m, p) for m, p, _ in writes] == [("POST", "/issues/1/comments"), ("PATCH", "/issues/1")]
    assert writes[0][2]["body"].startswith("@someone")
    assert "48 épisodes" in writes[0][2]["body"]
    assert writes[1][2]["state"] == "closed"


def test_notify_empty_complete_is_noop(monkeypatch):
    monkeypatch.setattr(on, "_gh", lambda m, p, b=None: [] if m == "GET" else 1 / 0)
    assert on.main(["notify", "--complete", ""]) == 0


def test_open_skips_existing(monkeypatch):
    calls = []
    monkeypatch.setattr(on, "_gh", lambda m, p, b=None: calls.append(m) or
                        [{"number": 9, "body": "<!-- onboarding-slug: abc -->"}])
    assert on.main(["open", "--slug", "abc"]) == 0
    assert calls == ["GET"]


def test_snapshot_writes_github_output(tmp_path, monkeypatch):
    _write(tmp_path, [{"slug": "done"}],
           {"done": {"todo": [], "last_scan": "2026-11-28T00:00:00"}}, {"done": 2})
    out = tmp_path / "out.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    assert on.main(["snapshot", "--root", str(tmp_path)]) == 0
    line = out.read_text().strip()
    assert line.startswith("complete=")
    assert json.loads(line[len("complete="):]) == {"done": {"episodes": 2, "youtube": None}}
