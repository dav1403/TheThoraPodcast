"""Autoplay of the next class (TTPAutoplayNext in js/utils.js).

The mechanism clicks the next button of the list the sound was started from, so
the tests use a page that, like the real ones, only has its own click handler.
"""
from test_player_ga4 import _open, _wav_data_uri, browser  # noqa: F401 - fixture


def _list_page(browser, extra: str = ""):
    wav = _wav_data_uri()
    items = "".join(
        f'<li {attrs}><button class="play-btn" data-ep-id="e{i}">play</button></li>'
        for i, attrs in enumerate(['', '', 'hidden', 'style="display:none"', ''])
    )
    page = _open(browser, f"<ul>{items}</ul>{extra}")
    page.evaluate("""(src) => {
        window.PLAYED = [];
        document.addEventListener('click', e => {
            const b = e.target.closest('.play-btn');
            if (!b) return;
            PLAYED.push(b.dataset.epId);
            TTPPlayer.load({id: b.dataset.epId, title: b.dataset.epId, channel: 'Rav',
                            src: src + '#' + b.dataset.epId});
        });
    }""", wav)
    return page


def test_chains_in_display_order_and_skips_hidden(browser):
    page = _list_page(browser)
    page.click('[data-ep-id="e0"]')
    page.wait_for_function("PLAYED.length >= 3", timeout=8000)
    page.wait_for_timeout(1500)  # end of the list: nothing more, no wrap-around
    assert page.evaluate("PLAYED") == ["e0", "e1", "e4"]
    page.close()


def test_setting_off_stops_the_chain(browser):
    page = _list_page(browser)
    page.evaluate("TTPPrefs.set('autoplayNext', 'off')")
    page.click('[data-ep-id="e0"]')
    page.wait_for_timeout(2000)
    assert page.evaluate("PLAYED") == ["e0"]
    page.evaluate("localStorage.clear()")
    page.close()


def test_sound_not_started_from_the_list_does_not_chain(browser):
    wav = _wav_data_uri()
    page = _list_page(browser, f'<audio id="ep-audio" src="{wav}"></audio>')
    page.evaluate("document.getElementById('ep-audio').play()")
    page.wait_for_timeout(2000)
    assert page.evaluate("PLAYED") == []
    page.close()
