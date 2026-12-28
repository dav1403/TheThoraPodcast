"""py tests/preview/check_isolation.py <dir> [--offline] : opens each kind of page of a built
preview and fails if anything leaves this PC or if a real sound is reachable."""
import json
import sys
import threading
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).parent))
import preview as P

site, offline = Path(sys.argv[1]), "--offline" in sys.argv
srv = P.make_server(site, offline=offline)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_port}"
latest = json.loads((site / "latest.json").read_text("utf-8"))["episodes"]
ep = next(r for r in latest if r.get("url"))
rav = P.json.loads((site / "channels.json").read_text("utf-8-sig"))[0]["slug"].lower()
pages = ["index.html", "rabbins.html", "derniers-cours.html", "mes-favoris.html", "reglages.html", "themes.html",
         "paracha.html", "bein-hametsarim.html", "daf-hayomi.html", "hiloula.html", "hitat.html", "hayom-yom.html",
         "contact.html", "espace-rav.html", "embed.html?slug=" + rav, rav + ".html", ep["url"].lstrip("/")]
bad, res = [], {}
with sync_playwright() as p:
    trap = P.Trap()
    b = p.chromium.launch(**trap.launch("chromium"))
    for path in pages:
        c = b.new_context(viewport={"width": 390, "height": 844})
        q = c.new_page()
        ext, errs, miss = [], [], []
        # Only what the browser really sent: a CSP refusal ends in requestfailed.
        q.on("requestfinished", lambda r: ext.append(r.url) if urlsplit(r.url).hostname not in ("127.0.0.1", None) else None)
        q.on("response", lambda r: miss.append(urlsplit(r.url).path) if r.status == 404 else None)
        q.on("pageerror", lambda e: errs.append(str(e)[:120]))
        r = q.goto(f"{base}/{path}", wait_until="load")
        q.wait_for_timeout(900)
        html = r.text()
        ok = {"noindex": "noindex" in r.headers.get("x-robots-tag", ""), "strip": q.locator("#preview-strip").count() == 1,
              "real_sound_urls": len(P.AUDIO_URL.findall(html)), "gtag_script": "googletagmanager.com/gtag/js" in html}
        ext = [u for u in ext if urlsplit(u).hostname != "i.ytimg.com"]
        if ext or not ok["noindex"] or not ok["strip"] or ok["real_sound_urls"] or ok["gtag_script"]:
            bad.append((path, ext[:3], ok))
        res[path] = {"status": r.status, "404": {u: miss.count(u) for u in sorted(set(miss))[:6]}, "js_errors": errs[:3]}
        if path == pages[-1]:
            q.click("#ep-play-main")
            for _ in range(40):                 # wait_for_function needs eval, which the CSP refuses
                q.wait_for_timeout(200)
                if q.evaluate("!!TTPPlayer.audio() && TTPPlayer.audio().currentTime > 1"):
                    break
            res["sound"] = q.evaluate("[TTPPlayer.audio().currentSrc, TTPPlayer.audio().duration]")
            res["ga_local"] = q.evaluate("__ga.map(a=>[].slice.call(a)).filter(a=>a[0]==='event').map(a=>a[1])")
            # Direct attempts must be refused by the browser itself.
            res["refused"] = q.evaluate("""async () => { const o = {};
              for (const u of ['https://www.google-analytics.com/g/collect?v=2', 'https://thetorahpodcast.net/home.json',
                               'https://pub-a5fae25ce5124edebe0bf7393f72823c.r2.dev/x', 'https://script.google.com/x'])
                try { await fetch(u, {mode: 'no-cors'}); o[u] = 'PASSED'; } catch (e) { o[u] = 'refused'; }
              return o; }""")
            if "PASSED" in res["refused"].values():
                bad.append(("refused", res["refused"]))
        c.close()
res["connections"] = {h: trap.hosts.count(h) for h in sorted(set(trap.hosts))}
if set(res["connections"]) - ({"i.ytimg.com"} if not offline else set()):
    bad.append(("connections", res["connections"]))
print(json.dumps(res, ensure_ascii=False, indent=1))
print("ISOLATION", "KO" if bad else "OK", bad)
sys.exit(bool(bad))
