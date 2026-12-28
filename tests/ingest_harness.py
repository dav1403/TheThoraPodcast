"""Fake YouTube + fake storage to run the REAL ingestion code offline.

process_podcasts.main() and backfill_podcasts.main() run unmodified; only their
edges are replaced: the YouTube Data API (requests.get), the yt-dlp listing, the
audio download and the R2 calls. No network, no secret, nothing written outside
the temp directory. The heavy modules (yt-dlp, feedgen, boto3) are stubbed only
when they are not installed, so the suite also runs in the light CI job.
"""
from __future__ import annotations

import importlib
import json
import os
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
START = datetime(2026, 12, 6, 12, 0, 0, tzinfo=timezone.utc)


def _stub_missing_modules() -> None:
    def stub(name, **attrs):
        try:
            importlib.import_module(name)
        except ImportError:
            mod = types.ModuleType(name)
            mod.__dict__.update(attrs)
            sys.modules[name] = mod

    stub("requests", get=None, post=None)
    stub("yt_dlp", YoutubeDL=object)
    stub("feedgen")
    stub("feedgen.feed", FeedGenerator=object)
    stub("feedgen.ext")
    stub("feedgen.ext.base", BaseExtension=object)
    stub("lxml", etree=None)
    stub("boto3", client=lambda *a, **k: None)
    stub("botocore")
    stub("botocore.config", Config=object)
    stub("botocore.exceptions", ClientError=Exception)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class _Response:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


class World:
    """One simulated YouTube + the working directory of a pipeline run."""

    def __init__(self, tmp_path: Path, monkeypatch, channels: list[dict]):
        self.now = START
        self.root = tmp_path
        self.videos: dict[str, dict] = {}     # id -> {"channel", "item", "listed"}
        self.downloads: list[str] = []        # successful audio downloads
        self.attempts: list[str] = []         # every download attempt
        self.download_errors: dict[str, str] = {}
        self.api_error: str | None = None
        self.api_calls = 0
        self.sleeps = 0.0
        self.channels = [self._channel(c) for c in channels]
        monkeypatch.chdir(tmp_path)
        for key, val in {"YOUTUBE_API_KEY": "test", "GITHUB_TOKEN": "test",
                         "GITHUB_REPO": "test/test"}.items():
            monkeypatch.setenv(key, val)
        monkeypatch.setenv("TTP_CHANNEL_ERRORS_FILE", str(tmp_path / "errors.jsonl"))
        monkeypatch.syspath_prepend(str(SCRIPTS))
        _stub_missing_modules()
        self.pp = importlib.import_module("process_podcasts")
        self.bf = importlib.import_module("backfill_podcasts")
        Path("feeds").mkdir(exist_ok=True)
        Path("tmp_audio").mkdir(exist_ok=True)
        self._patch(monkeypatch)
        self.save_channels()

    # -- set-up ------------------------------------------------------------
    @staticmethod
    def _channel(cfg: dict) -> dict:
        slug = cfg["slug"]
        return {"youtube_channel_id": "UC" + slug, "podcast_author": slug,
                "podcast_email": "test@example.invalid", "enabled": True, **cfg}

    def save_channels(self) -> None:
        Path("channels.json").write_text(json.dumps(self.channels), encoding="utf-8")

    def _patch(self, mp) -> None:
        world = self

        class FakeDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return world.now if tz else world.now.replace(tzinfo=None)

            @classmethod
            def utcnow(cls):
                return world.now.replace(tzinfo=None)

        def download(url, out_dir, intro_trim_sec=0):
            vid = url.split("v=")[-1]
            world.attempts.append(vid)
            if vid in world.download_errors:
                raise RuntimeError(world.download_errors[vid])
            path = Path(out_dir) / f"{vid}.mp3"
            path.write_bytes(b"x" * 100)
            world.downloads.append(vid)
            return path, 600

        def sleep(seconds):
            world.sleeps += seconds

        def rss(channel_cfg, channel_info, entries, feed_path):
            Path(feed_path).write_text(json.dumps([e["video_id"] for e in entries]), encoding="utf-8")

        for mod in (self.pp, self.bf):
            mp.setattr(mod, "datetime", FakeDatetime)
            mp.setattr(mod, "download_audio", download)
            mp.setattr(mod, "upload_audio_to_r2", lambda p, name, retries=3: "https://audio.invalid/" + name)
            mp.setattr(mod, "asset_exists_in_r2", lambda name, video_id=None: None)
            mp.setattr(mod, "discover_channel_tab_ids", self._tab_ids)
            mp.setattr(mod, "build_rss_feed", rss)
        mp.setattr(self.pp.requests, "get", self._api)
        mp.setattr(self.pp.time, "sleep", sleep)   # same `time` module for both
        mp.setattr(self.pp, "BACKFILL_BUDGET_FILE", self.root / "backfill_budget")
        mp.setattr(self.pp, "_flag_auth_error_if_needed", lambda exc: None)
        mp.setattr(self.pp, "AUTH_FAILED", False)

    # -- YouTube -----------------------------------------------------------
    def add(self, vid: str, channel: str, *, age_h: float = 1, state: str = "none",
            duration: str = "PT10M", listed: bool = True, **live) -> None:
        """state = liveBroadcastContent; live = liveStreamingDetails fields."""
        item = {"id": vid,
                "snippet": {"title": "Cours " + vid, "description": "", "thumbnails": {},
                            "publishedAt": iso(self.now - timedelta(hours=age_h)),
                            "liveBroadcastContent": state},
                "contentDetails": {"duration": duration},
                "status": {"uploadStatus": "processed", "privacyStatus": "public"}}
        if live:
            item["liveStreamingDetails"] = {k: iso(v) for k, v in live.items()}
        self.videos[vid] = {"channel": "UC" + channel, "item": item, "listed": listed}

    def remove(self, vid: str) -> None:
        """Deleted / made private: gone from the listing and from the API."""
        self.hidden = getattr(self, "hidden", {})
        self.hidden[vid] = self.videos.pop(vid)

    def restore(self, vid: str) -> None:
        self.videos[vid] = self.hidden.pop(vid)

    def _tab_ids(self, channel_id, tabs=(), limit_per_tab=None):
        return self._ids(channel_id)

    def _ids(self, channel_id):
        vids = [(v["item"]["snippet"].get("publishedAt", ""), k) for k, v in self.videos.items()
                if v["channel"] == channel_id and v["listed"]]
        return [k for _, k in sorted(vids, reverse=True)]

    def _api(self, url, params=None, timeout=None, **_):
        self.api_calls += 1
        if self.api_error:
            return _Response({"error": {"message": self.api_error}})
        if "playlistItems" in url:
            cid = "UC" + url.split("playlistId=UU")[1].split("&")[0]
            return _Response({"items": [{"snippet": {"resourceId": {"videoId": v}}}
                                        for v in self._ids(cid)[: self.recent_limit]]})
        if "/channels" in url:
            return _Response({"items": [{"snippet": {"title": "T", "description": "D", "thumbnails": {}}}]})
        ids = params["id"].split(",")
        return _Response({"items": [self.videos[i]["item"] for i in ids if i in self.videos]})

    recent_limit = 100

    # -- runs --------------------------------------------------------------
    def seed(self, slug: str, vid: str = "") -> None:
        """Give a channel one existing entry (the backfill needs a feed)."""
        vid = vid or slug + "-old"
        Path(f"feeds/{slug}.entries.json").write_text(json.dumps([{
            "video_id": vid, "title": "Ancien", "description": "",
            "published": iso(START - timedelta(days=400)), "audio_url": "https://audio.invalid/x.mp3",
            "file_size": 1, "duration_secs": 60, "thumbnail": ""}]), encoding="utf-8")

    def _main(self, mod, *argv):
        old, sys.argv = sys.argv, ["x", *argv]
        try:
            mod.main()
        finally:
            sys.argv = old

    def run_new(self, budget: int = 30) -> list[str]:
        n = len(self.downloads)
        self.pp.AUTH_FAILED = False
        self._main(self.pp, "--budget", str(budget))
        return self.downloads[n:]

    def run_backfill(self, budget: int = 30) -> list[str]:
        n = len(self.downloads)
        self._main(self.bf, "--budget", str(budget))
        return self.downloads[n:]

    def forward(self, **kw) -> None:
        self.now += timedelta(**kw)

    # -- reads -------------------------------------------------------------
    @property
    def budget_left(self) -> int:
        return int((self.root / "backfill_budget").read_text())

    def state(self, slug: str) -> dict:
        return json.loads(Path("backfill_state.json").read_text(encoding="utf-8")).get(slug, {})

    def set_state(self, state: dict) -> None:
        Path("backfill_state.json").write_text(json.dumps(state), encoding="utf-8")

    def entries(self, slug: str) -> list[str]:
        p = Path(f"feeds/{slug}.entries.json")
        return [e["video_id"] for e in json.loads(p.read_text(encoding="utf-8"))] if p.exists() else []

    def processed(self, slug: str) -> list[str]:
        p = Path("processed.json")
        return json.loads(p.read_text(encoding="utf-8")).get(slug, []) if p.exists() else []
