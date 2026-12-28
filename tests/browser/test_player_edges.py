"""Player cases found by an independent review of TTP-03-B (TTP-04-A).

Each one loses or falsifies a position when it fails.
"""
import json
import os

import pytest

from . import site_harness as H
from .site_harness import AUDIO_SECS
from .test_player_resume import (EP, ID, ID2, SAVED, ep_url, play_from, pos, remember, seed, seek, stored,
                                 wait_playing)

MINUS15 = ".ttp-ctrls button >> nth=0"


@pytest.fixture
def listed(page):
    """The older pages only list tagged classes: tag every class of the fixtures."""
    def tag(r):
        resp = r.fetch()
        rows = [{**e, "tags": ["Daf Hayomi", "Chabbat"]} for e in resp.json()]
        r.fulfill(response=resp, body=json.dumps(rows, ensure_ascii=False))
    page.route("**/feeds/*.entries.json", tag)
    return page


def open_list(page, base, name):
    page.goto(f"{base}/{name}.html" + ("#Chabbat" if name == "themes" else ""))
    page.wait_for_selector(".play-btn", state="attached")
    page.wait_for_timeout(400)


def tap(page, name, vid):
    page.evaluate("""([n, v]) => { const s = n === 'themes'
        ? `.play-btn[data-gidx='${allEpisodes.findIndex(x => x.ep.video_id === v)}']` : `.play-btn[data-ep-id='${v}']`;
        document.querySelector(s).click(); }""", [name, vid])


def now_playing(page):
    return json.loads(page.evaluate("localStorage.getItem('ttp_now_playing')") or "{}").get("id")


def test_minus_15_on_a_restored_bar_keeps_the_position(page, base):
    play_from(page, base, "rav")
    seek(page, SAVED)
    remember(page)
    page.goto(f"{base}/index.html")
    page.wait_for_selector("#player.ttp-restored")

    page.click(MINUS15)
    page.wait_for_timeout(300)
    assert stored(page) >= SAVED - 1 and now_playing(page) == ID
    page.click("#ttp-play-btn")
    wait_playing(page)
    assert SAVED - 16 <= pos(page) <= SAVED - 5


def first_related(page):
    return page.locator(".play-btn[data-ep-id]").first.get_attribute("data-ep-id")


def test_class_started_again_from_the_related_list_resumes(page, base):
    url = ep_url(page, base, EP)
    page.goto(url)
    rel = first_related(page)
    page.goto(f"{base}/rav-test-un.html")
    page.evaluate("v => document.querySelector(`.play-btn[data-ep-id='${v}']`).click()", rel)
    wait_playing(page)
    seek(page, SAVED)
    remember(page)
    page.goto(url)
    page.click("#ep-play-main")
    wait_playing(page)
    page.evaluate("v => document.querySelector(`.play-btn[data-ep-id='${v}']`).click()", rel)
    wait_playing(page)
    assert SAVED - 1 <= pos(page) <= SAVED + 10
    assert stored(page, rel) >= SAVED - 1


@pytest.mark.parametrize("name", ["themes", "daf-hayomi"])
def test_closed_then_started_again(listed, base, name):
    seed(listed, base, **{f"resume_{ID}": SAVED})
    open_list(listed, base, name)
    tap(listed, name, ID)
    wait_playing(listed)
    listed.click("#player-close")
    listed.wait_for_timeout(300)
    assert not now_playing(listed)
    tap(listed, name, ID)
    wait_playing(listed)
    assert SAVED - 1 <= pos(listed) <= SAVED + 15


def test_daf_second_class_never_takes_the_position_of_the_first(listed, base):
    seed(listed, base, **{f"resume_{ID}": SAVED})
    open_list(listed, base, "daf-hayomi")
    listed.evaluate("""([a, b]) => { for (const v of [a, b])
        document.querySelector(`.play-btn[data-ep-id='${v}']`).click(); }""", [ID, ID2])
    wait_playing(listed)
    assert pos(listed) < 15 and stored(listed) == SAVED


def test_daf_saved_at_the_very_end_starts_over(listed, base):
    seed(listed, base, **{f"resume_{ID}": AUDIO_SECS - 4})
    open_list(listed, base, "daf-hayomi")
    tap(listed, "daf-hayomi", ID)
    wait_playing(listed)
    assert pos(listed) < 15
    assert ID not in (listed.evaluate("localStorage.getItem('ttp_listened')") or "")


def test_left_before_it_loaded_then_back(page, base, monkeypatch):
    """Slow network: main class, a related one before it loads, then the main one."""
    url = ep_url(page, base, EP)
    seed(page, base, **{f"resume_{ID}": SAVED})
    monkeypatch.setattr(H._Handler, "audio_delay", 1.5)
    page.goto(url, wait_until="domcontentloaded")
    rel = first_related(page)
    page.click("#ep-play-main")
    page.wait_for_timeout(200)
    page.evaluate("v => document.querySelector(`.play-btn[data-ep-id='${v}']`).click()", rel)
    wait_playing(page)
    monkeypatch.setattr(H._Handler, "audio_delay", 0)
    assert pos(page) < 15
    page.click("#ep-play-main")
    wait_playing(page)
    assert SAVED - 1 <= pos(page) <= SAVED + 15


def test_old_tab_does_not_take_the_place_of_the_last_class(ctx, page, base):
    play_from(page, base, "rav")
    seek(page, 100)
    remember(page)
    tab = ctx.new_page()
    tab.goto(f"{base}/rav-test-un.html")
    tab.click(f".play-btn[data-ep-id='{ID2}']")
    wait_playing(tab)
    seek(tab, 400)
    tab.wait_for_function("v => (localStorage.getItem('ttp_now_playing') || '').includes(v)", arg=ID2, timeout=8000)
    page.goto(f"{base}/reglages.html")
    page.wait_for_timeout(300)
    assert now_playing(page) == ID2
    assert json.loads(page.evaluate("localStorage.getItem('ttp_history')"))[0]["id"] == ID2


def test_same_class_further_on_in_another_tab(ctx, page, base):
    play_from(page, base, "rav")
    seek(page, 100)
    page.evaluate("TTPPlayer.audio().pause()")
    tab = ctx.new_page()
    tab.goto(f"{base}/rav-test-un.html")
    tab.click(f".play-btn[data-ep-id='{ID}']")
    wait_playing(tab)
    seek(tab, 400)
    tab.evaluate("TTPPlayer.audio().pause()")
    page.bring_to_front()
    page.click("#ttp-play-btn")
    wait_playing(page)
    assert 398 <= pos(page) <= 415


def test_no_resume_offer_in_the_last_seconds(page, base):
    url = ep_url(page, base, EP)
    seed(page, base, **{f"resume_{ID}": AUDIO_SECS - 6})
    page.goto(url)
    page.wait_for_function("document.getElementById('ep-audio').readyState >= 1", timeout=8000)
    page.wait_for_timeout(200)
    assert page.locator(".resume-banner").count() == 0


def test_storage_full_daf_still_lists_the_classes(listed, base):
    seed(listed, base)
    listed.evaluate("""() => { let i = 0; for (const n of [500000, 1000, 1])
        try { for (;;) localStorage.setItem('z' + i++, 'x'.repeat(n)); } catch (_) {} }""")
    open_list(listed, base, "daf-hayomi")
    assert listed.locator(".play-btn").count() > 0


def test_page_button_works_again_after_a_failure(listed, base):
    """Sound missing once, there the next time (the listener taps the same button)."""
    if os.environ.get("TTP_ENGINE", "chromium") != "chromium":
        pytest.skip("WebKit and Firefox: the sound cannot be intercepted")
    down = {"on": True}
    listed.route("**/*.mp3", lambda r: r.abort() if down["on"] else r.fallback())
    seed(listed, base, **{f"resume_{ID}": SAVED})
    open_list(listed, base, "themes")
    tap(listed, "themes", ID)
    listed.wait_for_selector("#player.ttp-failed")
    down["on"] = False
    tap(listed, "themes", ID)
    wait_playing(listed)
    assert SAVED - 1 <= pos(listed) <= SAVED + 15
