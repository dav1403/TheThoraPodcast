"""Upcoming / live / ended / private videos: rules, then transitions run through
the real new-episode and backfill steps (tests/ingest_harness.py)."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from ingest_harness import World

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import video_availability as va  # noqa: E402

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)


def item(state="none", duration="PT10M", published="2026-12-22T09:00:00Z", title="T", status=None, **live):
    d = {"id": "v", "snippet": {"title": title, "publishedAt": published, "liveBroadcastContent": state},
         "contentDetails": {"duration": duration}}
    if live:
        d["liveStreamingDetails"] = live
    if status:
        d["status"] = status
    return d


# -- rules -----------------------------------------------------------------

@pytest.mark.parametrize("video, expected", [
    (item(), va.OK),
    (item("upcoming", "P0D", scheduledStartTime="2026-12-23T18:00:00Z"), va.UPCOMING),
    (item("upcoming", "P0D"), va.UPCOMING),
    (item("live", "P0D", actualStartTime="2026-12-22T11:00:00Z"), va.LIVE),
    (item("none", "P0D", actualEndTime="2026-12-22T11:30:00Z"), va.PROCESSING),
    (item("none", "PT1H2M", actualEndTime="2026-12-22T11:30:00Z"), va.OK),
    (item("none", "P0D", actualEndTime="2026-12-19T11:30:00Z"), va.OK),       # never wait for ever
    (item("none", "P0D", status={"uploadStatus": "uploaded"}), va.PROCESSING),
    (item("none", "PT5M", status={"uploadStatus": "uploaded"}), va.OK),
    (item(status={"privacyStatus": "private"}), va.ABSENT),
    (item(status={"uploadStatus": "rejected"}), va.ABSENT),
    (item(status={"privacyStatus": "unlisted"}), va.OK),
    (None, va.ABSENT),
    (item(title=""), va.INCOMPLETE),
    (item(published=""), va.INCOMPLETE),
    (item(published="n/a"), va.INCOMPLETE),
    # Missing details are not a reason to hold an ordinary video back.
    (item(duration=""), va.OK),
    ({"id": "v", "snippet": {"title": "T", "publishedAt": "2020-01-01T00:00:00Z"}}, va.OK),
])
def test_classify(video, expected):
    assert va.classify(video, NOW).status == expected


def test_next_check_follows_the_announced_date_but_at_most_a_day():
    soon = va.next_delay(va.UPCOMING, 1, NOW, NOW + timedelta(hours=3))
    assert soon == timedelta(hours=3, minutes=15)
    assert va.next_delay(va.UPCOMING, 1, NOW, NOW + timedelta(days=20)) == timedelta(days=1)
    assert va.next_delay(va.UPCOMING, 1, NOW, NOW - timedelta(days=709)) == timedelta(days=7)
    assert [va.next_delay(va.UPCOMING, n, NOW).total_seconds() / 3600 for n in (1, 2, 3, 9)] == [1, 2, 4, 24]


@pytest.mark.parametrize("message, expected", [
    ("ERROR: [youtube] G6QUYzGce_I: This live event has ended.", True),
    ("ERROR: [youtube] x: Premieres in 3 hours", True),
    ("ERROR: [youtube] x: This live event will begin in 2 days.", True),
    ("ERROR: [youtube] x: Failed to extract any player response", False),
    ("ERROR: [youtube] x: Video unavailable. This content isn't available.", False),
    ("Sign in to confirm you're not a bot", False),
])
def test_not_ready_errors_are_recognised(message, expected):
    assert va.is_not_ready_error(RuntimeError(message)) is expected


def test_unreadable_date_is_due_and_does_not_lose_the_video():
    st = {"todo": [], "deferred": {"v": {"status": "upcoming", "next_check": "?"}}}
    assert va.release_due(st, set(), NOW) == 1 and st["todo"] == ["v"]


# -- transitions through the real scripts ----------------------------------

@pytest.fixture
def world(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch, [{"slug": "a"}, {"slug": "b"}])
    w.seed("a")
    w.seed("b")
    w.recent_limit = 0     # only the backfill sees the videos, unless changed
    return w


def test_upcoming_then_live_then_ended_then_imported(world):
    world.add("v", "a", state="upcoming", duration="P0D",
              scheduledStartTime=world.now + timedelta(hours=2))
    assert world.run_backfill() == []
    assert world.state("a")["deferred"]["v"]["status"] == "upcoming"

    world.forward(hours=2, minutes=30)
    world.add("v", "a", state="live", duration="P0D", actualStartTime=world.now)
    assert world.run_backfill() == [] and world.state("a")["deferred"]["v"]["status"] == "live"

    world.forward(hours=2)
    world.add("v", "a", duration="P0D", actualEndTime=world.now - timedelta(minutes=10))
    assert world.run_backfill() == [] and world.state("a")["deferred"]["v"]["status"] == "processing"

    world.forward(hours=2)
    world.add("v", "a", duration="PT1H", actualEndTime=world.now - timedelta(hours=2))
    assert world.run_backfill() == ["v"]
    assert "deferred" not in world.state("a") and world.entries("a").count("v") == 1
    world.forward(days=8)
    assert world.run_backfill() == []          # imported once


def test_the_new_episode_step_imports_it_first_and_the_wait_is_closed(world):
    world.add("v", "a", state="upcoming", scheduledStartTime=world.now + timedelta(days=5))
    world.run_backfill()
    world.recent_limit = 100
    world.forward(hours=1)
    world.add("v", "a", duration="PT1H")       # brought forward by the channel
    assert world.run_new() == ["v"]
    assert world.run_backfill() == [] and world.entries("a").count("v") == 1
    world.forward(days=2)
    assert world.run_backfill() == [] and "deferred" not in world.state("a")


def test_upcoming_then_cancelled_is_closed_after_several_days(world):
    world.add("v", "a", state="upcoming", scheduledStartTime=world.now + timedelta(hours=2))
    world.run_backfill()
    world.remove("v")
    for _ in range(3):
        world.forward(days=1, hours=1)
        world.run_backfill()
        assert "v" not in world.processed("a")
    world.forward(days=1, hours=1)
    world.run_backfill()
    assert "v" in world.processed("a") and "deferred" not in world.state("a")
    assert world.attempts == []


def test_temporarily_unavailable_video_comes_back(world):
    """The previous rule closed it for good after two checks 15 s apart."""
    world.add("v", "a", age_h=9000)
    world.set_state({"a": {"todo": ["v"], "last_scan": "2026-12-06T11:00:00", "yt_video_count": 1}})
    world.remove("v")
    assert world.run_backfill() == [] and "v" not in world.processed("a")
    world.restore("v")
    world.forward(days=1, hours=1)
    assert world.run_backfill() == ["v"]


def test_ended_live_refused_by_the_downloader_costs_no_slot_then_is_imported(world):
    world.add("v", "a", duration="PT1H", actualEndTime=world.now)
    world.add("h", "b", age_h=9000)
    world.download_errors["v"] = "ERROR: [youtube] v: This live event has ended."
    assert world.run_backfill(1) == ["h"]      # the only slot went to a real download
    del world.download_errors["v"]
    world.forward(hours=2)
    assert world.run_backfill(1) == ["v"]


def test_endless_refusal_is_bounded_and_the_video_is_never_lost(world, capsys):
    """12 checks further and further apart, then one a week: no slot used, no
    burst of attempts, and still importable (rule changed by TTP-04-B)."""
    world.add("v", "a", duration="PT1H", actualEndTime=world.now)
    world.download_errors["v"] = "This live event has ended."
    for _ in range(40):
        world.run_backfill()
        world.forward(hours=13)
    out = capsys.readouterr().out
    assert "Giving up on v" not in out and "Re-queued v" not in out
    assert len(world.attempts) <= 16
    assert "v" not in world.processed("a")
    del world.download_errors["v"]
    world.forward(days=7)
    assert world.run_backfill() == ["v"]


def test_new_episode_step_free_attempts_are_bounded(world):
    world.recent_limit = 100
    for i in range(8):
        world.add(f"v{i}", "a")
        world.download_errors[f"v{i}"] = "This live event has ended."
    world.run_new(30)
    assert world.budget_left == 30 - (8 - world.pp.NOT_READY_FREE_ATTEMPTS)


def test_same_video_presented_again_is_checked_once_until_its_date(world):
    world.add("v", "a", state="upcoming", scheduledStartTime=world.now + timedelta(hours=20))
    world.run_backfill()
    for _ in range(10):                        # ten runs before the announced date
        world.forward(hours=1)
        calls = world.api_calls
        world.run_backfill()
        assert world.api_calls == calls
    assert world.state("a")["deferred"]["v"]["checks"] == 1


def test_no_pause_and_other_channels_are_served(world):
    for i in range(12):
        world.add(f"p{i}", "a", state="upcoming")
    world.add("small", "b", age_h=9000)
    assert world.run_backfill(1) == ["small"] and world.sleeps == 0


def test_incomplete_metadata_is_retried_not_lost(world):
    world.add("v", "a", age_h=9000)
    world.videos["v"]["item"]["snippet"]["publishedAt"] = ""
    assert world.run_backfill() == []
    world.add("v", "a", age_h=9000)
    world.forward(hours=2)
    assert world.run_backfill() == ["v"]


def test_a_queue_written_by_the_previous_code_is_read(world):
    world.add("old", "a", age_h=9000)
    world.add("soon", "a", state="upcoming")
    world.set_state({"a": {"todo": ["soon", "old"], "miss_counts": {"gone": 1},
                           "last_scan": "2026-12-06T11:00:00", "yt_video_count": 3}})
    assert world.run_backfill() == ["old"]
    assert list(world.state("a")["deferred"]) == ["soon"] and "miss_counts" not in world.state("a")
