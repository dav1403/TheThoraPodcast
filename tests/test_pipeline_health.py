"""scripts/pipeline_health.py: the six situations it must tell apart, and the
measures it keeps from one run to the next."""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from ingest_harness import World

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import pipeline_health as ph  # noqa: E402

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
RUN = {"id": "1", "started_at": "2026-12-22T11:30:00Z", "ok": True, "published": True, "changed": True}


def at(hours):
    return (NOW - timedelta(hours=hours)).isoformat()


def entry(vid, hours, title="T"):
    return {"video_id": vid, "title": title, "published": at(hours)}


def build(previous=None, *, source=(("old", 200),), entries=(("old", 200),), states=None, events=(),
          errors=None, now=NOW, run=RUN, others=0, **kw):
    channels = [{"slug": "a", "youtube_channel_id": "UCa", **kw.pop("cfg", {})}]
    ent = {"a": [entry(v, h) for v, h in entries]}
    src = {"a": source if isinstance(source, dict) else {"items": [(v, at(h)) for v, h in source]}}
    for i in range(others):
        channels.append({"slug": f"o{i}", "youtube_channel_id": "x"})
        ent[f"o{i}"] = [entry("k", 30)]
        src[f"o{i}"] = {"items": [("k", at(30))]}
    return ph.build(previous, now=now, run=run, channels=channels, entries=ent, processed={},
                    backfill=kw.pop("backfill", {}), sources=src, states=states or {}, events=list(events),
                    errors=errors or {}, feed_digests=kw.pop("feeds", {}), **kw)


def status(rec):
    return rec["channels"]["a"]["status"]


def test_nothing_new_is_a_normal_state():
    rec = build()
    assert (status(rec), rec["scope"]) == ("up_to_date", "working_nothing_new")
    assert rec["last"]["run_success"] == "2026-12-22T12:00:00Z"
    assert rec["last"]["youtube_read"] and "episode_imported" not in rec["last"]


def test_a_silent_rav_is_quiet_and_never_a_problem():
    weekly = [(f"v{i}", 24 * (60 + 7 * i)) for i in range(20)]
    rec = build(source=weekly[:15], entries=weekly)
    assert status(rec) == "quiet" and rec["problems"] == []


@pytest.mark.parametrize("state, hours, events, expected", [
    ("ok", 2, (), "pending"),
    ("ok", 13, (), "late"),
    ("ok", 2, ({"kind": "failed", "slug": "a", "video_id": "new", "cause": "network"},), "import_failing"),
    ("upcoming", 500, (), "waiting"),
    ("live", 30, (), "waiting"),
    ("processing", 30, (), "waiting"),
    ("absent", 30, (), "waiting"),
])
def test_missing_course(state, hours, events, expected):
    rec = build(source=(("old", 200), ("new", hours)), states={"new": {"status": state}}, events=events)
    assert status(rec) == expected
    assert rec["scope"] == ("partial_failure" if expected in ph.PROBLEMS else "working_nothing_new")


def test_unknown_state_is_shown_but_is_not_a_failure():
    assert status(build(source=(("new", 100),))) == "pending"


def test_a_live_is_late_from_its_end_not_from_its_announcement():
    rec = build(source=(("new", 300),), states={"new": {"status": "ok", "since": at(1)}})
    assert status(rec) == "pending" and rec["channels"]["a"]["lag_h"] == 1.0


def test_source_error_partial_then_general():
    one = build(source={"error": "http"}, others=5)
    assert status(one) == "source_error" and one["scope"] == "partial_failure"
    again = build(one, source={"error": "http"}, others=5)
    assert again["channels"]["a"]["source_errors"] == 2
    assert build(again, others=5)["channels"]["a"]["source_errors"] == 0
    assert build(source={"error": "http"})["scope"] == "general_incident"
    assert build(auth_error=True)["scope"] == "general_incident"


def test_channel_error_and_interrupted_publication():
    assert status(build(errors={"a": "other"}, others=1)) == "channel_error"
    ok = build()
    cut = build(ok, run={**RUN, "ok": False, "published": False}, now=NOW + timedelta(hours=2))
    assert cut["scope"] == "publication_interrupted"
    assert cut["last"]["run_success"] == ok["last"]["run_success"]
    assert cut["last"]["run_finished"] == "2026-12-22T14:00:00Z"


def test_failures_add_up_across_runs_until_the_import():
    fail = ({"kind": "failed", "slug": "a", "video_id": "new", "cause": "refused"},)
    kw = dict(source=(("old", 200), ("new", 2)), states={"new": {"status": "ok"}})
    rec = build(build(build(**kw, events=fail), **kw, events=fail), **kw)
    m = rec["channels"]["a"]["missing"][0]
    assert (m["failures"], m["cause"], status(rec)) == (2, "refused", "import_failing")
    done = build(rec, source=kw["source"], entries=(("old", 200), ("new", 2)))
    assert status(done) == "up_to_date" and done["last"]["episode_imported"]


def test_freshness_counts_only_new_courses_and_only_once_published():
    first = build()
    got = (("old", 200), ("new", 2), ("archive", 5000))
    cut = build(first, source=got, entries=got, run={**RUN, "published": False})
    assert cut["freshness"]["n"] == 0                         # imported but not online
    rec = build(cut, source=got, entries=got)
    assert [(d["id"], d["h"]) for d in rec["delays"]] == [("new", 2.0)]
    assert rec["freshness"]["under_3h"] == 100.0
    assert build(rec, source=got, entries=got)["freshness"]["n"] == 1
    # The very first record measures nothing: it does not know what is new.
    assert build(source=got, entries=got)["freshness"]["n"] == 0


def test_metadata_and_feed_dates():
    a = build(feeds={"a": "1"})
    later = NOW + timedelta(hours=1)
    same = build(a, feeds={"a": "1"}, now=later)
    assert "metadata_updated" not in same["last"] and "feed_updated" not in same["last"]
    ch = [{"slug": "a", "youtube_channel_id": "UCa"}]
    b = ph.build(a, now=later, run=RUN, channels=ch, entries={"a": [entry("old", 200, "renamed")]}, processed={},
                 backfill={}, sources={"a": {"items": [("old", at(200))]}}, states={}, events=[], errors={},
                 feed_digests={"a": "2"})
    assert b["last"]["metadata_updated"] == b["last"]["feed_updated"] == "2026-12-22T13:00:00Z"


def test_history_is_not_counted_twice():
    bf = {"a": {"todo": ["x", "y"], "failed": ["z"], "yt_video_count": 4, "deferred": {}}}
    assert build(backfill=bf)["channels"]["a"]["history_left"] == 3


def test_record_is_public_safe(tmp_path, monkeypatch):
    monkeypatch.setenv("TTP_INGEST_EVENTS_FILE", str(tmp_path / "ev.jsonl"))
    ph.record_event("failed", "a", "new", "HTTP 500 https://x.invalid/?key=SECRET someone@example.invalid")
    rec = build(source=(("new", 2),), states={"new": {"status": "ok"}}, events=ph.load_events())
    text = json.dumps(rec)
    assert "SECRET" not in text and "@" not in text and "network" in text


def test_events_never_raise(monkeypatch):
    monkeypatch.setenv("TTP_INGEST_EVENTS_FILE", "/nonexistent-dir/x/ev.jsonl")
    ph.record_event("failed", "a", "v", "boom")
    assert ph.load_events() == []


def test_the_key_is_outside_the_state_prefix(monkeypatch):
    monkeypatch.delenv("TTP_STATE_PREFIX", raising=False)
    assert ph.health_key() == "_state-health.json" and not ph.health_key().startswith("_state/")
    monkeypatch.setenv("TTP_STATE_PREFIX", "_state-staging/")
    assert ph.health_key() == "_state-staging-health.json"


@pytest.mark.parametrize("text, cause", [
    ("Sign in to confirm you're not a bot", "youtube_auth"), ("quotaExceeded", "youtube_quota"),
    ("This live event has ended", "not_ready"), ("Failed to extract any player response", "refused"),
    ("Read timed out", "network"), ("ffmpeg exited 1", "audio"), ("???", "other")])
def test_causes(text, cause):
    assert ph.cause_of(text) == cause


def test_video_states_one_call_for_fifty_and_no_key_in_the_logs(capsys):
    urls = []
    def get(url):
        urls.append(url)
        if len(urls) == 2:
            raise OSError("failed " + url)
        return json.dumps({"items": [{"id": "v0", "snippet": {"liveBroadcastContent": "upcoming"}}]}).encode()
    out = ph.read_video_states([f"v{i}" for i in range(60)], NOW, "KEY123", get)
    assert len(urls) == 2 and out["v0"]["status"] == "upcoming" and out["v1"]["status"] == "absent"
    assert "v55" not in out and "KEY123" not in capsys.readouterr().out


# -- end to end on the simulated pipeline ------------------------------------

def collect(world, previous):
    def reader(ch):
        return [(v, world.videos[v]["item"]["snippet"]["publishedAt"]) for v in world._ids(ch["youtube_channel_id"])]
    return ph.collect(world.root, previous, now=world.now, run=RUN, reader=reader)


def test_failure_then_import_seen_through_the_real_scripts(tmp_path, monkeypatch):
    monkeypatch.setenv("TTP_INGEST_EVENTS_FILE", str(tmp_path / "ev.jsonl"))
    w = World(tmp_path, monkeypatch, [{"slug": "a"}, {"slug": "b"}])
    monkeypatch.setattr(ph, "read_video_states", lambda ids, now, key: {i: {"status": "ok"} for i in ids})
    w.seed("a"); w.seed("b")
    first = collect(w, None)
    w.add("v", "a", age_h=1)
    w.download_errors["v"] = "ERROR: Failed to extract any player response"
    w.run_new()
    bad = collect(w, first)
    assert bad["problems"] == ["a"] and bad["channels"]["a"]["cause"] == "refused"
    assert bad["channels"]["b"]["status"] == "up_to_date" and bad["last"]["episode_detected"]
    del w.download_errors["v"]
    w.forward(hours=1)
    w.run_new()
    good = collect(w, bad)
    assert good["problems"] == [] and good["scope"] == "working"
    assert good["delays"][0]["h"] == 2.0


def test_watchdog_does_not_count_deferred_videos(tmp_path, monkeypatch):
    import ci_ingest_watchdog as wd
    monkeypatch.chdir(tmp_path)
    Path("feeds").mkdir()
    Path("feeds/a.entries.json").write_text("[{}, {}]", encoding="utf-8")
    state = {"a": {"todo": [], "yt_video_count": 4, "deferred": {"p": {}}}}
    Path("backfill_state.json").write_text(json.dumps(state), encoding="utf-8")
    assert wd.count_pending() == 1
    state["a"]["yt_video_count"] = 3
    Path("backfill_state.json").write_text(json.dumps(state), encoding="utf-8")
    assert wd.count_pending() == 0
