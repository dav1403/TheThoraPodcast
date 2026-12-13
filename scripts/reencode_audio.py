"""Re-encode the published MP3s of ONE channel to a lower mono bitrate, in place.

Steps 2-3 of docs/PLAN-REENCODAGE-AUDIO.md. The courses were encoded at 128k
stereo (a music bitrate); speech is comfortable at 64k mono, which halves the
R2 storage bill.

For every entry of ``feeds/<slug>.entries.json`` whose ``audio_url`` lives on
our R2 bucket:

1. derive the R2 key from ``audio_url`` (same rule as ``reprocess_trim.py``);
2. skip it if it is already done (our marker in the object metadata, or ffprobe
   says mono at <= the target bitrate) — so a run can be re-launched and resumes
   where the previous one stopped;
3. download, encode with libmp3lame (``-ac 1 -ar 44100 -b:a <N>k
   -map_metadata 0``), then CHECK before replacing anything: decodable by
   ffprobe, duration within +-1 s of the original, strictly smaller. Any failed
   check keeps the original;
4. (``--backup``) copy the original to ``_reencode/backup/<same key>``;
5. re-upload under the SAME key (so the same public URL, RSS guid, platform
   links) with the original Content-Type / Cache-Control / metadata;
6. update ``file_size`` (the RSS ``<enclosure length>``) in the entries.json.
   Nothing else in the entry is touched. The RSS XML itself is rebuilt from the
   entries by the pipeline at its next run (``build_rss_feed`` runs for every
   channel on every run).

One JSON line per file goes to ``_reencode/log/<YYYY-MM-DD>.jsonl`` in R2 (in
``--dry-run`` it is only printed), and a summary is printed at the end (also
appended to $GITHUB_STEP_SUMMARY in GitHub Actions).

``--dry-run`` downloads, encodes and runs every check, but uploads nothing and
writes no state (entries.json is left untouched).

Two phases, so the state lease is held only for minutes (not for the hours of
encoding, which would block feed ingestion):

* ENCODE (``--no-state``): downloads, encodes, checks, uploads (with the
  ``ttp-reencode`` metadata marker), verifies the uploaded size. entries.json
  is only READ (read-only partial pull) to list the audio keys; no lease, no
  state write. ``--workers N`` files run concurrently.
* SIZES (``--sizes-only``): no download. For each entry whose R2 object carries
  the marker, HEAD it and set ``file_size`` to the real ContentLength. Run it on
  an entries.json pulled under the lease and push it back (see
  .github/workflows/reencode_audio.yml). Idempotent: lost/late pushes are
  healed by the next sizes pass.

Without either flag (legacy single-phase), process_entry also updates
file_size in the local entries.json. This script never touches the state in R2.

USAGE
    py scripts/reencode_audio.py --channel rav-liran-ishai --dry-run
    py scripts/reencode_audio.py --channel rav-liran-ishai --backup --limit 50 --no-state --workers 4
    py scripts/reencode_audio.py --channel rav-liran-ishai --sizes-only

Env: R2_ENDPOINT_URL, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_BUCKET_NAME,
R2_PUBLIC_URL (same as the pipeline).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from pathlib import Path

FEEDS_DIR = Path("feeds")
LOG_PREFIX = "_reencode/log/"
BACKUP_PREFIX = "_reencode/backup/"
# Object metadata key stamped on every re-encoded file (lets a resumed run skip
# a done file with a HEAD instead of a download + ffprobe).
MARKER_KEY = "ttp-reencode"
DURATION_TOLERANCE_SEC = 1.0
# ffprobe reports a CBR 64k MP3 as ~64000 b/s, but the container-level figure
# can drift by a few hundred b/s (ID3 tag, Xing frame): 2 % slack on the skip test.
BITRATE_SLACK = 1.02
LOG_FLUSH_EVERY = 25
# Serialises every in-memory mutation / dump of the entries list across workers.
ENTRIES_LOCK = threading.Lock()


# --------------------------------------------------------------------------
# Pure helpers (unit-tested, no ffmpeg / R2)
# --------------------------------------------------------------------------

def r2_key_from_url(audio_url: str, public_base: str) -> str | None:
    """Derive the R2 object key from a stored public audio_url.

    Same rule as ``reprocess_trim.r2_key_from_url``. Copied rather than
    imported: importing reprocess_trim pulls in process_podcasts, which needs
    yt_dlp / feedgen, exits without YOUTUBE_API_KEY and creates feeds/ and
    tmp_audio/ in the cwd at import time.
    """
    prefix = public_base.rstrip("/") + "/"
    if audio_url and audio_url.startswith(prefix):
        return audio_url[len(prefix):]
    return None


def parse_ffprobe(data: dict | None) -> dict | None:
    """Normalise ``ffprobe -show_format -show_streams -of json`` output.

    Returns {"duration": float, "bit_rate": int, "channels": int, "codec": str}
    for the first audio stream, or None if there is no decodable audio.
    """
    if not data:
        return None
    streams = [s for s in data.get("streams") or [] if s.get("codec_type") == "audio"]
    if not streams:
        return None
    st = streams[0]
    fmt = data.get("format") or {}

    def _num(*vals, cast=float):
        for v in vals:
            try:
                if v not in (None, "", "N/A"):
                    return cast(float(v))
            except (TypeError, ValueError):
                continue
        return cast(0)

    duration = _num(fmt.get("duration"), st.get("duration"))
    if duration <= 0:
        return None
    return {
        "duration": round(duration, 3),
        "bit_rate": _num(st.get("bit_rate"), fmt.get("bit_rate"), cast=int),
        "channels": _num(st.get("channels"), cast=int),
        "codec": st.get("codec_name") or "",
    }


def needs_reencode(probe: dict | None, target_kbps: int) -> bool:
    """True unless the file is already mono at <= the target bitrate."""
    if not probe:
        # Unknown / undecodable original: do not touch it (nothing safe to do).
        return False
    if probe.get("channels") != 1:
        return True
    bit_rate = probe.get("bit_rate") or 0
    if bit_rate <= 0:
        return True
    return bit_rate > target_kbps * 1000 * BITRATE_SLACK


def marked_done(metadata: dict | None, target_kbps: int) -> bool:
    """True if the object carries our marker at a bitrate <= the target."""
    val = (metadata or {}).get(MARKER_KEY, "")
    # "mono-64k"
    try:
        kbps = int(val.rsplit("-", 1)[1].rstrip("k"))
    except (IndexError, ValueError):
        return False
    return val.startswith("mono-") and kbps <= target_kbps


def marker_value(target_kbps: int) -> str:
    return f"mono-{int(target_kbps)}k"


def check_result(old_probe: dict | None, new_probe: dict | None,
                 old_size: int, new_size: int) -> tuple[bool, str]:
    """Decide whether the re-encoded file may replace the original.

    Returns (ok, status). Every check must pass: decodable, duration within
    +-DURATION_TOLERANCE_SEC of the original, strictly smaller.
    """
    if not old_probe:
        return False, "fail_original_undecodable"
    if not new_probe or new_size <= 0:
        return False, "fail_undecodable"
    if abs(new_probe["duration"] - old_probe["duration"]) > DURATION_TOLERANCE_SEC:
        return False, "fail_duration"
    if not new_size < old_size:
        return False, "fail_not_smaller"
    return True, "ok"


def set_file_size(entries: list[dict], audio_url: str, new_size: int) -> int:
    """Write ``file_size`` on every entry pointing at ``audio_url``.

    Only that field changes (added if it was missing). Returns how many entries
    were updated.
    """
    n = 0
    with ENTRIES_LOCK:
        for e in entries:
            if e.get("audio_url") == audio_url:
                e["file_size"] = int(new_size)
                n += 1
    return n


def dump_entries(entries: list[dict]) -> str:
    """Same serialisation as process_podcasts.save_feed_entries."""
    return json.dumps(entries, indent=2, ensure_ascii=False)


def build_encode_cmd(src: Path, dst: Path, bitrate_kbps: int) -> list[str]:
    return ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-i", str(src), "-vn", "-map_metadata", "0",
            "-ac", "1", "-ar", "44100", "-c:a", "libmp3lame", "-b:a", f"{int(bitrate_kbps)}k",
            str(dst)]


def summarize(records: list[dict]) -> dict:
    by_status: dict[str, int] = {}
    before = after = 0
    for r in records:
        by_status[r["status"]] = by_status.get(r["status"], 0) + 1
        if r["status"] in ("ok", "dry_run_ok") and r.get("old_size") and r.get("new_size"):
            before += r["old_size"]
            after += r["new_size"]
    saved_pct = round(100.0 * (before - after) / before, 1) if before else 0.0
    return {"files": len(records), "by_status": by_status, "bytes_before": before,
            "bytes_after": after, "saved_pct": saved_pct}


def summary_markdown(channel: str, summary: dict, dry_run: bool, bitrate: int) -> str:
    mb = lambda b: f"{b / 1e6:,.1f} MB"  # noqa: E731
    lines = [f"## Réencodage audio — `{channel}` ({'DRY-RUN' if dry_run else 'réel'}, {bitrate}k mono)",
             "", "| Statut | Fichiers |", "|---|---|"]
    for status, n in sorted(summary["by_status"].items()):
        lines.append(f"| {status} | {n} |")
    lines += ["", f"Fichiers remplacés (ou remplaçables en dry-run) : "
                  f"{mb(summary['bytes_before'])} → {mb(summary['bytes_after'])} "
                  f"(**-{summary['saved_pct']} %**)", ""]
    return "\n".join(lines)


# --------------------------------------------------------------------------
# ffmpeg / R2 side
# --------------------------------------------------------------------------

def ffprobe(path: Path) -> dict | None:
    res = subprocess.run(["ffprobe", "-v", "error", "-show_format", "-show_streams",
                          "-of", "json", str(path)], capture_output=True, text=True)
    if res.returncode != 0:
        return None
    try:
        return parse_ffprobe(json.loads(res.stdout or "{}"))
    except json.JSONDecodeError:
        return None


def get_r2_client():
    """Same client as process_podcasts.get_r2_client (the one that uploaded the
    audio). Kept identical on purpose: the R2_ENDPOINT_URL secret carries a
    path component, so keys resolve exactly as they did at upload time. Do NOT
    swap for site_state.r2_client (which strips that path) for audio keys.
    """
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        endpoint_url=os.environ["R2_ENDPOINT_URL"],
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
        config=Config(signature_version="s3v4", connect_timeout=30, read_timeout=300,
                      max_pool_connections=64,
                      retries={"max_attempts": 5, "mode": "adaptive"}),
        region_name="auto",
    )


def _transfer_config():
    from boto3.s3.transfer import TransferConfig
    return TransferConfig(multipart_threshold=8 * 1024 * 1024, max_concurrency=4)


def upload(client, bucket: str, path: Path, key: str, head: dict, metadata: dict) -> None:
    extra = {"ContentType": head.get("ContentType") or "audio/mpeg", "Metadata": metadata}
    for src, dst in (("CacheControl", "CacheControl"), ("ContentDisposition", "ContentDisposition"),
                     ("ContentLanguage", "ContentLanguage")):
        if head.get(src):
            extra[dst] = head[src]
    client.upload_file(str(path), bucket, key, ExtraArgs=extra, Config=_transfer_config())


class R2Log:
    """Read-modify-write of the day's JSONL (R2 has no append). Single writer:
    the workflow holds the state lease."""

    def __init__(self, client, bucket: str, day: str):
        self.client, self.bucket = client, bucket
        self.key = f"{LOG_PREFIX}{day}.jsonl"
        self.base: bytes | None = None
        self.lines: list[str] = []

    def add(self, record: dict) -> None:
        self.lines.append(json.dumps(record, ensure_ascii=False))

    def flush(self) -> None:
        if not self.lines:
            return
        if self.base is None:
            try:
                self.base = self.client.get_object(Bucket=self.bucket, Key=self.key)["Body"].read()
            except Exception as exc:  # NoSuchKey on the first run of the day
                code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
                if code not in ("NoSuchKey", "404", "NotFound"):
                    raise
                self.base = b""
        body = self.base + ("\n".join(self.lines) + "\n").encode("utf-8")
        self.client.put_object(Bucket=self.bucket, Key=self.key, Body=body,
                               ContentType="application/x-ndjson; charset=utf-8")


def process_entry(client, bucket: str, key: str, entry: dict, entries: list[dict],
                  args, workdir: Path) -> dict:
    rec: dict = {"key": key, "video_id": entry.get("video_id"), "channel": args.channel,
                 "at": datetime.now(timezone.utc).replace(microsecond=0).isoformat()}
    head = client.head_object(Bucket=bucket, Key=key)
    old_size = int(head.get("ContentLength") or 0)
    metadata = dict(head.get("Metadata") or {})
    rec["old_size"] = old_size

    if marked_done(metadata, args.bitrate):
        rec["status"] = "skip_done"
        if (not args.dry_run and not getattr(args, "no_state", False)
                and entry.get("file_size") != old_size):
            # Replaced by an earlier run whose state push never happened.
            set_file_size(entries, entry["audio_url"], old_size)
            rec["status"] = "skip_done_size_fixed"
        return rec

    src = workdir / "orig.mp3"
    dst = workdir / "new.mp3"
    client.download_file(bucket, key, str(src))
    old_probe = ffprobe(src)
    rec["old_duration"] = old_probe and old_probe["duration"]
    rec["old_bitrate"] = old_probe and old_probe["bit_rate"]
    rec["old_channels"] = old_probe and old_probe["channels"]

    if not needs_reencode(old_probe, args.bitrate):
        rec["status"] = "skip_already_low" if old_probe else "fail_original_undecodable"
        return rec

    res = subprocess.run(build_encode_cmd(src, dst, args.bitrate), capture_output=True, text=True)
    new_size = dst.stat().st_size if res.returncode == 0 and dst.exists() else 0
    new_probe = ffprobe(dst) if new_size else None
    rec["new_size"] = new_size
    rec["new_duration"] = new_probe and new_probe["duration"]
    rec["new_bitrate"] = new_probe and new_probe["bit_rate"]
    rec["new_channels"] = new_probe and new_probe["channels"]
    if res.returncode != 0:
        rec["ffmpeg_error"] = (res.stderr or "")[-500:]

    ok, status = check_result(old_probe, new_probe, old_size, new_size)
    if not ok:
        rec["status"] = status
        return rec
    if args.dry_run:
        rec["status"] = "dry_run_ok"
        return rec

    if args.backup:
        try:
            upload(client, bucket, src, BACKUP_PREFIX + key, head, metadata)
        except Exception as exc:
            rec["status"] = "fail_backup"
            rec["error"] = str(exc)[:300]
            return rec

    new_meta = dict(metadata)
    new_meta[MARKER_KEY] = marker_value(args.bitrate)
    upload(client, bucket, dst, key, head, new_meta)
    after = client.head_object(Bucket=bucket, Key=key)
    if int(after.get("ContentLength") or 0) != new_size:
        rec["status"] = "fail_upload_size_mismatch"
        rec["uploaded_size"] = int(after.get("ContentLength") or 0)
        return rec
    if not getattr(args, "no_state", False):
        set_file_size(entries, entry["audio_url"], new_size)
    rec["status"] = "ok"
    return rec


def _setup(args):
    """Common prelude: entries, public base, bucket, client. Returns None on error."""
    entries_path = FEEDS_DIR / f"{args.channel}.entries.json"
    if not entries_path.exists():
        print(f"::error::{entries_path} not found (restore the state first: site_state.py pull)")
        return None
    entries: list[dict] = json.loads(entries_path.read_text(encoding="utf-8"))
    public_base = os.environ.get("R2_PUBLIC_URL", "").rstrip("/")
    if not public_base:
        print("::error::R2_PUBLIC_URL not set: cannot derive R2 keys")
        return None
    return entries_path, entries, public_base, os.environ["R2_BUCKET_NAME"], get_r2_client()


def _write_summary(md: str) -> None:
    step = os.environ.get("GITHUB_STEP_SUMMARY")
    if step:
        with open(step, "a", encoding="utf-8") as fh:
            fh.write(md + "\n")


def _work(client, bucket, key, entry, entries, args) -> dict:
    """One file in its own temp dir (runs in a worker thread)."""
    with tempfile.TemporaryDirectory(prefix="reenc-") as tmp:
        try:
            return process_entry(client, bucket, key, entry, entries, args, Path(tmp))
        except Exception as exc:
            return {"key": key, "video_id": entry.get("video_id"), "channel": args.channel,
                    "status": "error", "error": f"{type(exc).__name__}: {exc}"[:300]}


def run_sizes(args) -> int:
    """--sizes-only: no download. For each entry whose R2 object carries our
    marker, set file_size to the real ContentLength. Fast (one HEAD per file)."""
    t0 = time.time()
    prep = _setup(args)
    if prep is None:
        return 1
    entries_path, entries, public_base, bucket, client = prep
    print(f"=== reencode_audio --sizes-only — {args.channel} {'(dry-run)' if args.dry_run else ''} ===")
    todo, seen = [], set()
    for entry in entries:
        key = r2_key_from_url(entry.get("audio_url", ""), public_base)
        if key and key not in seen:
            seen.add(key)
            todo.append((key, entry))

    def check(item):
        key, entry = item
        try:
            head = client.head_object(Bucket=bucket, Key=key)
        except Exception as exc:
            return key, entry, "error", f"{type(exc).__name__}: {exc}"[:200]
        if not marked_done(dict(head.get("Metadata") or {}), args.bitrate):
            return key, entry, "not_marked", 0
        size = int(head.get("ContentLength") or 0)
        if size > 0 and entry.get("file_size") != size:
            return key, entry, "fix", size
        return key, entry, "same", size

    counts = {"fix": 0, "same": 0, "not_marked": 0, "error": 0}
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        for key, entry, status, val in pool.map(check, todo):
            counts[status] += 1
            if status == "fix":
                set_file_size(entries, entry["audio_url"], val)
            elif status == "error":
                print(json.dumps({"key": key, "status": "error", "error": val}))
    if counts["fix"] and not args.dry_run:
        with ENTRIES_LOCK:
            entries_path.write_text(dump_entries(entries), encoding="utf-8")
    minutes = round((time.time() - t0) / 60, 1)
    print(json.dumps({"channel": args.channel, "mode": "sizes-only", **counts, "minutes": minutes}))
    _write_summary(f"## Tailles — `{args.channel}` : {counts['fix']} corrigée(s), {counts['same']} déjà bonnes, "
                   f"{counts['not_marked']} non réencodée(s), {counts['error']} erreur(s) · {minutes} min\n")
    return 1 if counts["error"] else 0


def run(args) -> int:
    if args.sizes_only:
        return run_sizes(args)
    t0 = time.time()
    prep = _setup(args)
    if prep is None:
        return 1
    entries_path, entries, public_base, bucket, client = prep
    no_state = args.no_state or args.dry_run
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    log = None if args.dry_run else R2Log(client, bucket, day)

    mode = "DRY-RUN (no upload, no state write)" if args.dry_run else \
        f"APPLY{' + backup' if args.backup else ''}{' (no state)' if args.no_state else ''}"
    print(f"=== reencode_audio — {args.channel} — {args.bitrate}k mono — {mode} — {args.workers} worker(s) ===")

    records: list[dict] = []
    seen: set[str] = set()
    attempts = no_key = 0
    stopped = ""
    pending: set = set()

    def drain(block: bool) -> None:
        """Collect finished futures (main thread only: journal + entries writes)."""
        nonlocal attempts, pending
        if not pending:
            return
        done, pending = wait(pending, timeout=None if block else 0, return_when=FIRST_COMPLETED)
        for fut in done:
            rec = fut.result()
            if not rec["status"].startswith("skip_done"):
                attempts += 1
            records.append(rec)
            print(json.dumps(rec, ensure_ascii=False))
            if log is not None:
                log.add(rec)
                if not no_state and rec["status"] in ("ok", "skip_done_size_fixed"):
                    # Persist progress after each replaced file (resumable).
                    with ENTRIES_LOCK:
                        entries_path.write_text(dump_entries(entries), encoding="utf-8")
                if len(log.lines) % LOG_FLUSH_EVERY == 0:
                    log.flush()

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        for entry in entries:
            key = r2_key_from_url(entry.get("audio_url", ""), public_base)
            if not key:
                no_key += 1
                continue
            if key in seen:
                continue
            seen.add(key)
            # Keep at most `workers` files in flight; an in-flight file counts
            # as an attempt for the limit (a skip_done frees its slot again).
            while pending and (len(pending) >= args.workers or
                               (args.limit is not None and attempts + len(pending) >= args.limit)):
                drain(block=True)
            if args.limit is not None and attempts >= args.limit:
                stopped = f"limit {args.limit} reached"
                break
            if args.max_minutes and (time.time() - t0) > args.max_minutes * 60:
                stopped = f"time budget {args.max_minutes} min reached"
                break
            pending.add(pool.submit(_work, client, bucket, key, entry, entries, args))
            drain(block=False)
        while pending:  # in-flight files always finish
            drain(block=True)

    if log is not None:
        if not no_state and any(r["status"] in ("ok", "skip_done_size_fixed") for r in records):
            with ENTRIES_LOCK:
                entries_path.write_text(dump_entries(entries), encoding="utf-8")
        log.flush()

    summary = summarize(records)
    summary.update({"channel": args.channel, "no_r2_key": no_key, "stopped": stopped or "end of channel",
                    "minutes": round((time.time() - t0) / 60, 1), "workers": args.workers})
    print("=== summary ===")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    md = summary_markdown(args.channel, summary, args.dry_run, args.bitrate)
    md += f"\nArrêt : {summary['stopped']} · {summary['minutes']} min · {no_key} entrée(s) hors R2\n"
    _write_summary(md)
    errors = sum(n for s, n in summary["by_status"].items() if s == "error" or s.startswith("fail_upload"))
    return 1 if errors else 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--channel", required=True, help="channel slug (feeds/<slug>.entries.json)")
    p.add_argument("--limit", type=int, default=None,
                   help="max files examined beyond the already-done ones (default: all)")
    p.add_argument("--dry-run", action="store_true",
                   help="download + encode + checks, NO upload, NO state write")
    p.add_argument("--bitrate", type=int, default=64, help="target mono bitrate in kbps (default 64)")
    p.add_argument("--backup", action="store_true",
                   help=f"copy each original to {BACKUP_PREFIX}<key> before replacing it")
    p.add_argument("--max-minutes", type=float, default=0,
                   help="stop cleanly after this many minutes (0 = no limit), so the "
                        "workflow still pushes the state before its timeout")
    p.add_argument("--workers", type=int, default=4,
                   help="files processed concurrently (default 4)")
    p.add_argument("--no-state", action="store_true",
                   help="encode phase: never write entries.json (the sizes phase does it later, "
                        "under a short lease); the entries are only read to list the audio keys")
    p.add_argument("--sizes-only", action="store_true",
                   help="no download: set file_size to the real R2 ContentLength for every entry "
                        "whose object carries the re-encode marker")
    args = p.parse_args(argv)
    if args.workers < 1 or args.workers > 32:
        p.error("--workers must be between 1 and 32")
    if args.sizes_only and args.no_state:
        p.error("--sizes-only and --no-state are mutually exclusive")
    if args.bitrate < 16 or args.bitrate > 320:
        p.error("--bitrate must be between 16 and 320")
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
