"""`"ingest": false`: what it stops, what it must leave alone, coming back.
Fictitious channels only."""
import json
import sys
from pathlib import Path

import pytest
from ingest_harness import World

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import ingest_config as ic  # noqa: E402


def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted((root / "feeds").iterdir())}


def set_ingest(world, slug, value):
    for ch in world.channels:
        if ch["slug"] == slug:
            ch.pop("ingest", None)
            if value is not None:
                ch["ingest"] = value
    world.save_channels()


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("TTP_INGEST_EVENTS_FILE", str(tmp_path / "ev.jsonl"))
    w = World(tmp_path, monkeypatch, [{"slug": "a"}, {"slug": "b"}])
    w.seed("a")
    w.seed("b")
    return w


def test_the_production_file_does_not_use_the_field():
    channels = ic.load(SCRIPTS.parent / "channels.json")
    assert ic.suspended_slugs(channels) == [] and ic.importable(channels) == channels


@pytest.mark.parametrize("bad", ["false", 0, None, "no", []])
def test_only_booleans_are_accepted(bad, tmp_path, capsys):
    with pytest.raises(ValueError):
        ic.ingest_enabled({"slug": "a", "ingest": bad})
    f = tmp_path / "c.json"
    f.write_text(json.dumps([{"slug": "a", "ingest": bad}]), encoding="utf-8")
    assert ic.main(["check", "--channels", str(f)]) == 1 and "::error::" in capsys.readouterr().out


def test_no_field_and_true_behave_the_same(tmp_path, monkeypatch):
    results = []
    for i, value in enumerate((None, True)):
        root = tmp_path / str(i)
        root.mkdir()
        w = World(root, monkeypatch, [{"slug": "a"}])
        w.seed("a")
        set_ingest(w, "a", value)
        w.add("n", "a")
        w.add("h", "a", age_h=9000)
        results.append((w.run_new(1), w.run_backfill(1), snapshot(root), w.processed("a")))
    assert results[0] == results[1] and results[0][0] == ["n"] and results[0][1] == ["h"]


def test_suspended_nothing_new_nothing_lost(world):
    world.add("mine", "a")
    world.run_new()
    before, done = snapshot(world.root), world.processed("a")
    set_ingest(world, "a", False)
    world.add("new", "a")
    world.add("history", "a", age_h=9000)
    world.add("other", "b")
    world.recent_limit = 1
    assert world.run_new() == ["other"]
    assert world.run_backfill() == []
    after = snapshot(world.root)
    assert {k: v for k, v in after.items() if k.startswith("a.")} == {k: v for k, v in before.items() if k.startswith("a.")}
    assert world.processed("a") == done and "a" not in json.loads(Path("backfill_state.json").read_text() or "{}")


def test_the_feed_is_still_regenerated(world):
    set_ingest(world, "a", False)
    Path("feeds/a.xml").unlink(missing_ok=True)
    world.run_new()
    assert json.loads(Path("feeds/a.xml").read_text()) == ["a-old"]


def test_feed_regeneration_does_not_depend_on_the_budget_nor_fail_the_run(world, monkeypatch):
    import channel_errors
    set_ingest(world, "a", False)
    world.run_new(0)
    assert Path("feeds/a.xml").exists()
    kept = Path("feeds/a.xml").read_bytes()
    monkeypatch.setattr(world.pp, "get_channel_info", lambda cid: (_ for _ in ()).throw(ValueError("channel not found")))
    world.run_new(0)
    assert Path("feeds/a.xml").read_bytes() == kept and channel_errors.load() == []


def test_a_queue_being_imported_is_paused_not_dropped(world):
    for i in range(3):
        world.add(f"h{i}", "a", age_h=9000 + i)
    world.recent_limit = 0
    world.run_backfill(1)
    todo = world.state("a")["todo"]
    assert len(todo) == 2
    set_ingest(world, "a", False)
    assert world.run_backfill() == [] and world.state("a")["todo"] == todo
    set_ingest(world, "a", None)
    assert sorted(world.run_backfill()) == sorted(todo)


def test_reactivation_imports_the_period_without_touching_old_episodes(world):
    set_ingest(world, "a", False)
    world.add("during", "a")
    world.run_new()
    old = json.loads(Path("feeds/a.entries.json").read_text(encoding="utf-8"))
    set_ingest(world, "a", None)
    assert world.run_new() == ["during"]
    new = json.loads(Path("feeds/a.entries.json").read_text(encoding="utf-8"))
    assert [e for e in new if e["video_id"] != "during"] == old


def test_reactivation_can_leave_the_period_out(world):
    set_ingest(world, "a", False)
    world.add("during", "a")
    world.run_new()
    done = json.loads(Path("processed.json").read_text(encoding="utf-8"))
    done.setdefault("a", []).append("during")
    Path("processed.json").write_text(json.dumps(done), encoding="utf-8")
    set_ingest(world, "a", None)
    assert world.run_new() == [] and world.run_backfill() == []


def test_enabled_false_stays_stronger(world):
    world.channels[0].update(enabled=False, ingest=False)
    world.save_channels()
    world.run_new()
    assert not Path("feeds/a.xml").exists()


def test_the_watchdog_expects_nothing_from_a_suspended_channel(world):
    import ci_ingest_watchdog as wd
    world.set_state({"a": {"todo": ["x"], "yt_video_count": 9}, "b": {"todo": ["y"]}})
    with_a = wd.count_pending()
    set_ingest(world, "a", False)
    assert with_a > 1 and wd.count_pending() == 1


# -- the steps that read channels.json themselves ----------------------------

STEP = """
import json, pathlib
slugs = [c["slug"] for c in json.loads(pathlib.Path("channels.json").read_text(encoding="utf-8"))]
for s in slugs:
    pathlib.Path("feeds", s + ".seen").write_text("x")
pathlib.Path("processed.json").write_text(json.dumps(slugs))
"""


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "feeds").mkdir()
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "step.py").write_text(STEP, encoding="utf-8")
    (tmp_path / "processed.json").write_text("{}", encoding="utf-8")
    return tmp_path


def write(repo, *channels):
    (repo / "channels.json").write_text(json.dumps(channels), encoding="utf-8")
    return (repo / "channels.json").read_bytes()


CMD = [sys.executable, "scripts/step.py"]


def test_a_step_runs_in_place_when_nothing_is_suspended(repo, monkeypatch):
    write(repo, {"slug": "a"}, {"slug": "b", "ingest": True})
    monkeypatch.setattr(ic, "build_view", lambda *a: pytest.fail("no view expected"))
    assert ic.run(CMD, repo) == 0
    assert json.loads((repo / "processed.json").read_text()) == ["a", "b"]


def test_a_step_does_not_see_the_suspended_channel(repo):
    real = write(repo, {"slug": "a", "ingest": False}, {"slug": "b", "source": "rss"})
    assert ic.run(CMD, repo) == 0
    assert json.loads((repo / "processed.json").read_text()) == ["b"]
    assert [p.name for p in (repo / "feeds").iterdir()] == ["b.seen"]
    assert (repo / "channels.json").read_bytes() == real


def test_a_step_failure_and_a_lost_file_are_reported(repo):
    write(repo, {"slug": "a", "ingest": False})
    assert ic.run([sys.executable, "-c", "raise SystemExit(3)"], repo) == 3
    assert ic.run([sys.executable, "-c", "open('new.json','w').write('x')"], repo) == 1


def test_the_real_external_feed_step(repo, monkeypatch):
    """sync_rss_channels.py itself: a suspended external feed is not read, its
    episodes stay."""
    import shutil
    shutil.copy(SCRIPTS / "sync_rss_channels.py", repo / "scripts")
    write(repo, {"slug": "x", "source": "rss", "rss_url": "http://127.0.0.1:9/feed.xml", "ingest": False})
    (repo / "feeds" / "x.entries.json").write_text('[{"video_id": "1"}]', encoding="utf-8")
    import subprocess
    monkeypatch.chdir(repo)
    out = subprocess.run([sys.executable, str(SCRIPTS / "ingest_config.py"), "run", "--", sys.executable,
                          "scripts/sync_rss_channels.py"], capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    assert "suspended for: x" in out.stdout and "No external RSS channels" in out.stdout
    assert (repo / "feeds" / "x.entries.json").read_text(encoding="utf-8") == '[{"video_id": "1"}]'


def test_filter_for_the_gate(repo, monkeypatch):
    write(repo, {"slug": "a", "ingest": False}, {"slug": "b"})
    monkeypatch.chdir(repo)
    assert ic.main(["filter", "--out", "f.json"]) == 0
    assert [c["slug"] for c in json.loads(Path("f.json").read_text())] == ["b"]


def test_a_folder_created_outside_the_repository_is_reported(tmp_path, capsys):
    """Suspended channel: a step run from the temporary view must not lose files."""
    import json
    import ingest_config
    (tmp_path / "channels.json").write_text(json.dumps([{"slug": "a", "ingest": False}, {"slug": "b"}]))
    code = "import os,sys; os.makedirs(sys.argv[1]); open(sys.argv[1]+'/f','w').close()"
    assert ingest_config.run([sys.executable, "-c", code, "artwork"], tmp_path) == 1
    assert ingest_config.run([sys.executable, "-c", code, "tmp_audio"], tmp_path) == 0
