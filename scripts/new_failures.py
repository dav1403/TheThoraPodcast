"""New videos whose download/upload failed during this run.

Why: the ingestion watchdog only knew the HISTORICAL backlog
(backfill_state.json, refreshed by a scan at most weekly once a channel is
complete). When that backlog is empty and every new video fails (yt-dlp
broken, R2 unreachable), process_podcasts.py logs the error and goes on: the
watchdog saw "0 pending" and never alerted (found while closing #77).

Auth/403 failures are not recorded here: they raise their own issue
("YouTube auth error"), one alert per cause.

Only videos younger than MAX_AGE_DAYS count. A breakdown always hits recent
videos (~30 published per day on working days), whereas a single video YouTube
refuses for good (members only, ended live without replay) must not alert
forever; older gaps are the backfill's job.

Stdlib only. Ledger: JSON {video_id: published}, run-scoped in /tmp like
/tmp/pre_run_counts.json.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

ENV_VAR = "TTP_NEW_FAILURES_FILE"
DEFAULT_PATH = "/tmp/new_video_failures.json"
MAX_AGE_DAYS = 3


def _path() -> Path:
    return Path(os.environ.get(ENV_VAR) or DEFAULT_PATH)


def reset() -> None:
    _path().unlink(missing_ok=True)


def load() -> dict[str, str]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def record(video_id: str, published: str) -> None:
    data = load()
    data[video_id] = published
    _path().write_text(json.dumps(data), encoding="utf-8")


def recent(failures: dict[str, str], now: datetime | None = None) -> set[str]:
    """Ids young enough to count. An unreadable date counts (doubt -> alert)."""
    now = now or datetime.now(timezone.utc)
    out = set()
    for vid, published in failures.items():
        try:
            age = (now - datetime.fromisoformat(str(published).replace("Z", "+00:00"))).total_seconds()
        except (TypeError, ValueError):
            age = 0
        if age <= MAX_AGE_DAYS * 86400:
            out.add(vid)
    return out
