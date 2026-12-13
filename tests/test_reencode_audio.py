"""Tests for scripts/reencode_audio.py (docs/PLAN-REENCODAGE-AUDIO.md, step 2).

The decision helpers are pure and run everywhere. The end-to-end tests drive
process_entry() against an in-memory fake R2 client and need ffmpeg/ffprobe on
PATH (skipped otherwise).
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import reencode_audio as ra  # noqa: E402

STEREO_128 = {"duration": 1800.0, "bit_rate": 128000, "channels": 2, "codec": "mp3"}
MONO_64 = {"duration": 1800.2, "bit_rate": 64000, "channels": 1, "codec": "mp3"}


# --------------------------------------------------------------------------
# r2_key_from_url
# --------------------------------------------------------------------------

def test_r2_key_from_url():
    base = "https://cdn.example.com/"
    assert ra.r2_key_from_url("https://cdn.example.com/abc_x.mp3", base) == "abc_x.mp3"
    assert ra.r2_key_from_url("https://other.example.com/abc.mp3", base) is None
    assert ra.r2_key_from_url("", base) is None


# --------------------------------------------------------------------------
# parse_ffprobe
# --------------------------------------------------------------------------

def test_parse_ffprobe_audio_stream():
    data = {"streams": [{"codec_type": "audio", "codec_name": "mp3", "channels": 2,
                         "bit_rate": "128000", "duration": "12.5"}],
            "format": {"duration": "12.512", "bit_rate": "128100"}}
    assert ra.parse_ffprobe(data) == {"duration": 12.512, "bit_rate": 128000,
                                      "channels": 2, "codec": "mp3"}


def test_parse_ffprobe_falls_back_to_format_bitrate():
    data = {"streams": [{"codec_type": "audio", "channels": 1}],
            "format": {"duration": "3", "bit_rate": "64000"}}
    assert ra.parse_ffprobe(data)["bit_rate"] == 64000


def test_parse_ffprobe_no_audio_or_no_duration_is_none():
    assert ra.parse_ffprobe(None) is None
    assert ra.parse_ffprobe({"streams": [{"codec_type": "video"}], "format": {"duration": "3"}}) is None
    assert ra.parse_ffprobe({"streams": [{"codec_type": "audio"}], "format": {"duration": "N/A"}}) is None


# --------------------------------------------------------------------------
# needs_reencode / marked_done
# --------------------------------------------------------------------------

def test_needs_reencode_stereo_128():
    assert ra.needs_reencode(STEREO_128, 64) is True


def test_needs_reencode_mono_but_too_high():
    assert ra.needs_reencode({**MONO_64, "bit_rate": 128000}, 64) is True


def test_needs_reencode_stereo_low_bitrate_still_reencoded():
    assert ra.needs_reencode({**STEREO_128, "bit_rate": 64000}, 64) is True


def test_already_mono_at_target_is_skipped():
    assert ra.needs_reencode(MONO_64, 64) is False
    assert ra.needs_reencode({**MONO_64, "bit_rate": 48000}, 64) is False
    # small container-level drift is tolerated
    assert ra.needs_reencode({**MONO_64, "bit_rate": 64800}, 64) is False


def test_mono_64_is_redone_for_a_lower_target():
    assert ra.needs_reencode(MONO_64, 48) is True


def test_undecodable_original_is_never_touched():
    assert ra.needs_reencode(None, 64) is False


def test_marked_done():
    assert ra.marked_done({ra.MARKER_KEY: ra.marker_value(64)}, 64) is True
    assert ra.marked_done({ra.MARKER_KEY: "mono-48k"}, 64) is True
    assert ra.marked_done({ra.MARKER_KEY: "mono-64k"}, 48) is False
    assert ra.marked_done({}, 64) is False
    assert ra.marked_done({ra.MARKER_KEY: "garbage"}, 64) is False


# --------------------------------------------------------------------------
# check_result — each check must be able to fail on its own
# --------------------------------------------------------------------------

def test_check_ok():
    assert ra.check_result(STEREO_128, MONO_64, 28_000_000, 14_000_000) == (True, "ok")


def test_check_undecodable_new_file():
    assert ra.check_result(STEREO_128, None, 28_000_000, 14_000_000) == (False, "fail_undecodable")
    assert ra.check_result(STEREO_128, MONO_64, 28_000_000, 0) == (False, "fail_undecodable")


def test_check_undecodable_original():
    assert ra.check_result(None, MONO_64, 28_000_000, 14_000_000) == (False, "fail_original_undecodable")


@pytest.mark.parametrize("delta", [1.01, -1.01, 30.0, -600.0])
def test_check_duration_out_of_tolerance(delta):
    new = {**MONO_64, "duration": STEREO_128["duration"] + delta}
    assert ra.check_result(STEREO_128, new, 28_000_000, 14_000_000) == (False, "fail_duration")


@pytest.mark.parametrize("delta", [0.0, 0.99, -0.99, 1.0])
def test_check_duration_within_tolerance(delta):
    new = {**MONO_64, "duration": STEREO_128["duration"] + delta}
    assert ra.check_result(STEREO_128, new, 28_000_000, 14_000_000)[0] is True


def test_check_must_be_strictly_smaller():
    assert ra.check_result(STEREO_128, MONO_64, 14_000_000, 14_000_000) == (False, "fail_not_smaller")
    assert ra.check_result(STEREO_128, MONO_64, 14_000_000, 15_000_000) == (False, "fail_not_smaller")


# --------------------------------------------------------------------------
# entries.json file_size update
# --------------------------------------------------------------------------

def _entries():
    return [
        {"video_id": "a", "audio_url": "https://cdn.example.com/a.mp3", "file_size": 2000,
         "duration_secs": 60, "title": "Cours n°1 — אבג"},
        {"video_id": "b", "audio_url": "https://cdn.example.com/b.mp3", "file_size": 3000},
        {"video_id": "c", "audio_url": "https://cdn.example.com/c.mp3"},
    ]


def test_set_file_size_only_touches_that_field():
    entries = _entries()
    before = json.loads(json.dumps(entries))
    assert ra.set_file_size(entries, "https://cdn.example.com/a.mp3", 1000) == 1
    assert entries[0]["file_size"] == 1000
    entries[0]["file_size"] = before[0]["file_size"]
    assert entries == before


def test_set_file_size_adds_missing_field():
    entries = _entries()
    assert ra.set_file_size(entries, "https://cdn.example.com/c.mp3", 500) == 1
    assert entries[2] == {"video_id": "c", "audio_url": "https://cdn.example.com/c.mp3", "file_size": 500}


def test_set_file_size_unknown_url_changes_nothing():
    entries = _entries()
    assert ra.set_file_size(entries, "https://cdn.example.com/zzz.mp3", 1) == 0
    assert entries == _entries()


def test_dump_entries_matches_pipeline_format():
    entries = _entries()
    assert ra.dump_entries(entries) == json.dumps(entries, indent=2, ensure_ascii=False)


# --------------------------------------------------------------------------
# summary / command
# --------------------------------------------------------------------------

def test_summarize_counts_only_replaced_files():
    recs = [{"status": "ok", "old_size": 100, "new_size": 50},
            {"status": "fail_duration", "old_size": 100, "new_size": 40},
            {"status": "skip_done", "old_size": 50}]
    s = ra.summarize(recs)
    assert s["by_status"] == {"ok": 1, "fail_duration": 1, "skip_done": 1}
    assert (s["bytes_before"], s["bytes_after"], s["saved_pct"]) == (100, 50, 50.0)


def test_encode_cmd():
    cmd = ra.build_encode_cmd(Path("in.mp3"), Path("out.mp3"), 64)
    for a, b in (("-ac", "1"), ("-ar", "44100"), ("-b:a", "64k"), ("-c:a", "libmp3lame"),
                 ("-map_metadata", "0")):
        assert cmd[cmd.index(a) + 1] == b
    assert cmd[-1] == "out.mp3"


# --------------------------------------------------------------------------
# End to end against a fake R2 (needs ffmpeg)
# --------------------------------------------------------------------------

needs_ffmpeg = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                                  reason="ffmpeg/ffprobe not on PATH")


class FakeR2:
    def __init__(self):
        self.objects: dict[str, dict] = {}
        self.uploads: list[str] = []

    def put_file(self, key, path, **head):
        self.objects[key] = {"Body": Path(path).read_bytes(), **head}

    def head_object(self, Bucket, Key):
        o = self.objects[Key]
        return {"ContentLength": len(o["Body"]), "ContentType": o.get("ContentType"),
                "CacheControl": o.get("CacheControl"), "Metadata": dict(o.get("Metadata") or {})}

    def download_file(self, bucket, key, dest):
        Path(dest).write_bytes(self.objects[key]["Body"])

    def upload_file(self, path, bucket, key, ExtraArgs=None, Config=None):
        self.uploads.append(key)
        self.put_file(key, path, **(ExtraArgs or {}))


def _make_mp3(path: Path, seconds: int = 20):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                    "-i", f"sine=frequency=440:duration={seconds}", "-ac", "2", "-ar", "44100",
                    "-b:a", "128k", str(path)], check=True)


def _args(**kw):
    base = dict(channel="rav-test", bitrate=64, dry_run=False, backup=False)
    base.update(kw)
    return argparse.Namespace(**base)


@pytest.fixture
def fake(tmp_path):
    src = tmp_path / "a.mp3"
    _make_mp3(src)
    r2 = FakeR2()
    r2.put_file("a.mp3", src, ContentType="audio/mpeg", CacheControl="public, max-age=31536000")
    old_size = src.stat().st_size
    entries = [{"video_id": "a", "audio_url": "https://cdn.example.com/a.mp3",
                "file_size": old_size, "title": "t"}]
    work = tmp_path / "work"
    work.mkdir()
    return r2, entries, old_size, work


@needs_ffmpeg
def test_e2e_replaces_in_place_and_updates_file_size(fake):
    r2, entries, old_size, work = fake
    rec = ra.process_entry(r2, "b", "a.mp3", entries[0], entries, _args(), work)
    assert rec["status"] == "ok", rec
    new_size = len(r2.objects["a.mp3"]["Body"])
    assert new_size < old_size
    assert entries[0]["file_size"] == new_size == rec["new_size"]
    assert rec["new_channels"] == 1
    assert abs(rec["new_duration"] - rec["old_duration"]) <= 1.0
    # same headers as the original, plus our marker
    head = r2.head_object("b", "a.mp3")
    assert head["ContentType"] == "audio/mpeg"
    assert head["CacheControl"] == "public, max-age=31536000"
    assert head["Metadata"][ra.MARKER_KEY] == "mono-64k"
    assert r2.uploads == ["a.mp3"]

    # second pass: skipped on the marker, no new upload
    rec2 = ra.process_entry(r2, "b", "a.mp3", entries[0], entries, _args(), work)
    assert rec2["status"] == "skip_done"
    assert r2.uploads == ["a.mp3"]


@needs_ffmpeg
def test_e2e_dry_run_uploads_nothing_and_keeps_entries(fake):
    r2, entries, old_size, work = fake
    before = json.loads(json.dumps(entries))
    rec = ra.process_entry(r2, "b", "a.mp3", entries[0], entries, _args(dry_run=True), work)
    assert rec["status"] == "dry_run_ok", rec
    assert rec["new_size"] < old_size
    assert r2.uploads == []
    assert entries == before


@needs_ffmpeg
def test_e2e_backup_written_before_replace(fake):
    r2, entries, old_size, work = fake
    original = r2.objects["a.mp3"]["Body"]
    rec = ra.process_entry(r2, "b", "a.mp3", entries[0], entries, _args(backup=True), work)
    assert rec["status"] == "ok"
    assert r2.uploads == [ra.BACKUP_PREFIX + "a.mp3", "a.mp3"]
    assert r2.objects[ra.BACKUP_PREFIX + "a.mp3"]["Body"] == original


@needs_ffmpeg
def test_e2e_failed_check_keeps_original(fake, monkeypatch):
    r2, entries, old_size, work = fake
    original = r2.objects["a.mp3"]["Body"]
    monkeypatch.setattr(ra, "check_result", lambda *a: (False, "fail_duration"))
    rec = ra.process_entry(r2, "b", "a.mp3", entries[0], entries, _args(), work)
    assert rec["status"] == "fail_duration"
    assert r2.uploads == []
    assert r2.objects["a.mp3"]["Body"] == original
    assert entries[0]["file_size"] == old_size


@needs_ffmpeg
def test_e2e_marked_file_with_stale_size_is_fixed(fake):
    r2, entries, old_size, work = fake
    ra.process_entry(r2, "b", "a.mp3", entries[0], entries, _args(), work)
    new_size = entries[0]["file_size"]
    entries[0]["file_size"] = old_size  # state push lost after the upload
    rec = ra.process_entry(r2, "b", "a.mp3", entries[0], entries, _args(), work)
    assert rec["status"] == "skip_done_size_fixed"
    assert entries[0]["file_size"] == new_size


# --------------------------------------------------------------------------
# no-state / sizes-only / workers (run() against a fake R2)
# --------------------------------------------------------------------------

class _NoSuchKey(Exception):
    response = {"Error": {"Code": "NoSuchKey"}}


class FakeR2Full(FakeR2):
    def get_object(self, Bucket, Key):
        if Key not in self.objects:
            raise _NoSuchKey()
        import io
        return {"Body": io.BytesIO(self.objects[Key]["Body"])}

    def put_object(self, Bucket, Key, Body, ContentType=None):
        self.objects[Key] = {"Body": Body, "ContentType": ContentType}

    def upload_file(self, path, bucket, key, ExtraArgs=None, Config=None):
        import time
        time.sleep(0.05)  # let threads interleave
        super().upload_file(path, bucket, key, ExtraArgs=ExtraArgs, Config=Config)


def _run_args(**kw):
    base = dict(channel="rav-test", bitrate=64, dry_run=False, backup=False, limit=None,
                max_minutes=0, workers=1, no_state=False, sizes_only=False)
    base.update(kw)
    return argparse.Namespace(**base)


def _setup_channel(tmp_path, monkeypatch, n=4):
    src = tmp_path / "src.mp3"
    _make_mp3(src, seconds=6)
    r2 = FakeR2Full()
    entries = []
    for i in range(n):
        r2.put_file(f"f{i}.mp3", src, ContentType="audio/mpeg")
        entries.append({"video_id": f"v{i}", "audio_url": f"https://cdn.example.com/f{i}.mp3",
                        "file_size": src.stat().st_size})
    entries.append({"video_id": "ext", "audio_url": "https://elsewhere.example.org/x.mp3"})
    work = tmp_path / "cwd"
    (work / "feeds").mkdir(parents=True)
    (work / "feeds" / "rav-test.entries.json").write_text(ra.dump_entries(entries), encoding="utf-8")
    monkeypatch.chdir(work)
    monkeypatch.setattr(ra, "FEEDS_DIR", Path("feeds"))
    monkeypatch.setattr(ra, "get_r2_client", lambda: r2)
    monkeypatch.setenv("R2_PUBLIC_URL", "https://cdn.example.com")
    monkeypatch.setenv("R2_BUCKET_NAME", "b")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    return r2, work / "feeds" / "rav-test.entries.json", src.stat().st_size


@needs_ffmpeg
def test_no_state_encodes_but_never_writes_entries(tmp_path, monkeypatch):
    r2, path, old_size = _setup_channel(tmp_path, monkeypatch)
    before = path.read_text(encoding="utf-8")
    assert ra.run(_run_args(no_state=True, workers=3)) == 0
    assert path.read_text(encoding="utf-8") == before
    for i in range(4):
        head = r2.head_object("b", f"f{i}.mp3")
        assert head["Metadata"][ra.MARKER_KEY] == "mono-64k"
        assert head["ContentLength"] < old_size
    # second pass: all skip_done, still no state write, no re-upload
    n_up = len(r2.uploads)
    assert ra.run(_run_args(no_state=True, workers=3)) == 0
    assert len(r2.uploads) == n_up
    assert path.read_text(encoding="utf-8") == before


@needs_ffmpeg
def test_sizes_only_fixes_marked_objects_only(tmp_path, monkeypatch):
    r2, path, old_size = _setup_channel(tmp_path, monkeypatch)
    # f0..f2 re-encoded (marked), f3 left untouched (stereo 128k, not marked)
    ra.run(_run_args(no_state=True, limit=3))
    marked = [i for i in range(4) if r2.head_object("b", f"f{i}.mp3")["Metadata"].get(ra.MARKER_KEY)]
    assert len(marked) == 3
    assert ra.run(_run_args(sizes_only=True, workers=3)) == 0
    entries = json.loads(path.read_text(encoding="utf-8"))
    for i in range(4):
        real = r2.head_object("b", f"f{i}.mp3")["ContentLength"]
        if i in marked:
            assert entries[i]["file_size"] == real < old_size
        else:
            assert entries[i]["file_size"] == old_size  # unmarked: untouched
    assert "file_size" not in entries[4]
    # idempotent
    snap = path.read_text(encoding="utf-8")
    assert ra.run(_run_args(sizes_only=True)) == 0
    assert path.read_text(encoding="utf-8") == snap


@needs_ffmpeg
def test_sizes_only_dry_run_writes_nothing(tmp_path, monkeypatch):
    r2, path, _ = _setup_channel(tmp_path, monkeypatch)
    ra.run(_run_args(no_state=True))
    before = path.read_text(encoding="utf-8")
    assert ra.run(_run_args(sizes_only=True, dry_run=True)) == 0
    assert path.read_text(encoding="utf-8") == before


@needs_ffmpeg
def test_workers_3_same_result_as_workers_1(tmp_path, monkeypatch):
    results = {}
    for w in (1, 3):
        sub = tmp_path / f"w{w}"
        sub.mkdir()
        r2, path, _ = _setup_channel(sub, monkeypatch)
        assert ra.run(_run_args(workers=w)) == 0  # legacy single-phase: updates entries
        sizes = {k: len(v["Body"]) for k, v in r2.objects.items() if k.endswith(".mp3")}
        log = [json.loads(line) for k, v in r2.objects.items() if k.startswith(ra.LOG_PREFIX)
               for line in v["Body"].decode().splitlines()]
        results[w] = (sizes, json.loads(path.read_text(encoding="utf-8")),
                      sorted(r["key"] for r in log), sorted(set(r["status"] for r in log)))
    assert results[1] == results[3]
    assert results[3][3] == ["ok"] and len(results[3][2]) == 4


@needs_ffmpeg
def test_limit_respected_with_workers(tmp_path, monkeypatch):
    r2, path, _ = _setup_channel(tmp_path, monkeypatch)
    ra.run(_run_args(no_state=True, workers=3, limit=2))
    done = [i for i in range(4) if r2.head_object("b", f"f{i}.mp3")["Metadata"].get(ra.MARKER_KEY)]
    assert len(done) == 2


@needs_ffmpeg
def test_max_minutes_stops_submitting_but_inflight_finish(tmp_path, monkeypatch):
    r2, path, _ = _setup_channel(tmp_path, monkeypatch)
    # budget exhausted right after the first submission
    import types
    calls = iter([0.0, 0.0] + [10_000.0] * 500)  # t0, first check, then over budget
    monkeypatch.setattr(ra, "time", types.SimpleNamespace(time=lambda: next(calls)))
    ra.run(_run_args(no_state=True, workers=2, max_minutes=1))
    done = [i for i in range(4) if r2.head_object("b", f"f{i}.mp3")["Metadata"].get(ra.MARKER_KEY)]
    assert 1 <= len(done) < 4
