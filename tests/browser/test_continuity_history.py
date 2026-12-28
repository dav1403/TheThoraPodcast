"""Autoplay, errors, GA4 events, "Reprendre l'écoute" (audit SUX-09)."""
import json

import pytest

from .site_harness import AUDIO_SECS
from .test_player_resume import (EP, EPS, ID, ID2, SAVED, ep_url, newest, play_from, pos,
                                 remember, seed, seek, stored, wait_playing)

END = AUDIO_SECS - 3


def history(page):
    return page.evaluate("JSON.parse(localStorage.getItem('ttp_history') || '[]')")


def events(page):
    """What gtag() queued: the real page function runs, only its script is blocked."""
    return page.evaluate("dataLayer.map(a => [].slice.call(a)).filter(a => a[0] === 'event'"
                         " && /^audio_/.test(a[1])).map(a => [a[1], a[2].ep_title])")


def resume_titles(page, base):
    page.goto(f"{base}/mes-favoris.html")
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(300)
    return page.locator("#resume-section .fav-card-title").all_inner_texts()


# ── continuity ───────────────────────────────────────────────────────────────
@pytest.mark.parametrize("path", ["rav-test-un.html", "derniers-cours.html"])
def test_end_of_class_plays_the_next_one(page, base, path):
    page.goto(f"{base}/{path}")
    page.click(f".play-btn[data-ep-id='{ID2}']")
    wait_playing(page)
    first = page.evaluate("TTPPlayer.meta().id")
    seek(page, END)
    page.wait_for_function("id => TTPPlayer.meta().id !== id && TTPPlayer.isPlaying()", arg=first, timeout=9000)
    assert page.evaluate("[...document.querySelectorAll('audio')].filter(a => !a.paused).length") == 1
    assert page.locator(".play-btn.playing").count() == 1


def test_autoplay_off_stops(page, base):
    seed(page, base, ttp_autoplay_next="off")
    page.goto(f"{base}/rav-test-un.html")
    page.click(f".play-btn[data-ep-id='{ID2}']")
    wait_playing(page)
    seek(page, END)
    page.wait_for_function("TTPPlayer.audio().ended", timeout=8000)
    page.wait_for_timeout(1200)
    assert page.evaluate("TTPPlayer.meta().id") == ID2
    assert page.locator(".play-btn.playing").count() == 0


def test_end_of_list_stops(page, base):
    page.goto(f"{base}/rav-test-un.html")
    last = page.evaluate("[...document.querySelectorAll('.play-btn[data-ep-id]')].pop().dataset.epId")
    page.evaluate("[...document.querySelectorAll('.play-btn[data-ep-id]')].pop().click()")
    wait_playing(page)
    seek(page, END)
    page.wait_for_function("TTPPlayer.audio().ended", timeout=8000)
    page.wait_for_timeout(1200)
    assert page.evaluate("TTPPlayer.meta().id") == last


def test_missing_audio_says_so_and_can_be_retried(page, base):
    """404 on the sound: no button stuck on "pause", position kept, retry works."""
    seed(page, base, **{f"resume_{ID}": SAVED})
    state = {"down": True}
    page.route("**/__audio__/**", lambda r: r.fulfill(status=404) if state["down"] else r.fallback())
    page.route("**/*.mp3", lambda r: r.fulfill(status=404) if state["down"] else r.fallback())
    page.goto(f"{base}/rav-test-un.html")
    page.click(f".play-btn[data-ep-id='{ID}']")
    page.wait_for_function("TTPPlayer.audio().error")
    page.wait_for_timeout(300)
    assert not page.evaluate("TTPPlayer.isPlaying()")
    assert not page.evaluate("document.getElementById('ttp-play-btn').classList.contains('is-playing')")
    assert page.locator(".play-btn.playing").count() == 0
    assert "impossible" in page.inner_text("#player")
    assert stored(page) == SAVED
    state["down"] = False
    page.click("#ttp-play-btn")
    wait_playing(page)
    assert SAVED - 1 <= pos(page) <= SAVED + 8
    assert "impossible" not in page.inner_text("#player")


# ── GA4: same two events, never multiplied ───────────────────────────────────
def test_ga_events_not_multiplied(page, base):
    play_from(page, base, "episode")
    for _ in range(3):
        page.click("#ep-play-main")     # pause
        page.wait_for_timeout(150)
        page.click("#ep-play-main")     # resume
        wait_playing(page)
    seek(page, 100)
    assert [e[0] for e in events(page)] == ["audio_play"]
    seek(page, END)
    page.wait_for_function("TTPPlayer.audio().ended", timeout=8000)
    page.wait_for_timeout(200)
    assert [e[0] for e in events(page)] == ["audio_play", "audio_complete"]


def test_ga_resume_past_90_percent_is_no_new_completion(page, base):
    seed(page, base, **{f"resume_{ID}": int(AUDIO_SECS * 0.95)})
    play_from(page, base, "episode")
    page.wait_for_timeout(500)
    assert [e[0] for e in events(page)] == ["audio_play"]


def test_ga_names_the_right_class_after_a_restored_bar(page, base):
    play_from(page, base, "rav")
    seek(page, SAVED)
    remember(page)
    page.goto(f"{base}/derniers-cours.html")
    page.click(f".play-btn[data-ep-id='{ID2}']")
    wait_playing(page)
    title = next(e["title"] for e in EPS if e["video_id"] == ID2)
    assert events(page) == [["audio_play", title]]


# ── history ──────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("where", ["episode", "rav", "home", "latest"])
def test_started_class_is_listed_and_opens_its_page(page, base, where):
    play_from(page, base, where)
    seek(page, 200)
    assert resume_titles(page, base) == [EP["title"]]
    card = page.locator("#resume-section .fav-card")
    assert "3:2" in card.inner_text() and "10:00" in card.inner_text()
    assert "RAV TEST UN" in card.inner_text().upper()
    card.locator(".fav-card-title").click()
    page.click("#ep-play-main")
    wait_playing(page)
    assert 195 <= pos(page) <= 212
    assert not page.js_errors


def test_history_fields_and_no_request_carries_them(page, base):
    sent = []
    page.on("request", lambda r: sent.append((r.method, r.url, r.post_data)))
    play_from(page, base, "rav")
    seek(page, 200)
    page.evaluate("TTPPlayer.audio().pause()")
    page.wait_for_timeout(200)
    e = history(page)[0]
    assert set(e) == {"id", "title", "ch", "url", "art", "pos", "dur", "t"}
    assert e["id"] == ID and e["dur"] == AUDIO_SECS and e["url"].startswith("/rav-test-un/")
    assert not [s for s in sent if s[0] != "GET" or "ttp_history" in s[1]]


def test_order_dedupe_and_finished(page, base):
    play_from(page, base, "rav")
    seek(page, 100)
    page.click(f".play-btn[data-ep-id='{ID2}']")
    wait_playing(page)
    seek(page, 100)
    page.click(f".play-btn[data-ep-id='{ID}']")
    wait_playing(page)
    seek(page, 150)
    page.evaluate("TTPPlayer.audio().pause()")
    page.wait_for_timeout(200)
    assert [h["id"] for h in history(page)] == [ID, ID2]
    seek(page, AUDIO_SECS * 0.95)           # listened from 90 % on
    assert resume_titles(page, base) == [next(e["title"] for e in EPS if e["video_id"] == ID2)]


def test_capped_at_50(page, base):
    old = [{"id": f"old{i:08d}", "title": f"t{i}", "url": "/rav-test-un/x.html", "t": i} for i in range(80)]
    seed(page, base, ttp_history=json.dumps(old))
    play_from(page, base, "rav")
    seek(page, 100)
    page.evaluate("TTPPlayer.audio().pause()")
    page.wait_for_timeout(200)
    h = history(page)
    assert len(h) == 50 and h[0]["id"] == ID


def test_old_positions_are_migrated_without_loss(page, base):
    seed(page, base, **{f"resume_{ID}": 120, "resume_inconnu0001": 90})
    assert resume_titles(page, base) == [EP["title"]]      # title found in latest.json
    assert "1 cours" in page.inner_text("#resume-section")
    assert stored(page, "inconnu0001") == 90 and stored(page) == 120


def test_no_search_index_download(page, base):
    urls = []
    page.on("request", lambda r: urls.append(r.url))
    seed(page, base, **{f"resume_{ID}": 120})
    resume_titles(page, base)
    assert not [u for u in urls if "search-index" in u]


@pytest.mark.parametrize("raw", ["{", "null", "42", '{"a":1}', '[null, 3, {"id": 5}, {"id": "x"}]',
                                 '[{"id":"x","title":"t","url":"javascript:alert(1)"}]'])
def test_damaged_history_is_ignored(page, base, raw):
    seed(page, base, ttp_history=raw, resume_x=100)
    assert resume_titles(page, base) == []
    play_from(page, base, "rav")
    seek(page, 100)
    page.evaluate("TTPPlayer.audio().pause()")
    page.wait_for_timeout(200)
    assert history(page)[0]["id"] == ID
    assert not page.js_errors


def test_withdrawn_class_or_rav_is_hidden(page, base):
    gone = [{"id": "gone0000001", "title": "page morte", "url": "/rav-test-un/morte-2020-01-01.html", "t": 2, "dur": 900},
            {"id": "gone0000002", "title": "rav retiré", "url": "/rav-test-disabled/x-2020-01-01.html", "t": 1, "dur": 900}]
    seed(page, base, ttp_history=json.dumps(gone), resume_gone0000001=100, resume_gone0000002=100)
    assert resume_titles(page, base) == []


def test_storage_full_keeps_playing(page, base):
    seed(page, base)
    page.evaluate("""() => { let s = 'x'.repeat(1024 * 1024);
        while (s.length) { try { localStorage.setItem('fill' + Math.random(), s); }
                           catch (_) { s = s.slice(0, s.length >> 1); } } }""")
    play_from(page, base, "rav")
    seek(page, 100)
    assert page.evaluate("TTPPlayer.isPlaying()")
    assert not page.js_errors


def test_storage_blocked(ctx, base):
    ctx.add_init_script("Object.defineProperty(window, 'localStorage', "
                        "{configurable: true, get() { throw new DOMException('denied', 'SecurityError'); }})")
    page = ctx.new_page()
    page.set_default_timeout(8000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    for path in ("index.html", "rabbins.html", "derniers-cours.html", "mes-favoris.html", "rav-test-un.html"):
        page.goto(f"{base}/{path}")
    page.click(f".play-btn[data-ep-id='{ID}']")
    wait_playing(page)
    assert errors == []


def test_listened_threshold_unchanged(page, base):
    play_from(page, base, "episode")
    seek(page, AUDIO_SECS * 0.89)
    assert not page.evaluate("id => (localStorage.getItem('ttp_listened') || '').includes(id)", ID)
    seek(page, AUDIO_SECS * 0.905)
    assert page.evaluate("id => (localStorage.getItem('ttp_listened') || '').includes(id)", ID)
