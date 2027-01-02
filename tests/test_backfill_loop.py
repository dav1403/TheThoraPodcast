"""Issue #77 (02/01/2027): real backfill loop and watchdog, network stubbed.

- a live that never starts used up the 30 slots and was reported as
  "30 episode(s) added" while nothing was ingested;
- new videos failing to download were invisible once the backlog was empty.
"""
import importlib
import json
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

SLUG = "rav-x"


@pytest.fixture
def backfill(tmp_path, monkeypatch):
    """backfill_podcasts with the ingest runtime (yt-dlp, YouTube, R2) stubbed."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "feeds").mkdir()
    (tmp_path / "audio").mkdir()
    (tmp_path / "channels.json").write_text(json.dumps([{"slug": SLUG, "youtube_channel_id": "UC1"}]))
    feed = [{"video_id": "old"}]
    status = {}

    def download(url, out_dir, trim):
        p = out_dir / "a.mp3"
        p.write_bytes(b"mp3")
        return p, 60

    pp = types.ModuleType("process_podcasts")
    for name in ("build_rss_feed", "save_processed", "discover_channel_tab_ids", "fetch_video_metadata"):
        setattr(pp, name, lambda *a, **k: None)
    pp.FEEDS_DIR, pp.AUDIO_DIR = Path("feeds"), Path("audio")
    pp.API_KEY = pp.GITHUB_REPO = ""
    pp.get_channel_info = lambda cid: {"title": "x"}
    pp.channel_intro_trim_sec = lambda c: 0
    pp.load_processed = lambda: {}
    pp.load_feed_entries = lambda p: list(feed)
    pp.save_feed_entries = lambda p, e: feed.__setitem__(slice(None), e)
    pp.asset_exists_in_r2 = lambda *a, **k: None
    pp.upload_audio_to_r2 = lambda p, n: "https://r2/" + n
    pp.download_audio = download
    pp.fetch_video_status = lambda vid: status[vid]
    ytdlp = types.ModuleType("yt_dlp")
    ytdlp.YoutubeDL = object
    monkeypatch.setitem(sys.modules, "process_podcasts", pp)
    monkeypatch.setitem(sys.modules, "yt_dlp", ytdlp)
    monkeypatch.delitem(sys.modules, "backfill_podcasts", raising=False)
    mod = importlib.import_module("backfill_podcasts")
    sleeps = []
    monkeypatch.setattr(mod.time, "sleep", sleeps.append)

    def run(todo, statuses):
        status.update(statuses)
        Path("backfill_state.json").write_text(json.dumps({SLUG: {
            "todo": todo, "last_scan": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
            "yt_video_count": 1 + len(todo)}}))
        monkeypatch.setattr(sys, "argv", ["backfill_podcasts.py", "--budget", "30"])
        mod.main()
        return json.loads(Path("backfill_state.json").read_text())[SLUG]

    yield types.SimpleNamespace(run=run, sleeps=sleeps, feed=feed, pp=pp)
    sys.modules.pop("backfill_podcasts", None)


def video(vid):
    return {"id": vid, "title": vid, "published": "2027-01-01T00:00:00Z", "url": "u"}


def test_upcoming_live_costs_no_slot_and_is_not_counted_as_added(backfill, capsys):
    st = backfill.run(["live"], {"live": ("premiere", None)})
    out = capsys.readouterr().out
    assert out.count("is live/upcoming") == 1
    assert backfill.sleeps == []
    assert "0 episode(s) added" in out
    assert st["todo"] == [] and st["deferred"] == ["live"]


def test_upcoming_live_does_not_block_the_videos_behind_it(backfill, capsys):
    backfill.run(["live", "v2"], {"live": ("premiere", None), "v2": ("ok", video("v2"))})
    assert "1 episode(s) added" in capsys.readouterr().out
    assert [e["video_id"] for e in backfill.feed] == ["old", "v2"]


def test_failed_downloads_are_not_reported_as_added(backfill, capsys):
    def broken(*a):
        raise RuntimeError("yt-dlp broken")
    sys.modules["backfill_podcasts"].download_audio = broken
    st = backfill.run(["v2"], {"v2": ("ok", video("v2"))})
    out = capsys.readouterr().out
    assert "0 episode(s) added, 3 slot(s) used" in out
    assert st["failed"] == ["v2"]           # still a gap: counted by the watchdog


# -- watchdog: new videos that fail must alert even without any backlog ------

@pytest.fixture
def watchdog(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.setenv("TTP_NEW_FAILURES_FILE", str(tmp_path / "fail.json"))
    wd = importlib.import_module("ci_ingest_watchdog")
    monkeypatch.setattr(wd, "PRE_RUN_COUNTS", tmp_path / "pre.json")
    (tmp_path / "feeds").mkdir()
    (tmp_path / "feeds" / "a.entries.json").write_text('[{"video_id": "old"}]')
    (tmp_path / "pre.json").write_text('{"a": 1}')
    (tmp_path / "backfill_state.json").write_text('{"a": {"todo": [], "yt_video_count": 1}}')

    def streak(runs=3):
        for _ in range(runs):
            wd.main()
        return json.loads(Path("feeds/ingest_state.json").read_text())["consecutive_zero_runs"]
    return streak


def iso(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


def write_failures(data):
    Path("fail.json").write_text(json.dumps(data))


def test_new_videos_failing_raise_the_streak_with_an_empty_backlog(watchdog):
    write_failures({"n1": iso(0), "n2": iso(1)})
    assert watchdog() == 3


def test_quiet_day_without_failure_does_not_alert(watchdog):
    assert watchdog() == 0


def test_video_refused_for_good_does_not_alert_forever(watchdog):
    write_failures({"n1": iso(4)})
    assert watchdog() == 0


def test_failure_recovered_by_the_backfill_or_already_queued_is_not_counted_twice(watchdog):
    import ci_ingest_watchdog as wd
    write_failures({"old": iso(0), "q": iso(0)})    # "old" is in the feed by now
    Path("backfill_state.json").write_text('{"a": {"todo": ["q"]}}')
    assert wd.count_pending() == 1


def test_process_podcasts_feeds_the_ledger():
    """process_podcasts.py needs the ingest runtime, absent from CI: check the
    wiring in the source (reset once per run, record on a non-auth failure)."""
    src = (Path(__file__).resolve().parents[1] / "scripts" / "process_podcasts.py").read_text(encoding="utf-8")
    assert src.count("new_failures.reset()") == 1
    failure = src.split("ERROR downloading/uploading")[1].split("continue")[0]
    assert 'new_failures.record(video["id"], video["published"])' in failure


def test_ledger_roundtrip(tmp_path, monkeypatch):
    import new_failures as nf
    monkeypatch.setenv("TTP_NEW_FAILURES_FILE", str(tmp_path / "f.json"))
    nf.reset()
    assert nf.load() == {}
    nf.record("a", iso(0))
    nf.record("b", "not a date")
    assert nf.recent(nf.load()) == {"a", "b"}
    nf.reset()
    assert nf.load() == {}
