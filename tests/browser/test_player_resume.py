"""Resume position and speed (audit TTP, anomalies SUX-01 and SUX-02).

Every case runs on the generated pages, with a silent 10-minute class.
"""
import json

import pytest

from .site_harness import AUDIO_SECS, fixture_entries

EPS = fixture_entries("rav-test-un")
EP, EP2 = EPS[-1], EPS[-2]          # newest first on the pages
ID, ID2 = EP["video_id"], EP2["video_id"]
SAVED = 300


def newest():
    return sorted(EPS, key=lambda e: e["published"], reverse=True)


def ep_url(page, base, ep):
    page.goto(f"{base}/rav-test-un.html")
    return base + "/" + page.evaluate(
        "id => document.querySelector(`[data-ep-id='${id}']`).closest('.episode, li')"
        ".querySelector('a[href*=\"-20\"]').getAttribute('href')", ep["video_id"]).lstrip("/")


def seed(page, base, **items):
    page.goto(f"{base}/reglages.html")
    page.evaluate("o => { for (const k in o) localStorage.setItem(k, o[k]); }",
                  {k: str(v) for k, v in items.items()})


def pos(page):
    return page.evaluate("TTPPlayer.audio().currentTime")


def rate(page):
    return page.evaluate("[TTPPlayer.audio().playbackRate, document.getElementById('ttp-speed-btn').textContent]")


def stored(page, vid=ID):
    return page.evaluate("id => parseInt(localStorage.getItem('resume_' + id) || '0', 10)", vid)


def wait_playing(page):
    try:
        page.wait_for_function("TTPPlayer.audio() && !TTPPlayer.audio().paused && TTPPlayer.audio().currentTime > 0"
                               " && !TTPPlayer.audio().seeking", timeout=8000)
    except Exception as exc:
        raise AssertionError("not playing: " + str(page.evaluate("""() => { const a = TTPPlayer.audio(); return a && {
            paused: a.paused, t: a.currentTime, ready: a.readyState, net: a.networkState, seeking: a.seeking,
            error: a.error && a.error.message, src: a.currentSrc.slice(-24), rate: a.playbackRate }; }"""))) from exc
    page.wait_for_timeout(500)


def seek(page, t):
    page.evaluate("t => { TTPPlayer.audio().currentTime = t; }", t)
    page.wait_for_function("t => Math.abs(TTPPlayer.audio().currentTime - t) < 3 && !TTPPlayer.audio().seeking", arg=t)
    page.wait_for_timeout(400)


def remember(page):
    """The bar writes what it plays every 4 s: wait for the first record."""
    page.wait_for_function("localStorage.getItem('ttp_now_playing')", timeout=7000)


def play_from(page, base, where):
    """Start class EP the way a listener does on each kind of page."""
    if where == "episode":
        page.goto(ep_url(page, base, EP))
        page.click("#ep-play-main")
    elif where == "rav":
        page.goto(f"{base}/rav-test-un.html")
        page.click(f".play-btn[data-ep-id='{ID}']")
    elif where == "home":
        page.goto(f"{base}/index.html")
        page.wait_for_selector(".recent-card, .hero-play")
        page.evaluate("id => { const i = recents.findIndex(r => r.video_id === id);"
                      " (i ? document.querySelector(`.recent-card[data-idx='${i}'] img`)"
                      "    : document.querySelector('.hero-play')).click(); }", ID)
    elif where == "latest":
        page.goto(f"{base}/derniers-cours.html")
        page.wait_for_selector(f".play-btn[data-ep-id='{ID}']")
        page.wait_for_timeout(300)      # a started class gets its "left" line 25 ms later: the row moves
        page.click(f".play-btn[data-ep-id='{ID}']")
    elif where == "favorites":
        url = ep_url(page, base, EP)
        page.evaluate("([id, u]) => localStorage.setItem('ttp_favorite_episodes',"
                      " JSON.stringify([{id: id, title: 'x', ch: 'y', url: u}]))", [ID, url])
        page.goto(f"{base}/mes-favoris.html")
        page.click("#favorites-section a.fav-card-title")
        page.click("#ep-play-main")
    elif where == "search":
        page.goto(f"{base}/index.html")
        page.wait_for_selector(".recent-card, .hero-play")
        page.fill("#search", EP["title"])
        page.click("#search-results a.search-result")
        page.click("#ep-play-main")
    wait_playing(page)


@pytest.mark.parametrize("where", ["episode", "rav", "home", "latest", "favorites", "search"])
def test_resume_from_every_entry_point(page, base, where):
    seed(page, base, **{f"resume_{ID}": SAVED})
    play_from(page, base, where)
    assert SAVED - 1 <= pos(page) <= SAVED + 8
    assert stored(page) >= SAVED - 1
    assert not page.js_errors


def test_resume_at_half_after_reload(page, base):
    play_from(page, base, "episode")
    seek(page, AUDIO_SECS / 2)
    page.reload()
    page.click("#ep-play-main")
    wait_playing(page)
    assert abs(pos(page) - AUDIO_SECS / 2) < 8


def test_new_class_starts_at_zero(page, base):
    play_from(page, base, "episode")
    assert pos(page) < 5


def test_restored_bar_resumes_at_the_exact_position(page, base):
    """5 min in, another page, then play on the bar."""
    play_from(page, base, "rav")
    seek(page, SAVED)
    remember(page)
    seek(page, SAVED + 40)          # inside the 4 s write throttle of the bar memory
    page.goto(f"{base}/index.html")
    page.click("#ttp-play-btn")
    wait_playing(page)
    assert SAVED + 38 <= pos(page) <= SAVED + 48


def test_restored_bar_then_same_class_from_the_list(page, base):
    play_from(page, base, "rav")
    seek(page, SAVED)
    remember(page)
    page.goto(f"{base}/rav-test-un.html")
    page.click(f".play-btn[data-ep-id='{ID}']")
    wait_playing(page)
    assert SAVED - 5 <= pos(page) <= SAVED + 8


def test_restored_bar_never_receives_the_position_of_another_class(page, base):
    """Bar restored on class 1, page plays class 2 through its own code."""
    play_from(page, base, "rav")
    seek(page, SAVED)
    remember(page)
    page.goto(f"{base}/derniers-cours.html")
    page.click(f".play-btn[data-ep-id='{ID2}']")
    wait_playing(page)
    assert pos(page) < 5            # not class 1's position either
    seek(page, 50)
    assert stored(page, ID) >= SAVED - 5
    assert 45 <= stored(page, ID2) <= 60


def test_switching_class_keeps_both_positions(page, base):
    play_from(page, base, "rav")
    seek(page, SAVED)
    page.click(f".play-btn[data-ep-id='{ID2}']")
    wait_playing(page)
    seek(page, 90)
    page.click(f".play-btn[data-ep-id='{ID}']")
    wait_playing(page)
    assert SAVED - 5 <= pos(page) <= SAVED + 8
    assert stored(page, ID2) >= 85


def test_browser_closed_and_reopened(browser, base, ctx, page):
    play_from(page, base, "episode")
    seek(page, SAVED)
    state = ctx.storage_state()
    from .site_harness import new_context
    again = new_context(browser, base, storage_state=state)
    try:
        p = again.new_page()
        play_from(p, base, "episode")
        assert SAVED - 5 <= pos(p) <= SAVED + 8
    finally:
        again.close()


def test_finished_class_restarts_at_zero(page, base):
    play_from(page, base, "episode")
    seek(page, AUDIO_SECS - 3)
    page.wait_for_function("TTPPlayer.audio().ended", timeout=9000)
    page.wait_for_timeout(200)
    assert stored(page) == 0
    page.reload()
    page.click("#ep-play-main")
    wait_playing(page)
    assert pos(page) < 5


@pytest.mark.parametrize("bad", [AUDIO_SECS + 5000, AUDIO_SECS - 1, "abc", "-40", "Infinity"])
def test_invalid_position_starts_at_zero(page, base, bad):
    """Class shortened since, or damaged value: play it, never jump to its end."""
    seed(page, base, **{f"resume_{ID}": bad})
    play_from(page, base, "episode")
    assert pos(page) < 5
    assert page.evaluate("!TTPPlayer.audio().ended")
    assert ID not in page.evaluate("localStorage.getItem('ttp_listened') || ''")


def test_deliberate_restart_is_respected(page, base):
    """Dragged back to 0, paused, played again: stays at the beginning."""
    seed(page, base, **{f"resume_{ID}": SAVED})
    play_from(page, base, "episode")
    page.evaluate("TTPPlayer.skip(-9999)")
    page.wait_for_timeout(300)
    page.click("#ttp-play-btn")
    page.click("#ep-play-main")
    wait_playing(page)
    assert pos(page) < 5
    page.reload()                   # and the old position does not come back
    page.click("#ep-play-main")
    wait_playing(page)
    assert pos(page) < 8


def test_restart_button_next_to_resume(page, base):
    seed(page, base, **{f"resume_{ID}": SAVED})
    page.goto(ep_url(page, base, EP))
    page.click(".resume-restart")
    wait_playing(page)
    assert pos(page) < 5
    assert page.locator(".resume-banner").count() == 0


def test_two_tabs_only_one_plays(ctx, page, base):
    play_from(page, base, "rav")
    other = ctx.new_page()
    other.goto(f"{base}/rav-test-un.html")
    other.click(f".play-btn[data-ep-id='{ID2}']")
    wait_playing(other)
    page.wait_for_function("TTPPlayer.audio().paused", timeout=3000)
    assert other.evaluate("TTPPlayer.isPlaying()")


def test_related_class_then_main_class_never_both(page, base):
    page.goto(ep_url(page, base, EP))
    page.click(".play-btn[data-ep-id]")
    wait_playing(page)
    page.click("#ep-play-main")
    page.wait_for_timeout(700)
    assert page.evaluate("[...document.querySelectorAll('audio')].filter(a => !a.paused).length") == 1


# ── speed ────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("speed", [1, 1.25, 1.5, 2])
@pytest.mark.parametrize("where", ["episode", "rav", "latest"])
def test_speed_is_real_on_every_page(page, base, speed, where):
    seed(page, base, playbackSpeed=speed)
    play_from(page, base, where)
    assert rate(page) == [speed, f"{speed}×"]


@pytest.mark.parametrize("speed", [1.25, 1.5, 2])
def test_speed_survives_navigation_on_the_bar(page, base, speed):
    seed(page, base, playbackSpeed=speed)
    play_from(page, base, "rav")
    seek(page, 60)
    remember(page)
    page.goto(f"{base}/index.html")
    page.click("#ttp-play-btn")
    wait_playing(page)
    assert rate(page) == [speed, f"{speed}×"]


def test_speed_after_class_change_and_autoplay(page, base):
    seed(page, base, playbackSpeed=2, ttp_autoplay_next="on")
    play_from(page, base, "rav")
    page.click(f".play-btn[data-ep-id='{ID2}']")
    wait_playing(page)
    assert rate(page) == [2, "2×"]
    src = page.evaluate("TTPPlayer.audio().src")
    seek(page, AUDIO_SECS - 3)
    page.wait_for_function("s => TTPPlayer.audio().src !== s && TTPPlayer.isPlaying()", arg=src, timeout=8000)
    page.wait_for_timeout(500)
    assert rate(page) == [2, "2×"]
