"""Sitemap index + static rav links in the hand-written pages."""
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

import site_compare

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://thetorahpodcast.net/"


def _locs(path: Path) -> list[str]:
    return [e.text for e in ET.parse(path).getroot().iter() if e.tag.endswith("}loc")]


def test_sitemap_is_an_index_of_one_file_per_rav(gen, fixture_workdir, all_data):
    gen.update_sitemap([(ch["slug"], entries) for ch, entries in all_data])
    root = ET.parse("sitemap.xml").getroot()
    assert root.tag.endswith("}sitemapindex")
    children = [loc.removeprefix(BASE) for loc in _locs(Path("sitemap.xml"))]
    assert children == ["sitemaps/pages.xml", "sitemaps/rav-test-un.xml", "sitemaps/rav-test-deux.xml"]
    urls = [u for c in children for u in _locs(Path(c))]
    assert len(urls) == len(set(urls))
    assert BASE + "rabbins.html" in urls and BASE + "rav-test-un.html" in urls
    listed = site_compare.listed_paths(fixture_workdir)
    assert {u.removeprefix(BASE) for u in urls} <= listed


def test_sitemap_lastmod_is_the_newest_class(gen, fixture_workdir, all_data):
    gen.update_sitemap([(ch["slug"], entries) for ch, entries in all_data])
    ch, entries = all_data[0]
    newest = max(e["published"][:10] for e in entries if e.get("title") and e.get("published"))
    xml = Path(f"sitemaps/{ch['slug']}.xml").read_text(encoding="utf-8")
    assert f"<loc>{BASE}{ch['slug']}.html</loc>\n    <lastmod>{newest}</lastmod>" in xml
    pages = Path("sitemaps/pages.xml").read_text(encoding="utf-8")
    assert f"<loc>{BASE}politique-confidentialite.html</loc>\n    <changefreq>" in pages


@pytest.mark.parametrize("page", ["index.html", "rabbins.html", "themes.html"])
def test_hand_written_pages_get_static_rav_links(gen, tmp_path, monkeypatch, page):
    shutil.copy(ROOT / page, tmp_path / page)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(gen, "NAV_ITEMS", [
        {"name": "Rav A", "slug": "Rav-A", "count": 3},
        {"name": "Rav B", "slug": "rav-b", "count": 0},
        {"name": "Guest", "slug": "guest", "count": 2},
    ])
    gen.fill_static_nav_menus({"guest"})
    once = Path(page).read_bytes()
    gen.fill_static_nav_menus({"guest"})
    assert Path(page).read_bytes() == once
    menu = re.search(r'id="nav-rabbis-submenu">(.*?)</div>', once.decode("utf-8"), re.DOTALL).group(1)
    show_counts, guests, all_link = gen.STATIC_NAV_PAGES[page]
    assert re.findall(r'href="([^"]+)"', menu) == (
        ["rav-a.html", "rav-b.html"] + ["guest.html"] * guests + ["rabbins.html"] * all_link)
    assert ("Rav A (3)" in menu) == show_counts
    before = (ROOT / page).read_text(encoding="utf-8")
    pattern = re.compile(r'id="nav-rabbis-submenu">.*?</div>', re.DOTALL)
    assert pattern.sub("", before) == pattern.sub("", Path(page).read_text(encoding="utf-8"))
