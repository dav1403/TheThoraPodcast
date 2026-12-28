"""Health record of the ingest pipeline: measured facts, no alert.

Written at the end of every full run of "Update Podcast Feeds" (best effort, it
never fails a run) as one small JSON object in R2, next to the state but outside
its prefix: writing it creates no state generation and no site deployment.

It answers, globally and per channel: when did it last work, what is the newest
course at the source and on TTP, what is missing, why. A channel that is silent
at the source is `quiet`, never a failure: every problem status needs a proof
(a course seen at the source and absent here, or a read that failed).

Channel status, first match wins:
  channel_error    the import step raised for this channel in this run
  source_error     the source could not be read
  import_failing   an importable course is missing and its download failed
  late             an importable course is missing for LATE_HOURS or more
  pending          an importable course is missing, still within the normal delay
  waiting          missing courses are upcoming / live / being processed / absent
  quiet            nothing missing, source silent for longer than its habit
  up_to_date       nothing missing
  suspended        import switched off for this channel (field "ingest")

Limits: the source is read through its public feed, i.e. the 15 newest videos
of a channel; older gaps are in `history_left`. A run stopped early by the gate
writes nothing: "is the pipeline alive" must be read from the GitHub runs
(cloudflare/scheduler/src/monitor.js), not from the age of this record alone.
The object is as public as the rest of the bucket: slugs, ids, dates, error
categories. No error text, no address, no key.

CLI:  record ...   (workflow)      show [--file F]   (table, read only)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import statistics
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import video_availability as availability  # noqa: E402

VERSION = 1
LATE_HOURS = 12
FRESH_WINDOW_DAYS = 3      # a course older than that when it arrives is history, not freshness
DELAYS_KEPT = 300
DELAYS_DAYS = 30
QUIET_MIN_DAYS = 21
PROBLEMS = ("channel_error", "source_error", "import_failing", "late")
YT_FEED = "https://www.youtube.com/feeds/videos.xml?channel_id="
UA = {"User-Agent": "TheTorahPodcast-health/1.0"}


def health_key() -> str:
    """`_state-health.json` in production, a staging key on a staging prefix."""
    return os.environ.get("TTP_STATE_PREFIX", "_state/").rstrip("/") + "-health.json"


# -- events of the run (written by the import scripts) -----------------------

def events_path() -> Path:
    return Path(os.environ.get("TTP_INGEST_EVENTS_FILE") or "/tmp/ingest_events.jsonl")


_CAUSES = (
    ("youtube_auth", r"sign in to confirm|not a bot|cookies|\b403\b|forbidden"),
    ("youtube_quota", r"quota"),
    ("not_ready", r"live event|premieres? (in|will)|recording is not available|still being processed"),
    ("refused", r"video unavailable|isn.t available|private video|removed|failed to extract|player response|"
                r"no video formats|\b429\b|too many requests"),
    ("network", r"timed? ?out|connection|temporar|\b50\d\b|resolve|reset by peer|ssl"),
    ("storage", r"s3|r2|putobject|upload|bucket"),
    ("audio", r"ffmpeg|empty|mp3|codec"),
)


def cause_of(error) -> str:
    """Category of an error. Never its text: the record is public."""
    text = str(error).lower()
    return next((name for name, pattern in _CAUSES if re.search(pattern, text)), "other")


def record_event(kind: str, slug: str, video_id: str = "", error="") -> None:
    """Best effort, never raises: observing must not break the import."""
    try:
        row = {"kind": kind, "slug": slug, "video_id": video_id, "cause": cause_of(error) if error else ""}
        with events_path().open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
    except Exception as exc:
        print(f"  [health] event not recorded ({type(exc).__name__})")


def load_events(path: Path | None = None) -> list[dict]:
    try:
        lines = (path or events_path()).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            row = json.loads(line)
            if isinstance(row, dict):
                out.append(row)
        except ValueError:
            continue
    return out


# -- reading the sources -----------------------------------------------------

def parse_youtube_feed(body: str) -> list[tuple[str, str]]:
    """[(video id, published)] of a channel's public feed. Raises if unusable."""
    out = []
    for block in body.split("<entry>")[1:]:
        vid = re.search(r"<yt:videoId>([^<]+)<", block)
        pub = re.search(r"<published>([^<]+)<", block)
        if vid and pub:
            out.append((vid[1], pub[1]))
    if not out:
        raise ValueError("empty feed")
    return out


def _get(url: str, timeout: int = 20) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def read_source(channel: dict) -> list[tuple[str, str]]:
    if channel.get("source") == "rss":
        import sync_rss_channels as srs
        _meta, entries = srs.parse_channel(srs.fetch_feed(channel["rss_url"]))
        return [(e["video_id"], e["published"]) for e in entries]
    return parse_youtube_feed(_get(YT_FEED + channel["youtube_channel_id"]).decode("utf-8", "replace"))


def read_sources(channels: list[dict], reader=read_source) -> dict:
    """{slug: {"items": [...]} | {"error": category}}"""
    def one(ch):
        for attempt in (1, 2):
            try:
                return ch["slug"], {"items": reader(ch)}
            except Exception as exc:
                err = {"error": "http" if "HTTP Error" in str(exc) else cause_of(exc)}
        return ch["slug"], err
    with ThreadPoolExecutor(max_workers=8) as ex:
        return dict(ex.map(one, channels))


def read_video_states(ids: list[str], now: datetime, api_key: str, get=_get) -> dict:
    """{id: {"status", "since"}}; {} without a key or on error (then `unknown`).
    One quota unit per 50 videos."""
    out: dict = {}
    if not api_key:
        return out
    for i in range(0, len(ids), 50):
        chunk = ids[i:i + 50]
        query = urllib.parse.urlencode({"part": "snippet,contentDetails,status,liveStreamingDetails",
                                        "id": ",".join(chunk), "key": api_key})
        try:
            data = json.loads(get("https://www.googleapis.com/youtube/v3/videos?" + query))
        except Exception as exc:
            print(f"::warning::health: video states not read ({type(exc).__name__})")
            continue
        items = {it.get("id"): it for it in data.get("items", [])}
        for vid in chunk:
            item = items.get(vid)
            out[vid] = {"status": availability.classify(item, now).status,
                        "since": ((item or {}).get("liveStreamingDetails") or {}).get("actualEndTime")}
    return out


# -- computation (pure) ------------------------------------------------------

def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


def _hours(a: datetime, b: datetime) -> float:
    return round((a - b).total_seconds() / 3600, 1)


def _dates(values) -> list[datetime]:
    return sorted(d for d in map(availability.parse_utc, values) if d)


def missing_items(items, have: set) -> list[tuple[str, str]]:
    return [(vid, pub) for vid, pub in items if vid not in have]


def is_quiet(dates: list[datetime], last: datetime | None, now: datetime) -> bool:
    """Silent for longer than 4 times its usual interval (at least 3 weeks)."""
    if last is None:
        return False
    recent = dates[-21:]
    gaps = [(b - a).total_seconds() / 86400 for a, b in zip(recent, recent[1:])]
    usual = statistics.median(gaps) if gaps else 7
    return (now - last).total_seconds() / 86400 > max(QUIET_MIN_DAYS, 4 * usual)


def channel_health(slug: str, *, source: dict | None, entries: list[dict], processed: set, bf: dict,
                   states: dict, events: list[dict], error: str, suspended: bool,
                   previous: dict, now: datetime) -> dict:
    entry_ids = {e.get("video_id") for e in entries}
    have = entry_ids | processed
    ttp_dates = _dates(e.get("published") for e in entries)
    failures = [e for e in events if e.get("slug") == slug and e.get("kind") == "failed"]
    items = (source or {}).get("items")
    prev_missing = {m["id"]: m for m in previous.get("missing") or []}

    missing = []
    for vid, pub in missing_items(items or [], have):
        st = states.get(vid) or {"status": "unknown"}
        since = max(_dates([pub, st.get("since")]), default=None)
        mine = [f for f in failures if f.get("video_id") == vid]
        old = prev_missing.get(vid) or {}
        missing.append({
            "id": vid, "published": pub, "status": st["status"],
            "age_h": max(_hours(now, since), 0) if since else None,
            "failures": int(old.get("failures") or 0) + len(mine),
            "cause": (mine[-1].get("cause") if mine else old.get("cause")) or "",
        })
    if items is None:             # source unread: what was missing still is, as far as we know
        missing = [m for m in prev_missing.values() if m["id"] not in have]

    ready = [m for m in missing if m["status"] == availability.OK]
    source_dates = _dates(pub for _vid, pub in items or [])
    source_last = source_dates[-1] if source_dates else availability.parse_utc(previous.get("source_last"))
    ttp_last = ttp_dates[-1] if ttp_dates else None
    streak = 0 if items is not None or suspended else int(previous.get("source_errors") or 0) + 1

    if suspended:
        status = "suspended"
    elif error:
        status = "channel_error"
    elif items is None:
        status = "source_error"
    elif any(m["failures"] for m in ready):
        status = "import_failing"
    elif any((m["age_h"] or 0) >= LATE_HOURS for m in ready):
        status = "late"
    elif ready or any(m["status"] == "unknown" for m in missing):
        status = "pending"
    elif missing:
        status = "waiting"
    elif is_quiet(ttp_dates, source_last, now):
        status = "quiet"
    else:
        status = "up_to_date"

    cause = error or (source or {}).get("error") or next((m["cause"] for m in ready if m["cause"]), "")
    todo, given_up = bf.get("todo") or [], bf.get("failed") or []
    waiting = availability.waiting_ids(bf)
    gap = int(bf.get("yt_video_count") or 0) - len(have | waiting)
    prev_status = previous.get("status")
    return {
        "status": status,
        "status_since": previous.get("status_since") if prev_status == status else _iso(now),
        "cause": cause,
        "source_last": _iso(source_last),
        "ttp_last": _iso(ttp_last),
        "lag_h": max((m["age_h"] or 0 for m in ready), default=0),
        "missing": sorted(missing, key=lambda m: m["published"], reverse=True),
        "source_errors": streak,
        "failures_run": len(failures),
        "episodes": len(entries),
        # Not summed: a queued id is also part of the count gap.
        "history_left": max(len(set(todo) | set(given_up)), gap, 0),
        "history_failed": len(given_up) + len(bf.get("fail_counts") or {}),
        "deferred": len(waiting),
    }


def _fingerprint(entries: list[dict]) -> str:
    """Order-free digest of the ids and titles."""
    acc = 0
    for e in entries:
        acc ^= int.from_bytes(hashlib.md5(f"{e.get('video_id')}|{e.get('title')}".encode()).digest()[:8], "big")
    return f"{len(entries)}:{acc:016x}"


def _percentile(values: list[float], q: float) -> float | None:
    v = sorted(values)
    return v[min(len(v) - 1, int(q * len(v)))] if v else None


def freshness(delays: list[dict]) -> dict:
    h = [d["h"] for d in delays]
    return {"n": len(h), "median_h": _percentile(h, .5), "p90_h": _percentile(h, .9), "p95_h": _percentile(h, .95),
            "under_3h": round(100 * sum(x < 3 for x in h) / len(h), 1) if h else None}


def build(previous: dict | None, *, now: datetime, run: dict, channels: list[dict], entries: dict,
          processed: dict, backfill: dict, sources: dict, states: dict, events: list[dict],
          errors: dict, feed_digests: dict, auth_error: bool = False) -> dict:
    """The new record from the files of the run and the previous record."""
    previous = previous if isinstance(previous, dict) and previous.get("version") == VERSION else {}
    old_ch, old_last = previous.get("channels") or {}, previous.get("last") or {}
    stamp = _iso(now)
    last = dict(old_last)
    last["run_started"], last["run_finished"] = run.get("started_at"), stamp
    if run.get("ok"):
        last["run_success"] = stamp
    window = now - timedelta(days=DELAYS_DAYS)
    delays = [d for d in previous.get("delays") or []
              if (availability.parse_utc(d.get("at")) or window) > window]
    out_ch: dict = {}
    seen_any = added_any = 0
    published = bool(run.get("published"))

    for ch in channels:
        slug = ch["slug"]
        prev = old_ch.get(slug) or {}
        ent = entries.get(slug) or []
        rec = channel_health(
            slug, source=sources.get(slug), entries=ent, processed=set(processed.get(slug) or []),
            bf=backfill.get(slug) or {}, states=states, events=events, error=errors.get(slug, ""),
            suspended=ch.get("ingest", True) is False, previous=prev, now=now)
        rec["fingerprint"] = _fingerprint(ent)
        rec["feed"] = feed_digests.get(slug, "")
        # What is on TTP but not yet published stays "not seen" for the next run.
        fresh_from = now - timedelta(days=FRESH_WINDOW_DAYS)
        fresh = {e["video_id"]: e["published"] for e in ent
                 if (availability.parse_utc(e.get("published")) or window) > fresh_from}
        rec["fresh_ids"] = sorted(fresh)
        if (sources.get(slug) or {}).get("items") and ch.get("source") != "rss":
            last["youtube_read"] = stamp
        new_missing = {m["id"] for m in rec["missing"]} - {m["id"] for m in prev.get("missing") or []}
        if prev:
            new = [v for v in fresh if v not in set(prev.get("fresh_ids") or [])]
            seen_any += len(new_missing) + len(new)
            if published:
                for vid in new:
                    end = (states.get(vid) or {}).get("since")
                    since = max(_dates([fresh[vid], end]))
                    delays.append({"slug": slug, "id": vid, "at": stamp, "h": max(_hours(now, since), 0)})
                grown = max(0, rec["episodes"] - int(prev.get("episodes") or 0))
                added_any += grown
                if grown and ch.get("source") != "rss":
                    last["audio_published"] = stamp
                if not grown and rec["fingerprint"] != prev.get("fingerprint"):
                    last["metadata_updated"] = stamp
                if rec["feed"] and rec["feed"] != prev.get("feed"):
                    last["feed_updated"] = stamp
        if prev and not published:       # keep the reference of what is really online
            rec["fresh_ids"], rec["episodes"] = prev.get("fresh_ids") or [], prev.get("episodes") or 0
            rec["fingerprint"], rec["feed"] = prev.get("fingerprint") or "", prev.get("feed") or ""
        out_ch[slug] = rec

    if seen_any:
        last["episode_detected"] = stamp
    if added_any:
        last["episode_imported"] = stamp
    if published and run.get("changed"):
        last["state_published"] = stamp   # the site deployment follows this
    active = [c for c in out_ch.values() if c["status"] != "suspended"]
    bad = [s for s, c in out_ch.items() if c["status"] in PROBLEMS]
    unread = sum(c["status"] == "source_error" for c in active)
    if auth_error or (active and unread * 2 >= len(active)):
        scope = "general_incident"
    elif not published:
        scope = "publication_interrupted"
    elif bad:
        scope = "partial_failure"
    elif added_any:
        scope = "working"
    else:
        scope = "working_nothing_new"
    delays = delays[-DELAYS_KEPT:]
    kinds = [e.get("kind") for e in events]
    return {
        "version": VERSION, "generated_at": stamp, "scope": scope, "problems": sorted(bad),
        "run": {**run, "added": added_any, "failed": kinds.count("failed"), "auth_error": auth_error},
        "last": last, "freshness": freshness(delays), "delays": delays, "channels": out_ch,
    }


# -- I/O ---------------------------------------------------------------------

def _load(path: Path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception:
        return default


def feed_digest(path: Path) -> str:
    try:
        body = path.read_bytes()
    except OSError:
        return ""
    return hashlib.md5(re.sub(rb"<(lastBuildDate|pubDate)>[^<]*</\1>", b"", body, count=2)).hexdigest()[:12]


def collect(root: Path, previous: dict | None, *, now: datetime, run: dict, reader=read_source,
            api_key: str = "") -> dict:
    channels = [c for c in _load(root / "channels.json", []) if c.get("enabled", True)]
    entries = {c["slug"]: _load(root / "feeds" / f"{c['slug']}.entries.json", []) or [] for c in channels}
    processed = _load(root / "processed.json", {}) or {}
    sources = read_sources([c for c in channels if c.get("ingest", True) is not False], reader)
    have = {s: {e.get("video_id") for e in ent} | set(processed.get(s) or []) for s, ent in entries.items()}
    ids = [vid for s, src in sources.items() for vid, _p in missing_items(src.get("items") or [], have[s])]
    try:
        import channel_errors
        errors = {e["slug"]: cause_of(e["error"]) for e in channel_errors.load()}
    except Exception:
        errors = {}
    return build(
        previous, now=now, run=run, channels=channels, entries=entries, processed=processed,
        backfill=_load(root / "backfill_state.json", {}) or {}, sources=sources,
        states=read_video_states(ids, now, api_key), events=load_events(), errors=errors,
        feed_digests={c["slug"]: feed_digest(root / "feeds" / f"{c['slug']}.xml") for c in channels},
        auth_error=Path("/tmp/auth_error").exists())


def table(rec: dict) -> str:
    rows = ["| Channel | Status | Source | TTP | Late (h) | Missing | Failures | History left | Cause |",
            "|---|---|---|---|---|---|---|---|---|"]
    order = {s: i for i, s in enumerate(PROBLEMS + ("pending", "waiting"))}
    for slug, c in sorted(rec["channels"].items(), key=lambda kv: (order.get(kv[1]["status"], 9), kv[0])):
        rows.append(f"| {slug} | {c['status']} | {(c['source_last'] or '-')[:16]} | {(c['ttp_last'] or '-')[:16]} | "
                    f"{c['lag_h']} | {len(c['missing'])} | {c['failures_run']} | {c['history_left']} | {c['cause']} |")
    return "\n".join([f"### Pipeline health: {rec['scope']}", "",
                      "Freshness (30 d): " + json.dumps(rec["freshness"]), "", *rows])


def cmd_record(args) -> int:
    try:
        import site_state
        now = datetime.now(timezone.utc)
        published = args.push_outcome == "success"
        try:
            started = _iso(datetime.fromtimestamp(Path(args.observed).stat().st_mtime, timezone.utc))
        except OSError:
            started = None
        root = Path(args.root)
        s3, bucket = site_state.r2_client(4)
        previous, _etag = site_state.get_json_with_etag(s3, bucket, health_key())
        import channel_errors
        run = {"id": os.environ.get("GITHUB_RUN_ID", ""), "started_at": started, "published": published,
               "changed": published and args.push_unchanged != "true",
               "ok": published and not channel_errors.load()}
        if not any((root / "feeds").glob("*.entries.json")):
            # Stopped before the state was restored: only the run facts are known.
            rec = {**(previous or {"version": VERSION, "channels": {}, "last": {}, "delays": [],
                                   "freshness": freshness([]), "problems": []})}
            rec.update(generated_at=_iso(now), run=run, scope="publication_interrupted",
                       last={**(rec.get("last") or {}), "run_started": started, "run_finished": _iso(now)})
        else:
            rec = collect(root, previous, now=now, run=run, api_key=os.environ.get("YOUTUBE_API_KEY", ""))
        site_state.put_json(s3, bucket, health_key(), rec)
        text = table(rec)
        print(text)
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
                fh.write(text + "\n")
    except Exception as exc:  # type only: the logs are public
        print(f"::warning::pipeline health record not written ({type(exc).__name__})")
    return 0


def cmd_show(args) -> int:
    rec = _load(Path(args.file), None)
    if rec is None:
        print("unreadable record", file=sys.stderr)
        return 1
    print(table(rec))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("record")
    r.add_argument("--root", default=".")
    r.add_argument("--observed", default="", help="file written by the gate at the start (start time)")
    r.add_argument("--push-outcome", default="")
    r.add_argument("--push-unchanged", default="")
    r.set_defaults(func=cmd_record)
    s = sub.add_parser("show")
    s.add_argument("--file", required=True)
    s.set_defaults(func=cmd_show)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
