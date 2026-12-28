"""Total hours in the header (SUX-09) and "Mon fil" (SUX-10)."""
import json
import re

import pytest

HOURS = re.compile(r"~\s?(\d+)")


def _home(base, page):
    return page.evaluate("fetch('home.json').then(r => r.json())")


def _open(page, base, path, **store):
    page.goto(f"{base}/reglages.html")
    page.evaluate("s => { localStorage.clear(); for (const k in s) localStorage.setItem(k, s[k]); }", store)
    page.goto(f"{base}/{path}")


def test_same_real_hours_on_every_page(page, base):
    _open(page, base, "index.html")
    home = _home(base, page)
    expected = round(home["stats"]["duration_secs"] / 3600)
    assert expected != round(home["stats"]["episodes"] * 0.75), "fixture cannot tell the two rules apart"
    for path in ("index.html", "rabbins.html", home["channels"][0]["slug"] + ".html"):
        page.goto(f"{base}/{path}")
        page.wait_for_function("/~/.test(document.getElementById('header-stats').textContent)")
        text = page.inner_text("#header-stats")
        assert int(HOURS.search(text).group(1)) == expected, (path, text)
    assert not page.js_errors


@pytest.mark.parametrize("path", ["index.html", "rabbins.html"])
def test_hours_follow_the_course_language(page, base, path):
    _open(page, base, path, ttp_course_lang="fr")
    page.wait_for_function("document.getElementById('header-stats').textContent.includes('·')")
    secs = _home(base, page)["stats"]["duration_secs_fr"]
    shown = HOURS.search(page.inner_text("#header-stats"))
    assert (int(shown.group(1)) if shown else 0) == round(secs / 3600)


@pytest.mark.parametrize("path", ["index.html", "rabbins.html"])
def test_old_home_json_shows_no_hours(page, base, path):
    """Cached home.json without duration_secs: no estimate, no NaN."""
    _open(page, base, path)
    home = _home(base, page)
    home["stats"] = {k: v for k, v in home["stats"].items() if not k.startswith("duration")}
    home.pop("channel_recents", None)
    page.route("**/home.json", lambda r: r.fulfill(body=json.dumps(home), content_type="application/json"))
    page.goto(f"{base}/{path}")
    page.wait_for_function("document.getElementById('header-stats').textContent.includes('·')")
    text = page.inner_text("#header-stats")
    assert "~" not in text and "NaN" not in text
    assert not page.js_errors


def test_every_followed_rav_reaches_the_feed(page, base):
    _open(page, base, "index.html")
    home = _home(base, page)
    for ch in home["channels"]:
        _open(page, base, "index.html", ttp_favorite_ravs=json.dumps([ch["slug"]]))
        page.wait_for_selector("#myfeed-section a[href]")
        hrefs = page.eval_on_selector_all("#myfeed-section a[href]", "e => e.map(a => a.getAttribute('href'))")
        assert any(h.startswith(ch["slug"] + "/") for h in hrefs), (ch["slug"], hrefs)


def _rows(slug, n, day, lang="fr"):
    return [{"slug": slug, "ch_name": slug, "title": f"{slug} cours {i}", "lang": lang,
             "published": f"2026-{day}-{28 - i:02d}T08:00:00Z", "duration_secs": 600,
             "url": f"{slug}/{slug}-{i}.html", "thumbnail": "", "audio_url": "https://cdn.example.com/x.mp3"}
            for i in range(n)]


def _custom_home(page, base, recents, channel_recents):
    _open(page, base, "index.html")
    home = {**_home(base, page), "recents": recents, "speaker_recents": [], "channel_recents": channel_recents}
    page.route("**/home.json", lambda r: r.fulfill(body=json.dumps(home), content_type="application/json"))


def test_quiet_rav_not_pushed_out_by_a_busy_one(page, base):
    _custom_home(page, base, _rows("rav-test-un", 20, "12"), _rows("rav-test-deux", 1, "01"))
    page.evaluate("localStorage.setItem('ttp_favorite_ravs', JSON.stringify(['rav-test-un','rav-test-deux']))")
    page.goto(f"{base}/index.html")
    page.wait_for_selector("#myfeed-section a[href]")
    hrefs = page.eval_on_selector_all("#myfeed-section a[href]", "e => [...new Set(e.map(a => a.getAttribute('href')))]")
    assert any("rav-test-deux" in h for h in hrefs)
    assert "rav-test-deux" in hrefs[-1], "still sorted by date"


@pytest.mark.parametrize("ui,lang,text", [
    ("fr", "all", "Aucun cours disponible"), ("fr", "fr", "dans la langue choisie"),
    ("he", "fr", "בשפה שנבחרה"),
])
def test_followed_rav_without_class_is_explained(page, base, ui, lang, text):
    _custom_home(page, base, _rows("rav-test-un", 3, "12"), [])
    page.evaluate("([u, l]) => { localStorage.setItem('lang', u); localStorage.setItem('ttp_course_lang', l);"
                  "localStorage.setItem('ttp_favorite_ravs', JSON.stringify(['rav-test-deux'])); }", [ui, lang])
    page.goto(f"{base}/index.html")
    page.wait_for_selector("#myfeed-section")
    assert text in page.inner_text("#myfeed-section")
    assert not page.js_errors


def test_no_section_without_favourite(page, base):
    _open(page, base, "index.html")
    page.wait_for_selector("#recents-section a[href]")
    assert page.locator("#myfeed-section").count() == 0
