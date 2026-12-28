"""py tests/preview/check_catalogue.py <dir> [out.json] : on a built preview (real catalogue),
header totals per page and language against the feeds, My feed for every channel,
repeated requests, and search results against an independent count."""
import json
import re
import sys
import threading
import unicodedata
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).parent))
import preview as P

site = Path(sys.argv[1]).resolve()
srv = P.make_server(site)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_port}"
home = json.loads((site / "home.json").read_text("utf-8"))
st = home["stats"]
out = {"stats": st, "totals": [], "feed": {}, "repeated": {}, "search": {}}


def plain(s):       # written apart from searchNorm on purpose
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^\w]+", " ", re.sub(r"[\"'’‘`´“”״׳]", "", s)).strip()


feeds = {f.name.split(".")[0]: json.loads(f.read_text("utf-8")) for f in (site / "feeds").glob("*.entries.json")}
listed = [e for c in home["channels"] for e in feeds[c["slug"]]]
out["feeds"] = {"channels": len(home["channels"]), "with_class": sum(1 for c in home["channels"] if c["count"]),
                "entries": len(listed), "secs": sum(e.get("duration_secs") or 0 for e in listed),
                "without_duration": sum(1 for e in listed if not e.get("duration_secs"))}

GROUPS = [["emouna", "émouna", "EMOUNA"], ["l'amour", "l’amour"], ["techouva", "téchouva"], ["pessah", "pessa'h", "pessa’h"],
          ["אמונה", "אֱמוּנָה"], ['חז"ל', "חז״ל", "חזל"], ["hachem", "Hachem"], ["hanouka", "'hanouka", "’hanouka"],
          ["bar mitsva", "bar-mitsva"], ["cœur", "coeur"], ["בית המקדש", "בית־המקדש"], ["rav benizri", "Rav  Benizri"],
          ["chabbat"], ["שבת"], ["zzzzqq"]]
HEAD = "document.getElementById('header-stats') ? document.getElementById('header-stats').textContent : ''"
with sync_playwright() as p:
    b = p.chromium.launch()

    def page(**store):
        c = b.new_context(viewport={"width": 390, "height": 844}, locale="fr-FR")
        c.add_init_script("if (!sessionStorage.s) { sessionStorage.s = 1; const s = " + json.dumps(store) +
                          "; for (const k in s) localStorage.setItem(k, s[k]); }")
        return c.new_page()

    for path in ("index.html", "rabbins.html", home["channels"][0]["slug"] + ".html", "themes.html",
                 "paracha.html", "bein-hametsarim.html"):
        for lang in ("all", "fr", "he"):
            q = page(ttp_course_lang=lang)
            seen = Counter()
            q.on("request", lambda r: seen.update([urlsplit(r.url).path]))
            q.goto(f"{base}/{path}", wait_until="load")
            last, same = None, 0
            for _ in range(150):
                q.wait_for_timeout(200)
                t = q.evaluate(HEAD)
                same = same + 1 if t == last and "·" in t else 0
                last = t
                if same > 6:
                    break
            out["totals"].append([path, lang, last])
            rep = {u: n for u, n in seen.items() if n > 2}
            if rep:
                out["repeated"][f"{path} {lang}"] = rep
            q.context.close()
    for c in home["channels"]:
        q = page(ttp_favorite_ravs=json.dumps([c["slug"]]))
        q.goto(f"{base}/index.html", wait_until="load")
        links = []
        for _ in range(25):
            q.wait_for_timeout(200)
            links = q.eval_on_selector_all("#myfeed-section a[href]", "e => e.map(a => a.getAttribute('href'))")
            if links:
                break
        out["feed"][c["slug"]] = [c["count"], sum(1 for h in links if h.lstrip("/").startswith(c["slug"] + "/"))]
        q.context.close()
    q = page()
    q.goto(f"{base}/index.html", wait_until="load")
    index = json.loads((site / "search-index.json").read_text("utf-8"))
    norm = [(plain(r["t"]), plain(r.get("c") or "")) for r in index]
    found = q.evaluate("""async words => { const rows = await prepareSearchRows(await (await fetch('search-index.json')).json());
      return words.map(w => { const n = searchNorm(w), r = [];
        rows.forEach((x, i) => { if (x.nt.includes(n) || x.nc.includes(n)) r.push(i); }); return r; }); }""",
                       [w for g in GROUPS for w in g])
    found = iter(found)
    for g in GROUPS:
        got = [next(found) for _ in g]
        want = {i for i, r in enumerate(norm) if plain(g[0]) in r[0] or plain(g[0]) in r[1]}
        out["search"][" | ".join(g)] = {"found": len(got[0]), "same_ids_for_every_spelling": all(x == got[0] for x in got),
                                       "missing": len(want - set(got[0])), "extra": len(set(got[0]) - want),
                                       "examples": [index[i]["t"][:90] for i in (want ^ set(got[0]))][:3]}
    b.close()
print(json.dumps(out, ensure_ascii=False, indent=1))
if len(sys.argv) > 2:
    Path(sys.argv[2]).write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
