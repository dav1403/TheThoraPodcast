"""Behaviour of the ingestion that must NOT change (reference before TTP-03-C),
plus the reproduction of the December 2026 "upcoming video" defect."""
import pytest
from ingest_harness import World


@pytest.fixture
def world(tmp_path, monkeypatch, request):
    slugs = getattr(request, "param", ["a", "b"])
    w = World(tmp_path, monkeypatch, [s if isinstance(s, dict) else {"slug": s} for s in slugs])
    for c in w.channels:
        if c.get("source") != "rss":
            w.seed(c["slug"])
    return w


def test_new_video_is_imported_once_and_uses_one_slot(world):
    world.add("v1", "a")
    assert world.run_new(30) == ["v1"]
    assert world.budget_left == 29
    assert "v1" in world.entries("a") and "v1" in world.processed("a")
    assert world.run_new(30) == [] and world.budget_left == 30


def test_budget_is_respected_and_the_rest_is_imported_next_run(world):
    for i in range(5):
        world.add(f"v{i}", "a", age_h=i + 1)
    assert len(world.run_new(3)) == 3 and world.budget_left == 0
    assert len(world.run_new(3)) == 2


def test_zero_budget_downloads_nothing(world):
    world.add("v1", "a")
    assert world.run_new(0) == [] and world.run_backfill(0) == []


def test_backfill_serves_every_channel_in_turn(world):
    for i in range(20):
        world.add(f"big{i}", "a", age_h=5000 + i)
    world.add("small", "b", age_h=6000)
    assert "small" in world.run_backfill(2)


def test_historical_video_is_imported_by_the_backfill(world):
    world.add("old1", "a", age_h=24 * 900)
    assert world.run_backfill(5) == ["old1"] and "old1" in world.entries("a")


@pytest.mark.parametrize("world", [[{"slug": "a", "enabled": False}, {"slug": "r", "source": "rss"}]],
                         indirect=True)
def test_disabled_and_rss_channels_are_never_read_on_youtube(world):
    world.add("v1", "a")
    world.add("v2", "r")
    assert world.run_new() == [] and world.run_backfill() == []


def test_auth_error_keeps_the_budget_for_later(world):
    world.add("v1", "a")
    world.download_errors["v1"] = "Sign in to confirm you're not a bot"
    world.run_new(30)
    assert world.budget_left == 30 and "v1" not in world.processed("a")


def test_api_error_does_not_lose_the_video(world):
    world.set_state({"a": {"todo": ["old1"], "last_scan": "2026-12-06T11:00:00"},
                     "b": {"todo": [], "last_scan": "2026-12-06T11:00:00"}})
    world.add("old1", "a", age_h=9000)
    world.api_error = "quota"
    assert world.run_backfill(3) == []
    world.api_error = None
    assert world.run_backfill(3) == ["old1"]


@pytest.mark.xfail(strict=True, reason="December 2026 defect (744 slots lost on 49 runs), fixed by the next commit")
def test_upcoming_video_does_not_eat_the_backfill_budget(world):
    """rav-benayahu-shmueli, 22-27/12/2026: one premiere waiting in the queue took a
    slot at every pass, so another channel's history advanced at half speed."""
    world.add("soon", "a", state="upcoming", age_h=2)
    for i in range(40):
        world.add(f"h{i:02}", "b", age_h=5000 + i)
    assert len(world.run_backfill(30)) == 30
