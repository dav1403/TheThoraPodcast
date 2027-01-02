"""scripts/backfill_rules.py — re-scan scheduling and failed-download handling."""
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import backfill_rules as r  # noqa: E402

NOW = datetime(2026, 11, 30, 12, 0, 0)


def scanned(days_ago, **kw):
    return {"todo": [], "last_scan": (NOW - timedelta(days=days_ago)).isoformat(), **kw}


def test_never_scanned_or_queued():
    assert r.scan_due({}, 0, NOW)
    assert r.scan_due({"todo": None}, 0, NOW)
    assert not r.scan_due({"todo": ["a"], "last_scan": NOW.isoformat()}, 0, NOW)
    assert not r.is_done({"todo": ["a"], "last_scan": NOW.isoformat()}, 0, NOW)


def test_weekly_rescan_without_gap():
    st = scanned(3, yt_video_count=100)
    assert not r.scan_due(st, 100, NOW) and r.is_done(st, 100, NOW)
    assert r.scan_due(scanned(8, yt_video_count=100), 100, NOW)


def test_gap_triggers_daily_rescan():
    # 30/11/2026: yt 190, 176 handled, todo empty -> must not wait 7 days.
    st = scanned(2, yt_video_count=190)
    assert r.scan_due(st, 176, NOW) and not r.is_done(st, 176, NOW)
    # ...but not twice the same day (no rescan loop within a run).
    assert not r.scan_due(scanned(0.1, yt_video_count=190), 176, NOW)


def test_failed_list_triggers_daily_rescan():
    assert r.scan_due(scanned(1.5, yt_video_count=10, failed=["x"]), 10, NOW)


def test_download_failure_requeues_then_gives_up():
    st = {"todo": ["b"]}
    assert r.record_download_failure(st, "a") and st["todo"] == ["b", "a"]
    st["todo"] = ["b"]
    assert r.record_download_failure(st, "a") and st["todo"] == ["b", "a"]
    st["todo"] = ["b"]
    assert not r.record_download_failure(st, "a")
    assert st["todo"] == ["b"] and st["failed"] == ["a"] and "a" not in st["fail_counts"]
    r.record_download_success(st, "a")
    assert st["failed"] == []


def test_history_complete():
    assert r.history_complete(scanned(1), 0)
    assert r.history_complete(scanned(1, yt_video_count=190), 190)
    assert not r.history_complete(scanned(1, yt_video_count=190), 176)  # 30/11/2026
    assert not r.history_complete(scanned(1, failed=["x"]), 0)
    assert not r.history_complete({"todo": ["a"], "last_scan": "x"}, 0)
    assert not r.history_complete({"todo": []}, 0)


def test_deferred_live_leaves_the_queue_until_the_daily_rescan():
    """Issue #77 (02/01/2027): a scheduled live that never started."""
    from backlog import channel_pending
    st = scanned(0, todo=["live", "b"], yt_video_count=10)
    r.record_deferred(st, "live")
    r.record_deferred(st, "live")
    assert st["todo"] == ["b"] and st["deferred"] == ["live"]
    st["todo"] = []
    assert r.is_done(st, 9, NOW)               # no second pass in the same run
    assert channel_pending(st, 9) == 0         # not a backlog: no watchdog streak
    assert channel_pending(st, 7) == 2         # real gaps still counted
    assert not r.history_complete(st, 10)      # not reported as fully imported
    st["last_scan"] = (NOW - timedelta(days=1)).isoformat()
    assert r.scan_due(st, 10, NOW)             # retried daily, never burned
