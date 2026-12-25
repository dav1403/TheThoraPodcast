"""Listened classes (TTPListened) and entity decoding (decodeEntities) in js/utils.js."""
from test_player_ga4 import _open, _wav_data_uri, browser  # noqa: F401 - fixture

R2 = "https://media.test/thetorahpodcast/"


def _page(browser):
    items = "".join(
        f'<li class="episode" data-dur="600" data-n="{i}">'
        f'<a class="ep-title" href="rav/cours-{i}-2026-01-0{i}.html">Cours {i}</a>'
        f'<button class="play-btn" data-ep-id="aaaaaaaaaa{i}" data-audio="{R2}aaaaaaaaaa{i}_c.mp3">play</button></li>'
        for i in (1, 2, 3)
    )
    card = '<div class="recent-card" data-n="card"><a class="recent-card-title" href="rav/cours-1-2026-01-01.html">x</a></div>'
    page = _open(browser, f'<div class="dur-filter"></div><ul>{items}</ul>{card}')
    page.evaluate("localStorage.clear(); TTPListened.refresh()")
    return page


def _hidden(page, n):
    return page.evaluate(
        "n => getComputedStyle(document.querySelector(`[data-n='${n}']`)).display === 'none'", n)


def test_decode_entities_leaves_urls_alone(browser):
    page = _page(browser)
    assert page.evaluate("decodeEntities('Qu&#39;est &quot;x&quot; &amp;#39;')") == "Qu'est \"x\" &#39;"
    assert page.evaluate("decodeEntities('a.mp3?v=1&copy=2&reg')") == "a.mp3?v=1&copy=2&reg"
    assert page.evaluate("escapeHtml('Qu&#39;est <b>')") == "Qu'est &lt;b&gt;"
    meta = page.evaluate("""() => { const d = document.createElement('div');
        d.innerHTML = favEpStarHtml('v', {title: 'a &quot;b&quot;'});
        return JSON.parse(d.firstChild.getAttribute('data-fav-meta')).title; }""")
    assert meta == 'a "b"'
    page.close()


def test_ended_course_is_marked_everywhere_and_filtered(browser):
    page = _page(browser)
    wav = _wav_data_uri()
    # The sound is a data: URI, so the id comes from the bar's metadata.
    page.evaluate("src => TTPPlayer.load({id: 'aaaaaaaaaa1', title: 't', src: src})", wav)
    page.wait_for_selector('[data-n="1"] .ttp-heard-badge', timeout=8000)
    # the same class on a card that only has the episode link
    page.wait_for_selector('[data-n="card"] .ttp-heard-badge', timeout=2000)
    assert page.locator('[data-n="2"] .ttp-heard-badge').count() == 0
    page.click(".ttp-unheard-btn")
    assert _hidden(page, 1) and _hidden(page, "card") and not _hidden(page, 2)
    assert page.evaluate("TTPListened.filterOn()")
    page.click(".ttp-unheard-btn")
    assert not _hidden(page, 1)
    page.once("dialog", lambda d: d.accept())
    page.click('[data-n="1"] .ttp-heard-badge')
    assert page.locator(".ttp-heard-badge").count() == 0
    assert page.evaluate("localStorage.getItem('ttp_listened')") == "{}"
    page.evaluate("localStorage.clear()")
    page.close()


def test_started_course_shows_progress(browser):
    page = _page(browser)
    page.evaluate("localStorage.setItem('resume_aaaaaaaaaa2', '300'); TTPListened.refresh()")
    assert page.locator('[data-n="2"] .ttp-heard-badge.is-progress').count() == 1
    assert page.evaluate("document.querySelector('[data-n=\"2\"] .ttp-heard-bar i').style.width") == "50%"
    page.evaluate("localStorage.clear()")
    page.close()


def test_autoplay_skips_filtered_rows(browser):
    wav = _wav_data_uri()
    page = _page(browser)
    page.evaluate("""src => {
        TTPListened.mark(['aaaaaaaaaa2']);
        TTPListened.setFilter(true);
        window.PLAYED = [];
        document.addEventListener('click', e => {
            const b = e.target.closest('.play-btn');
            if (!b) return;
            PLAYED.push(b.dataset.epId.slice(-1));
            TTPPlayer.load({id: b.dataset.epId, src: src + '#' + b.dataset.epId});
        });
    }""", wav)
    page.click('[data-n="1"] .play-btn')
    page.wait_for_function("PLAYED.length >= 2", timeout=8000)
    assert page.evaluate("PLAYED") == ["1", "3"]
    page.evaluate("localStorage.clear()")
    page.close()
