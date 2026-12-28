"""Independent review (TTP-04-B): transitions the first test-suite left out."""
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from ingest_harness import World

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import video_availability as va  # noqa: E402
from ingest_harness import START as NOW  # noqa: E402

UP = va.Availability


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch, [{"slug": "a"}, {"slug": "b"}])
    w.seed("a"); w.seed("b")
    return w


def test_a_late_start_after_a_long_wait_is_still_looked_at_soon():
    """Announced 3 months ahead = ~90 daily checks. The event starts 20 min late:
    the number of past checks must not push the next one a day away."""
    state, now, when = {"todo": []}, NOW, NOW + timedelta(days=90)
    while now < when + timedelta(minutes=20):
        rec = va.defer(state, "v", UP(va.UPCOMING, when), now)
        now = max(va.parse_utc(rec["next_check"]), now + timedelta(minutes=1))
    rec = va.defer(state, "v", UP(va.UPCOMING, when), now)
    assert va.parse_utc(rec["next_check"]) - now <= timedelta(hours=2)


def test_overdue_events_are_checked_less_and_less_but_never_dropped():
    waits = [va.next_delay(va.UPCOMING, 50, NOW, NOW - timedelta(hours=h)) for h in (0, 1, 6, 24, 72, 24 * 40)]
    assert waits == sorted(waits)
    assert waits[0] >= timedelta(minutes=30) and waits[-1] == timedelta(days=7)


def test_cancelled_then_published_again_is_imported(world):
    world.add("v", "a", state="upcoming", duration="P0D", scheduledStartTime=NOW + timedelta(hours=3))
    world.run_new(); world.run_backfill()
    world.remove("v"); world.forward(hours=4); world.run_new(); world.run_backfill()
    world.restore("v")
    world.videos["v"]["item"]["snippet"]["liveBroadcastContent"] = "none"
    world.videos["v"]["item"]["contentDetails"]["duration"] = "PT40M"
    world.forward(hours=24); world.run_new()
    assert world.entries("a").count("v") == 1


def test_many_simultaneous_lives_do_not_starve_another_channel(world):
    for i in range(40):
        world.add(f"l{i}", "a", state="live", duration="P0D", actualStartTime=NOW)
    for i in range(10):
        world.add(f"h{i}", "b", age_h=24 * 200 + i)
    done = world.run_backfill(10)
    assert len(done) == 10 and all(v.startswith("h") for v in done)


def test_mass_not_ready_recordings_do_not_hammer_youtube(world):
    """Each refusal is a real yt-dlp call: without a cap, 60 in a row, no pause."""
    for i in range(60):
        world.add(f"n{i}", "a", age_h=24 * 5 + i)
        world.download_errors[f"n{i}"] = "This live stream recording is not available."
    world.run_backfill(5)
    assert len(world.attempts) <= 20


def test_permanently_unavailable_recording_costs_little_over_a_month(world):
    world.add("x", "a", age_h=24 * 5)
    world.download_errors["x"] = "This live stream recording is not available."
    for _ in range(30 * 6):
        world.run_backfill(30); world.forward(hours=4)
    assert len(world.attempts) <= 60 and "x" not in world.processed("a")
    assert len(world.state("a").get("deferred", {})) <= 1


def test_api_outage_loses_nothing(world):
    world.add("v", "a", age_h=24 * 9)
    world.run_backfill(0)
    world.api_error = "backend error"
    world.run_backfill(3)
    world.api_error = None
    world.forward(hours=30); world.run_backfill(3)
    assert "v" in world.entries("a")


def test_deferred_survives_a_corrupt_date_and_a_restart(world):
    world.add("v", "a", age_h=24 * 9)
    world.set_state({"a": {"todo": [], "last_scan": "2026-12-06T11:00:00", "yt_video_count": 2,
                           "deferred": {"v": {"status": "live", "next_check": "n/a"}}}})
    world.run_backfill(3)
    assert "v" in world.entries("a") and "deferred" not in world.state("a")
