"""Title / rav search: accents, apostrophes, Hebrew vowels (audit SUX-04)."""
import json
from pathlib import Path

import pytest

from .site_harness import ROOT

TITLES = [("La Émouna du matin", "Rav Test Un", "fr"), ("Emouna et bita’hon", "Rav Test Un", "fr"),
          ("L’amour du prochain", "Rav Test Un", "fr"), ("l'amour de la Torah", "Rav Test Un", "fr"),
          ("Hachem' notre force", "Rav Test Un", "fr"), ("חיזוק באֱמוּנָה", "Rav Test Deux", "he"),
          ("אמונה וביטחון", "Rav Test Deux", "he"), ("מאמר חז\"ל", "Rav Test Deux", "he"),
          ("Sans rapport", "Rav Test Un", "fr")]
GROUPS = [["emouna", "émouna", "ÉMOUNA", " Emouna  "], ["l'amour", "l’amour", "L`amour"],
          ["bitahon", "bita'hon", "bita’hon"], ["hachem", "Hachem’", "HACHEM"],
          ["אמונה", "אֱמוּנָה"], ["חז\"ל", "חז״ל", "חזל"]]
EXPECTED = [2, 2, 1, 1, 2, 1]


@pytest.fixture
def index(page):
    rows = [{"t": t, "c": c, "u": f"rav-test-un/x{i}-2026-01-0{i + 1}.html", "d": f"2026-01-0{i + 1}", "l": l}
            for i, (t, c, l) in enumerate(TITLES)]
    page.route("**/search-index.json", lambda r: r.fulfill(body=json.dumps(rows), content_type="application/json"))
    return rows


@pytest.mark.parametrize("group,n", list(zip(GROUPS, EXPECTED)), ids=[g[0] for g in GROUPS])
@pytest.mark.parametrize("path,box,result", [
    ("index.html", "#search", "#search-results a.search-result"),
    ("derniers-cours.html", "#search", ".episode-list a.ep-title"),
])
def test_equivalent_spellings_give_the_same_classes(page, base, index, group, n, path, box, result):
    page.goto(f"{base}/{path}")
    page.wait_for_load_state("networkidle")
    found = []
    for q in group:
        page.fill(box, q)
        page.wait_for_timeout(450)
        found.append(page.eval_on_selector_all(result, "els => els.map(e => e.getAttribute('href')).sort()"))
    assert all(f == found[0] for f in found), found
    assert len(found[0]) == n
    assert not page.js_errors


def test_titles_are_displayed_as_stored(page, base, index):
    page.goto(f"{base}/index.html")
    page.wait_for_load_state("networkidle")
    page.fill("#search", "bitahon")
    page.wait_for_selector("#search-results a.search-result")
    assert page.inner_text("#search-results .search-result-title") == "Emouna et bita’hon"


def test_rabbins_page_finds_a_rav_by_title(page, base, index):
    page.goto(f"{base}/rabbins.html")
    page.wait_for_selector("#app .bubble-name")
    for q in ("emouna", "émouna", "RAV TEST", "אֱמוּנָה"):
        page.fill("#rabbi-search", q)
        page.wait_for_timeout(400)
        assert page.locator("#app .bubble-name").count() >= 1, q


def test_language_filter_combines_with_search(page, base, index):
    page.goto(f"{base}/index.html")
    page.evaluate("TTPPrefs.set('courseLang', 'fr')")
    page.goto(f"{base}/index.html")
    page.wait_for_load_state("networkidle")
    page.fill("#search", "rav test")
    page.wait_for_selector("#search-results a.search-result")
    assert page.locator("#search-results a.search-result").count() == 6


def test_punctuation_only_query_shows_the_home(page, base, index):
    page.goto(f"{base}/index.html")
    page.wait_for_load_state("networkidle")
    page.fill("#search", "’")
    page.wait_for_timeout(300)
    assert page.locator("#search-results").is_hidden()
    assert page.locator("#recents-section").is_visible()


def test_slugify_untouched():
    """It names the pages: any change breaks every existing address."""
    src = (Path(ROOT) / "js" / "utils.js").read_text(encoding="utf-8")
    body = src[src.index("function slugify("):src.index("function epUrl(")]
    assert ".toLowerCase().normalize('NFD')" in body and "[^a-z0-9א-תװ-״]+" in body


def test_text_rav_language_and_duration_filters_combine(page, base):
    """Every row left satisfies the four filters, and none that does is missing."""
    page.goto(f"{base}/derniers-cours.html")
    page.wait_for_function("(window._flat || []).length > 5")
    page.wait_for_load_state("networkidle")
    target = page.evaluate("""() => {
      const x = window._flat.find(x => x.ep.duration_secs > 1200);
      return { slug: x.ch.slug, lang: episodeCourseLang(x.ep, x.ch), word: x.ep.title.split(' ')[0] }; }""")
    page.evaluate("l => TTPPrefs.set('courseLang', l)", target["lang"])
    page.goto(f"{base}/derniers-cours.html")
    page.wait_for_function("(window._flat || []).length > 0")
    page.wait_for_load_state("networkidle")
    page.click(f'.filter-chip[data-slug="{target["slug"]}"]')
    page.click('.filter-chip[data-dur="long"]')
    page.fill("#search", target["word"].upper())
    page.wait_for_timeout(500)
    got = page.evaluate("""() => [...document.querySelectorAll('.episode-list .episode-item')].map(e =>
      [e.dataset.slug, +e.dataset.dur, e.querySelector('.ep-title').textContent])""")
    want = page.evaluate("""([s, w, l]) => window._flat.filter(x => x.ch.slug === s && x.ep.duration_secs > 1200 &&
      episodeCourseLang(x.ep, x.ch) === l && [x.ep.title, x.ch.name, x.ep.description].some(v => searchNorm(v).includes(searchNorm(w)))).length""",
                         [target["slug"], target["word"], target["lang"]])
    assert len(got) == min(want, 30) > 0
    assert all(slug == target["slug"] and dur > 1200 for slug, dur, _ in got)
    assert not page.js_errors
