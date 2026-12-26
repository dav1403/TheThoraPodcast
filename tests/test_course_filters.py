"""Combined list filters on rav pages, Markdown-free channel descriptions and
entity-aware search on derniers-cours.html.

The browser checks need Playwright + Chromium and are skipped without them.
"""
import json
from pathlib import Path

from feeds_util import strip_markdown
from test_player_ga4 import browser  # noqa: F401 - fixture

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://ttp.test/"


def test_strip_markdown():
    assert strip_markdown("**torah.fr** est __ici__, *vraiment*") == "torah.fr est ici, vraiment"
    assert strip_markdown("## Titre\n* un\n[le site](https://a.b/x_y) `code`") == "Titre\n• un\nle site code"
    assert strip_markdown("phrase **coupée") == "phrase coupée"
    untouched = "#torah @rav_x https://a.b/__x__/y 3 * 4 = 12 [note] (ici)"
    assert strip_markdown(untouched) == untouched
    assert strip_markdown(None) == ""


def test_channel_description_is_rendered_without_markdown(gen, fixture_workdir, channels, entries_un):
    enabled = [c for c in channels if c.get("enabled")]
    info = {
        "description": "",
        "seo_description": "**Cours** de Torah",
        "page_description": "**torah.fr** propose des cours.\n\n## Écoute\nSans **publicité",
    }
    (fixture_workdir / "feeds" / f"{enabled[0]['slug']}.channel_info.json").write_text(
        json.dumps(info), encoding="utf-8")
    html = gen.render_page(enabled[0], entries_un, enabled, 4, 28, 21)
    assert "**" not in html and "## " not in html
    assert "<p>torah.fr propose des cours.</p><p>Écoute</p><p>Sans publicité</p>" in html
    assert 'content="Cours de Torah"' in html


def _serve(page, files: dict):
    def handle(route):
        path = route.request.url.split("?")[0][len(BASE):]
        if path in files:
            kind = {"js": "application/javascript", "json": "application/json"}.get(
                path.rsplit(".", 1)[-1], "text/html")
            route.fulfill(status=200, content_type=f"{kind}; charset=utf-8", body=files[path])
        else:
            route.fulfill(status=404, body="")
    page.route("**/*", handle)


def _visible(page):
    return page.evaluate("""() => [...document.querySelectorAll('#ep-list .episode')]
        .filter(e => getComputedStyle(e).display !== 'none')
        .map(e => e.querySelector('.ep-title').textContent)""")


def test_duration_language_and_unheard_filters_combine(browser, gen, fixture_workdir, channels):
    rows = [("Cours francais court", 120, "aaaaaaaaaa1"), ("Cours francais long", 1800, "aaaaaaaaaa2"),
            ("שיעור קצר", 120, "aaaaaaaaaa3"), ("שיעור ארוך", 1800, "aaaaaaaaaa4"),
            ("Autre cours long", 1500, "aaaaaaaaaa5")]
    entries = [{"title": t, "duration_secs": d, "video_id": v, "published": f"2026-01-0{i}T00:00:00Z",
                "description": "", "thumbnail": "", "audio_url": f"{BASE}{v}_c.mp3"}
               for i, (t, d, v) in enumerate(rows, 1)]
    ch = next(c for c in channels if c.get("enabled"))
    page = browser.new_page()
    _serve(page, {"rav.html": gen.render_page(ch, entries, [ch], 1, 5, 1),
                  "js/utils.js": (ROOT / "js" / "utils.js").read_text(encoding="utf-8")})
    page.goto(BASE + "rav.html")
    page.evaluate("""() => { localStorage.setItem('ttp_course_lang', 'fr'); }""")
    page.reload()
    french = ["Autre cours long", "Cours francais long", "Cours francais court"]
    assert _visible(page) == french
    page.click(".dur-btn[data-dur=long]")
    assert _visible(page) == french[:2]
    page.click(".dur-btn[data-dur=all]")
    assert _visible(page) == french
    page.click(".dur-btn[data-dur=long]")
    page.evaluate("TTPListened.mark(['aaaaaaaaaa2'])")
    page.click(".ttp-unheard-btn")
    assert _visible(page) == ["Autre cours long"]
    page.click(".dur-btn[data-dur=all]")
    assert _visible(page) == ["Autre cours long", "Cours francais court"]
    page.close()


def test_latest_search_matches_titles_stored_with_entities(browser):
    ep = {"title": "Qu&#39;est-ce que la foi", "published": "2026-01-02T00:00:00Z",
          "duration_secs": 600, "video_id": "v1", "url": "rav/a.html", "description": ""}
    latest = {"channels": [{"slug": "rav", "name": "Rav Test", "count": 2}], "speakers": [],
              "episodes": [dict(ep, slug="rav", ch_name="Rav Test", sp=[])]}
    index = [{"t": "L&#39;ancien cours", "c": "Rav Test", "u": "rav/b.html", "d": "2015-01-01", "l": "fr"}]
    page = browser.new_page()
    _serve(page, {
        "derniers-cours.html": (ROOT / "derniers-cours.html").read_text(encoding="utf-8"),
        "js/utils.js": (ROOT / "js" / "utils.js").read_text(encoding="utf-8"),
        "latest.json": json.dumps(latest),
        "search-index.json": json.dumps(index),
    })
    page.goto(BASE + "derniers-cours.html")
    page.wait_for_selector(".episode-item")
    for query, expected in (("qu'est", "Qu'est-ce que la foi"), ("l'ancien", "L'ancien cours")):
        page.fill("#search", query)
        page.wait_for_function(
            "t => [...document.querySelectorAll('.episode-item .ep-title')].map(e => e.textContent).join('|') === t",
            arg=expected, timeout=5000)
    page.close()
