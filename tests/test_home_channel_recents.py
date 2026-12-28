"""home.json `channel_recents`: every channel can feed "Mon fil" (audit SUX-10)."""
import json
from collections import Counter

import pytest


@pytest.fixture
def home(gen, fixture_workdir, all_data, speakers, entries_cache):
    gen.build_home_json(all_data, speakers, entries_cache, len(all_data), 0)
    return json.loads((fixture_workdir / "home.json").read_text(encoding="utf-8"))


def test_every_channel_and_language_is_covered(home):
    rows = home["recents"] + home["channel_recents"]
    for ch in home["channels"]:
        for lang in ("fr", "he"):
            if ch.get(f"count_{lang}"):
                assert any(r["slug"] == ch["slug"] and r["lang"] == lang for r in rows), (ch["slug"], lang)


def test_capped_without_duplicates_nor_hitat(gen, home):
    rows = home["channel_recents"]
    per = Counter((r["slug"], r["lang"]) for r in rows)
    assert max(per.values(), default=0) <= gen.HOME_CHANNEL_RECENTS_COUNT
    urls = [r["url"] for r in home["recents"] + rows]
    assert len(urls) == len(set(urls))
    assert not any("HITAT DU JOUR" in r["title"].upper() for r in rows)


def test_same_row_shape_as_recents(home):
    for r in home["channel_recents"]:
        assert set(r) >= {"slug", "ch_name", "title", "published", "url", "lang"}
