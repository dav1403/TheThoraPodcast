"""Total hours announced on the site: a sum of real durations (audit SUX-09)."""
import json

import pytest


@pytest.mark.parametrize("raw,secs", [
    (1801, 1801), (1801.9, 1801), ("1801", 1801), ("30:01", 1801), ("1:02:03", 3723),
    (0, 0), (-5, 0), (None, 0), ("", 0), ("abc", 0), ("1:xx", 0), (True, 0),
    (float("nan"), 0), (float("inf"), 0), ([], 0),
])
def test_duration_formats(gen, raw, secs):
    assert gen.duration_secs({"duration_secs": raw}) == secs


def test_missing_key(gen):
    assert gen.duration_secs({}) == 0


def test_total_is_the_real_sum(gen):
    eps = [{"duration_secs": d} for d in (600, "10:00", 7200)]
    assert gen.total_duration_secs(eps) == 8400


def test_total_withheld_when_too_many_durations_are_unknown(gen):
    known = [{"duration_secs": 60}] * 99
    assert gen.total_duration_secs(known + [{}]) == 99 * 60
    assert gen.total_duration_secs(known + [{}, {}]) == 0
    assert gen.total_duration_secs([]) == 0


def test_home_json_hours_match_the_feeds(gen, fixture_workdir, all_data, speakers, entries_cache):
    gen.build_home_json(all_data, speakers, entries_cache, len(all_data), 0)
    stats = json.loads((fixture_workdir / "home.json").read_text(encoding="utf-8"))["stats"]
    expected = sum(int(e["duration_secs"]) for _, entries in all_data for e in entries)
    assert stats["duration_secs"] == expected > 0
    assert stats["duration_secs_fr"] + stats["duration_secs_he"] == expected
