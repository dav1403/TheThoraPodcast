"""One page per class, at an address that never moves (scripts/page_names.py)."""
import ast
import importlib
import json
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

import page_names as pn
import title_resync as tr

ROOT = Path(__file__).resolve().parents[1]
SLUG = "rav-x"
PLAIN = "daf-yomi-2026-01-05.html"


def ep(vid, title="Daf Yomi", published="2026-01-05T08:00:00+00:00", **extra):
    return {"video_id": vid, "title": title, "published": published, **extra}


def names(entries, slug=SLUG):
    return {e["video_id"]: pn.ep_filename(e, slug) for e in entries}


def test_a_class_alone_on_its_address_is_untouched():
    entries = [ep("a"), ep("b", title="Autre")]
    before = json.dumps(entries)
    assert pn.assign_pages(SLUG, entries) == 0
    assert json.dumps(entries) == before


def test_the_page_already_online_keeps_the_address():
    # The generator wrote the pages in list order: the last one is online.
    entries = [ep("a"), ep("b"), ep("c")]
    assert pn.assign_pages(SLUG, entries) == 2
    assert names(entries) == {"a": "daf-yomi-2026-01-05-a.html",
                              "b": "daf-yomi-2026-01-05-b.html", "c": PLAIN}
    assert pn.assign_pages(SLUG, entries) == 0


def test_addresses_survive_reordering_additions_and_removals():
    entries = [ep("a"), ep("b")]
    pn.assign_pages(SLUG, entries)
    settled = names(entries)
    new = ep("new", published="2026-01-05T06:00:00+00:00")
    pn.claim_page(new, entries, SLUG)
    entries = [new] + entries[::-1]
    pn.assign_pages(SLUG, entries)
    assert {k: v for k, v in names(entries).items() if k != "new"} == settled
    assert names(entries)["new"] == "daf-yomi-2026-01-05-new.html"
    # The owner of the plain address disappears: nobody inherits it.
    entries = [e for e in entries if e["video_id"] != "b"]
    pn.assign_pages(SLUG, entries)
    assert names(entries)["a"] == settled["a"]


def test_a_foreign_guid_is_safe_in_a_file_name():
    odd = [ep("https://host/x?id=1"), ep("https://host/x?id=2"), ep("b")]
    pn.assign_pages(SLUG, odd)
    files = list(names(odd).values())
    assert len(set(files)) == 3
    assert all(re.fullmatch(r"[a-z0-9-]+\.html", f) for f in files)


def test_rename_onto_a_taken_address_and_away_from_a_shared_one():
    entries = [ep("a"), ep("b"), ep("c", title="05 janvier 2026")]
    changes = tr.resync_entries(entries, SLUG, {
        "a": {"title": "Sujet A"}, "c": {"title": "Daf Yomi"}})
    assert len(changes) == 2
    assert names(entries) == {"a": "sujet-a-2026-01-05.html", "b": PLAIN,
                              "c": "daf-yomi-2026-01-05-c.html"}
    # The address `a` had just been given keeps leading to it.
    assert entries[0]["page_aliases"] == ["daf-yomi-2026-01-05-a.html"]


def test_an_address_that_redirects_is_not_given_to_another_class():
    entries = [ep("a")]
    tr.resync_entries(entries, SLUG, {"a": {"title": "Sujet A"}})
    assert entries[0]["page_aliases"] == [PLAIN]
    new = ep("n")
    pn.claim_page(new, entries, SLUG)
    assert pn.ep_filename(new, SLUG) == "daf-yomi-2026-01-05-n.html"
    # Its own former address is free for the class itself.
    tr.resync_entries(entries, SLUG, {"a": {"title": "Daf Yomi"}})
    assert pn.ep_filename(entries[0], SLUG) == PLAIN


def test_external_rss_sync_keeps_and_claims_addresses(monkeypatch):
    # The CI job has no network dependency besides requests.
    pytest.importorskip("requests")
    if not hasattr(sys.stdout, "reconfigure"):
        monkeypatch.setattr(sys, "stdout", types.SimpleNamespace(
            reconfigure=lambda **_: None, write=lambda *_: 0, flush=lambda: None))
    rss = importlib.import_module("sync_rss_channels")
    existing = {e["video_id"]: e for e in [ep("b"), ep("a"), ep("c", title="Seul")]}
    fresh = [ep("n", published="2026-01-05T20:00:00+00:00"), ep("b"), ep("a"), ep("c", title="Daf Yomi")]
    merged = rss.merge_entries(fresh, existing)
    rss.name_pages(SLUG, merged, existing)
    got = names(merged.values())
    assert got["a"] == PLAIN and got["b"] == "daf-yomi-2026-01-05-b.html"
    assert len(set(got.values())) == 4


@pytest.mark.parametrize("script", ["process_podcasts", "backfill_podcasts", "bootstrap_channel"])
def test_every_ingestion_path_claims_the_page_before_appending(script):
    # These scripts need the pipeline secrets at import time: checked statically.
    tree = ast.parse((ROOT / "scripts" / f"{script}.py").read_text(encoding="utf-8-sig"))
    appends = 0
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if not isinstance(body, list):
            continue
        for prev, cur in zip([None] + body, body):
            if ast.unparse(cur).startswith("entries.append("):
                appends += 1
                assert prev is not None and ast.unparse(prev).startswith("claim_page(entry, entries, ")
    assert appends == 1


def _collide(workdir):
    """Three classes of the host channel on one address, two of them of a guest."""
    speakers = json.loads((workdir / "speakers.json").read_text(encoding="utf-8"))
    guest = next(s for s in speakers if "rav-test-un" in s["from_channels"])
    path = workdir / "feeds" / "rav-test-un.entries.json"
    entries = json.loads(path.read_text(encoding="utf-8"))
    title = "Cours de " + guest["title_patterns"][0]
    for vid, hour in (("dupA", 9), ("dupB", 8), ("dupC", 10)):
        entries.append({**entries[0], "video_id": vid, "title": title,
                        "published": f"2026-01-05T{hour:02d}:00:00+00:00"})
    path.write_text(json.dumps(entries, indent=2, ensure_ascii=False), encoding="utf-8")
    return guest["slug"]


def test_full_generation_one_page_per_class(gen, fixture_workdir):
    guest = _collide(fixture_workdir)
    gen.main()
    locs = re.findall(r"<loc>(.*?)</loc>", (fixture_workdir / "sitemap.xml").read_text(encoding="utf-8"))
    assert len(locs) == len(set(locs))
    index = json.loads((fixture_workdir / "search-index.json").read_text(encoding="utf-8"))
    assert len(index) == len({e["u"] for e in index})
    feeds = {s: json.loads((fixture_workdir / "feeds" / f"{s}.entries.json").read_text(encoding="utf-8"))
             for s in ("rav-test-un", guest)}
    for slug, entries in feeds.items():
        for e in entries:
            url = f"{gen.BASE_URL}/{gen.ep_path(slug, e)}"
            page = (fixture_workdir / gen.ep_path(slug, e)).read_text(encoding="utf-8")
            assert f'<link rel="canonical" href="{url}">' in page
            assert page.count(f'hreflang="fr" href="{url}"') == page.count(f'hreflang="he" href="{url}"') == 1
            assert e["video_id"] in page and url in locs
            assert Path(gen.ep_path(slug, e)).name in (fixture_workdir / f"{slug}.html").read_text(encoding="utf-8")
    # The pages online before: last of the list for a channel, oldest for a guest.
    plain = pn.plain_filename(feeds["rav-test-un"][-1], "rav-test-un")
    assert pn.ep_filename(feeds["rav-test-un"][-1], "rav-test-un") == plain
    owner = [e["video_id"] for e in feeds[guest]
             if e["video_id"].startswith("dup") and pn.ep_filename(e, guest) == plain]
    assert owner == ["dupB"]
    # A second run changes no address and rewrites no feed.
    path = fixture_workdir / "feeds" / "rav-test-un.entries.json"
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    gen.main()
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert set(locs) == set(re.findall(
        r"<loc>(.*?)</loc>", (fixture_workdir / "sitemap.xml").read_text(encoding="utf-8")))


@pytest.mark.skipif(not shutil.which("node"), reason="node not available")
def test_browser_links_match_the_generated_pages():
    entries = [ep("a"), ep("b"), ep("c", title="Rav X - Été à Jérusalem")]
    pn.assign_pages(SLUG, entries)
    src = (ROOT / "js" / "utils.js").read_text(encoding="utf-8")
    funcs = "\n".join(re.search(rf"^function {f}\(.*?^}}", src, re.S | re.M).group(0)
                      for f in ("slugify", "epUrl"))
    script = f"{funcs}\nconsole.log(JSON.stringify({json.dumps(entries)}.map(e => epUrl(e, '{SLUG}'))))"
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True, encoding="utf-8")
    assert json.loads(out.stdout) == [pn.ep_path(SLUG, e) for e in entries]
