"""Totals and artwork on the pages TTP-03 left out (themes, paracha, bein hametsarim)."""
import json
import re

import pytest

from .site_harness import FIXTURES
from .test_player_resume import ID, SAVED, play_from, pos, seed, wait_playing  # noqa: F401

PAGES = ["themes.html", "paracha.html", "bein-hametsarim.html"]
HEADER = "document.getElementById('header-stats')?.textContent || ''"


def header(page, url):
    page.goto(url)
    page.wait_for_function(f"/\\d/.test({HEADER})", timeout=15000)
    page.wait_for_timeout(300)
    return page.evaluate(HEADER)


def hours(text):
    m = re.search(r"~(\d+)", text)
    return int(m[1]) if m else None


@pytest.mark.parametrize("lang", ["all", "fr", "he"])
@pytest.mark.parametrize("path", PAGES)
def test_same_hours_as_the_home_page(page, base, path, lang):
    seed(page, base, ttp_course_lang=lang)
    assert hours(header(page, f"{base}/{path}")) == hours(header(page, f"{base}/index.html"))


def test_unknown_durations_show_no_hours(page, base):
    def strip(route):
        r = route.fetch()
        route.fulfill(response=r, json=[{k: v for k, v in e.items() if k != "duration_secs"} for e in r.json()])
    page.route("**/feeds/*.entries.json*", strip)
    for path in PAGES:
        assert hours(header(page, f"{base}/{path}")) is None, path


@pytest.mark.parametrize("path", ["index.html", "rabbins.html", "derniers-cours.html", "mes-favoris.html",
                                  "themes.html", "paracha.html", "bein-hametsarim.html", "rav-test-un.html"])
def test_missing_artwork_is_not_asked_for_again_and_again(page, base, path):
    asked = []
    page.on("request", lambda r: asked.append(r.url.split("?")[0]) if re.search(r"\.(png|webp|jpe?g)", r.url) else None)
    page.goto(f"{base}/{path}")
    page.wait_for_timeout(2500)
    for _ in range(4):
        page.mouse.wheel(0, 1500) if not page.context.browser.browser_type.name == "webkit" else \
            page.evaluate("scrollBy(0, 1500)")
        page.wait_for_timeout(200)
    before = len(asked)
    page.wait_for_timeout(1500)
    assert len(asked) - before == 0, asked[-3:]


@pytest.mark.parametrize("percent", [5, 25, 50, 89, 90, 99])
def test_resume_at_each_point_of_a_class(page, base, percent):
    """99 % is inside the last 10 seconds: the class starts over, not completed."""
    from .site_harness import AUDIO_SECS
    at = AUDIO_SECS * percent // 100
    seed(page, base, **{f"resume_{ID}": at})
    play_from(page, base, "episode")
    assert (pos(page) < 8) if percent == 99 else (at - 1 <= pos(page) <= at + 8)
    done = page.evaluate("dataLayer.map(a => [].slice.call(a)).filter(a => a[1] === 'audio_complete').length")
    assert done == 0
