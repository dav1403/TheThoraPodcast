"""Is a YouTube video importable now, and if not, when to look again?

Stdlib only, no I/O, so the rules are unit-tested without the ingest runtime.

Why: the backfill re-queued an upcoming premiere at the end of its queue and
counted it as a used slot (+ a 15-30 s pause). While a channel had nothing else
in its queue, the same video took a slot at every pass: 744 slots lost over 49
runs between 06 and 27/12/2026, for four videos (audit TTP-01, INF-04).

A video that is not importable is now *deferred*: it leaves the queue, costs no
slot, and comes back when its next check is due. It is never written to
processed.json on that ground, so an ended live is imported as usual.

Per-channel state (backfill_state.json[slug]["deferred"]), additive - the
previous code ignores it and finds the videos again at its next scan:
  {video_id: {"status", "first_seen", "since", "checks", "next_check"}}
  first_seen  first time it was deferred, whatever the reason
  since       start of the current status
  checks      number of checks that found this status
Dates are naive UTC ISO strings, like the rest of backfill_state.json.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

OK = "ok"
UPCOMING = "upcoming"        # premiere or live announced, not started
LIVE = "live"                # on air
PROCESSING = "processing"    # just ended / uploaded, audio not available yet
INCOMPLETE = "incomplete"    # the API answered without a title or a date
ABSENT = "absent"            # deleted, private... or a passing API gap

HOUR, DAY = timedelta(hours=1), timedelta(days=1)

# A video without a duration this long after its end is handed to the
# downloader anyway: waiting for ever would lose it.
PROCESSING_MAX = timedelta(hours=48)
# Absent videos are given up only after several checks over several days. The
# previous rule (2 misses) could be met within one run, 15 s apart.
ABSENT_MIN_CHECKS = 3
ABSENT_MIN_AGE = timedelta(hours=72)
# After this many "not ready" checks the recording will probably never exist: it
# is tried once a week, for ever. Not lost, and no longer a daily cost.
NOT_READY_MAX_CHECKS = 12
# Each refusal is a real yt-dlp call: beyond this many per run they take a slot
# and a pause again, so a series of them cannot look like a robot to YouTube.
NOT_READY_FREE_PER_RUN = 5
# An event never started a month after its date is looked at weekly.
STALE_AFTER = timedelta(days=30)


@dataclass(frozen=True)
class Availability:
    status: str
    scheduled: datetime | None = None   # aware UTC, upcoming videos only

    @property
    def ok(self) -> bool:
        return self.status == OK


def parse_utc(value) -> datetime | None:
    """ISO string -> aware UTC datetime (a naive value is UTC). None if invalid."""
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _has_duration(value) -> bool:
    return bool(re.search(r"[1-9]", value or ""))


def classify(item: dict | None, now: datetime) -> Availability:
    """Availability of one item of videos.list (parts snippet, contentDetails,
    status, liveStreamingDetails; the last two may be missing).

    Cautious both ways: only an explicit signal defers a video. When the live or
    status details are missing, an ordinary video stays importable, as before.
    """
    if not item:
        return Availability(ABSENT)
    snippet = item.get("snippet") or {}
    live = item.get("liveStreamingDetails") or {}
    status = item.get("status") or {}
    broadcast = snippet.get("liveBroadcastContent", "none")

    if status.get("privacyStatus") == "private" or \
            status.get("uploadStatus") in ("deleted", "failed", "rejected"):
        return Availability(ABSENT)
    if broadcast == "upcoming":
        return Availability(UPCOMING, parse_utc(live.get("scheduledStartTime")))
    if broadcast == "live":
        return Availability(LIVE)
    published = parse_utc(snippet.get("publishedAt"))
    if not snippet.get("title") or published is None:
        return Availability(INCOMPLETE)
    # `uploaded` = still being encoded; live details without a duration = the
    # recording of a live that has just ended is not ready.
    if (live or status.get("uploadStatus") == "uploaded") and \
            not _has_duration((item.get("contentDetails") or {}).get("duration")):
        since = parse_utc(live.get("actualEndTime")) or published
        if now - since < PROCESSING_MAX:
            return Availability(PROCESSING)
    return Availability(OK)


_NOT_READY = re.compile(
    r"live event (has ended|will begin)|premieres? (in|will begin)|"
    r"live stream recording is not available|video is still being processed", re.I)


def is_not_ready_error(exc) -> bool:
    """yt-dlp refused because the recording is not available yet: nothing was
    downloaded and a later attempt can succeed (4 cases in December 2026)."""
    return bool(_NOT_READY.search(str(exc)))


def _backoff(checks: int, cap: timedelta) -> timedelta:
    return min(HOUR * 2 ** min(max(checks - 1, 0), 10), cap)


def next_delay(status: str, checks: int, now: datetime, scheduled: datetime | None = None) -> timedelta:
    if status == UPCOMING and scheduled is not None:
        if scheduled > now:
            # At most a day ahead: an event can be moved forward or cancelled.
            return min(scheduled - now + timedelta(minutes=15), DAY)
        if now - scheduled > STALE_AFTER:
            return 7 * DAY
        # Overdue: the wait follows the delay, not the number of past checks. An
        # event announced months ago has dozens of them and starts late too.
        return min(max(now - scheduled, HOUR / 2), DAY)
    if status == LIVE:
        return _backoff(checks, 6 * HOUR)
    if status == PROCESSING:
        if checks > NOT_READY_MAX_CHECKS:
            return 7 * DAY
        return _backoff(checks, 12 * HOUR)
    if status == ABSENT:
        return DAY
    return _backoff(checks, DAY)


def defer(ch_state: dict, video_id: str, availability: Availability, now: datetime) -> dict:
    """Take the video out of the queue until its next check. Returns its record."""
    now = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    stamp = now.replace(tzinfo=None).isoformat(timespec="seconds")
    ch_state["todo"] = [v for v in ch_state.get("todo") or [] if v != video_id]
    old = (ch_state.get("deferred") or {}).get(video_id) or {}
    same = old.get("status") == availability.status
    checks = (int(old.get("checks") or 0) if same else 0) + 1
    rec = {
        "status": availability.status,
        "first_seen": old.get("first_seen") or stamp,
        "since": (old.get("since") if same else None) or stamp,
        "checks": checks,
        "next_check": (now + next_delay(availability.status, checks, now, availability.scheduled))
        .replace(tzinfo=None).isoformat(timespec="seconds"),
    }
    ch_state.setdefault("deferred", {})[video_id] = rec
    return rec


def forget(ch_state: dict, video_id: str) -> None:
    deferred = ch_state.get("deferred") or {}
    deferred.pop(video_id, None)
    if not deferred:
        ch_state.pop("deferred", None)


def confirmed_absent(rec: dict, now: datetime) -> bool:
    now = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    since = parse_utc(rec.get("since"))
    return rec.get("status") == ABSENT and rec.get("checks", 0) >= ABSENT_MIN_CHECKS \
        and since is not None and now - since >= ABSENT_MIN_AGE


def waiting_ids(ch_state: dict) -> set[str]:
    return set(ch_state.get("deferred") or {})


def release_due(ch_state: dict, done: set, now: datetime) -> int:
    """Put the videos whose check is due at the head of the queue and drop those
    imported meanwhile (the new-episode step sees them too). Their record stays
    until the check, so the history of a status survives. Returns the number
    released. An unreadable date counts as due."""
    now = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    for vid in [v for v in ch_state.get("deferred") or {} if v in done]:
        forget(ch_state, vid)
    due = [v for v, rec in (ch_state.get("deferred") or {}).items()
           if (parse_utc((rec or {}).get("next_check")) or now) <= now]
    if due and ch_state.get("todo") is not None:
        ch_state["todo"] = due + [v for v in ch_state["todo"] if v not in due]
        return len(due)
    return 0
