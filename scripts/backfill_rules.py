"""Backfill scheduling rules — stdlib only, no I/O, so they can be unit-tested
without the ingest runtime (yt-dlp, requests) that backfill_podcasts.py loads.

Per-channel state (backfill_state.json[slug]):
  todo            ids found on YouTube but not in the feed yet (queue)
  last_scan       ISO time of the last full channel scan (yt-dlp listing)
  yt_video_count  ids on the channel at that scan
  fail_counts     {id: n} download failures of ids still queued
  failed          ids that failed MAX_DOWNLOAD_ATTEMPTS times (dropped from
                  the queue; a re-scan puts them back)
  deferred        ids that are live/upcoming, so not downloadable yet: out of
                  the queue until the next daily re-scan puts them back
"""
from __future__ import annotations

from datetime import datetime

RESCAN_DAYS = 7          # routine re-scan for new videos
GAP_RESCAN_DAYS = 1      # re-scan sooner when YouTube has more ids than we hold
MAX_DOWNLOAD_ATTEMPTS = 3


def _days_since(iso: str, now: datetime) -> float | None:
    try:
        return (now - datetime.fromisoformat(iso)).total_seconds() / 86400
    except (TypeError, ValueError):
        return None


def scan_due(ch_state: dict, n_done: int, now: datetime) -> bool:
    """Should the channel be re-scanned now?  (`todo` must be empty/None.)

    n_done = distinct ids of the channel already handled (processed.json ∪ feed).
    A channel whose last scan saw more ids than we handled has videos that were
    dropped (failed downloads) or appeared since: re-scan daily instead of weekly
    so they are retried quickly. Incident 30/11/2026: 15 rav-dan-tzarfati videos
    failed in one run (transient yt-dlp error) and were silently dropped.
    """
    todo = ch_state.get("todo")
    if todo:
        return False
    if todo is None or not ch_state.get("last_scan"):
        return True
    days = _days_since(ch_state["last_scan"], now)
    if days is None:
        return True
    if days >= RESCAN_DAYS:
        return True
    yt_count = ch_state.get("yt_video_count")
    gap = isinstance(yt_count, int) and yt_count > n_done
    retry = gap or bool(ch_state.get("failed")) or bool(ch_state.get("deferred"))
    return retry and days >= GAP_RESCAN_DAYS


def is_done(ch_state: dict, n_done: int, now: datetime) -> bool:
    """Nothing for the backfill to do on this channel in this run."""
    return ch_state.get("todo") == [] and not scan_due(ch_state, n_done, now)


def history_complete(ch_state: dict, n_done: int) -> bool:
    """Whole history in the feed: scanned, queue empty, no given-up download,
    and nothing the last scan saw is unaccounted for (n_done = distinct ids in
    processed.json ∪ feed). The last test caught the 30/11/2026 case: ids
    dropped before backfill_rules existed left todo=[] with 176 of 190 handled.
    """
    yt_count = ch_state.get("yt_video_count")
    return bool(ch_state.get("last_scan")) and ch_state.get("todo") == [] \
        and not ch_state.get("failed") and not ch_state.get("deferred") \
        and not (isinstance(yt_count, int) and yt_count > n_done)


def record_deferred(ch_state: dict, video_id: str) -> None:
    """Take a live/upcoming video out of the queue until the next re-scan.

    Re-queueing it in the same run used up the whole backfill budget on one id
    (30 passes, ~11 min) and kept a backlog of 1 that raised the false
    "Ingestion a zero" alert of 02/01/2027 (issue #77: a scheduled live that
    never started).
    """
    ch_state["todo"] = [v for v in ch_state.get("todo") or [] if v != video_id]
    deferred = ch_state.setdefault("deferred", [])
    if video_id not in deferred:
        deferred.append(video_id)


def record_download_failure(ch_state: dict, video_id: str) -> bool:
    """Count a failed download. Re-queue the id at the end of `todo` until
    MAX_DOWNLOAD_ATTEMPTS, then move it to `failed`. Returns True if re-queued."""
    fails = ch_state.setdefault("fail_counts", {})
    fails[video_id] = fails.get(video_id, 0) + 1
    if fails[video_id] < MAX_DOWNLOAD_ATTEMPTS:
        ch_state["todo"] = [v for v in ch_state.get("todo") or [] if v != video_id] + [video_id]
        return True
    fails.pop(video_id, None)
    failed = ch_state.setdefault("failed", [])
    if video_id not in failed:
        failed.append(video_id)
    return False


def record_download_success(ch_state: dict, video_id: str) -> None:
    (ch_state.get("fail_counts") or {}).pop(video_id, None)
    if video_id in (ch_state.get("failed") or []):
        ch_state["failed"].remove(video_id)
